"""Generate icon positions from the matching source and cleaned line-art GIFs.

Usage: python trace_naiwa.py source.gif stable-outline.gif output.json
Requires OpenCV, NumPy, Pillow and SciPy. Only point tracks and frame times are stored.
"""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageSequence
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist


OUTER_POINTS = 60
INNER_POINTS = 36


def read_gif(path, mode):
    with Image.open(path) as gif:
        return [(np.asarray(f.convert(mode)), f.info['duration']) for f in ImageSequence.Iterator(gif)]


def outline(mask, ink):
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    points = max(contours, key=cv2.contourArea)[:, 0, :]
    # Start at the right foot. A fixed contact keeps positions on the closed curve in phase.
    foot = points[:, 1] >= points[:, 1].max() - 3
    start = np.flatnonzero(foot)[np.argmax(points[foot, 0])]
    points = np.roll(points, -start, axis=0).astype(float)
    points = np.vstack([points, points[0]])
    distance = np.r_[0, np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
    at = np.linspace(0, distance[-1], OUTER_POINTS, endpoint=False)
    sampled = np.column_stack([np.interp(at, distance, coord) for coord in points.T])
    # The cleaned gif has the visible stroke center within a few pixels of the alpha boundary.
    dark_y, dark_x = np.where(ink)
    dark = np.column_stack([dark_x, dark_y])
    return dark[np.argmin(cdist(sampled, dark, 'sqeuclidean'), axis=1)].astype(float)


def inside_points(mask, gray):
    away_from_outline = cv2.distanceTransform(mask, cv2.DIST_L2, 5) > 6
    dark = np.uint8((gray < 145) & away_from_outline)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    keep = stats[:, cv2.CC_STAT_AREA] >= 8
    keep[0] = False
    y, x = np.where(keep[labels])
    return np.column_stack([x, y]).astype(float)


def seed_inner(candidates, perimeter, size):
    # These four positions on the first reference frame prioritize the eyes, smile and hands
    # when there are only a few icons. Subsequent slots fill the rest of the linework.
    width, height = size
    marks = np.array([[67, 32], [45, 96], [67, 103], [81, 32], [87, 26], [73, 35]], dtype=float)
    marks *= [width / 155, height / 208]
    closest = cdist(marks, candidates, 'sqeuclidean')
    _, picked = linear_sum_assignment(closest)
    first_distance = cdist(candidates, perimeter, 'sqeuclidean').min(axis=1)
    distance = first_distance.copy()
    for point in candidates[picked]:
        distance = np.minimum(distance, np.sum((candidates - point) ** 2, axis=1))
    selected = list(picked)
    while len(selected) < INNER_POINTS:
        index = np.argmax(distance)
        selected.append(index)
        distance = np.minimum(distance, np.sum((candidates - candidates[index]) ** 2, axis=1))
    return candidates[selected]


def move(points, flow):
    x, y = [a.astype(np.float32).reshape(-1, 1) for a in points.T]
    delta = cv2.remap(flow, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return points + delta[:, 0, :]


def snap(points, candidates, boundary):
    cost = cdist(points, candidates, 'sqeuclidean')
    # Discourage joining a nearby silhouette point and leaving the interior detail empty.
    cost += np.maximum(0, 9 - cdist(candidates, boundary).min(axis=1)) ** 2
    _, chosen = linear_sum_assignment(cost)
    return candidates[chosen]


def track_inner(frames, candidates, perimeter):
    count = len(frames)
    size = frames[0].shape[::-1]
    seeds = seed_inner(candidates[0], perimeter[0], size)
    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)

    def follow(direction):
        tracks = np.zeros((count, INNER_POINTS, 2), dtype=float)
        tracks[0] = seeds
        for step in range(1, count):
            previous = (step - 1) * direction % count
            current = step * direction % count
            displacement = flow.calc(frames[previous], frames[current], None)
            guessed = move(tracks[previous], displacement)
            edge = snap(guessed, candidates[current], perimeter[current])
            tracks[current] = 0.65 * guessed + 0.35 * edge
        return tracks

    # Track from the same starting landmarks toward both ends of the loop, to limit drift.
    forwards, backwards = follow(1), follow(-1)
    phase = np.arange(count, dtype=float) / count
    phase = (phase * phase * (3 - 2 * phase))[:, None, None]
    combined = forwards * (1 - phase) + backwards * phase
    tracks = combined.copy()
    for _ in range(2):
        prediction = 0.60 * tracks + 0.20 * (np.roll(tracks, 1, axis=0) + np.roll(tracks, -1, axis=0))
        tracks = np.array([snap(row, pool, boundary) for row, pool, boundary in zip(prediction, candidates, perimeter)])
        tracks[0] = seeds
    return tracks


def generate(source_path, line_path):
    original = read_gif(source_path, 'RGBA')
    line_art = read_gif(line_path, 'L')
    durations = [delay for _, delay in line_art]
    if durations != [delay for _, delay in original]:
        raise ValueError('Source and line-art frames must have the same timing.')
    height, width = line_art[0][0].shape

    frames, curves, candidates = [], [], []
    for (rgba, _), (lines, _) in zip(original, line_art):
        alpha = rgba[:, :, 3] > 0
        source = cv2.cvtColor(rgba[:, :, :3].copy(), cv2.COLOR_RGB2GRAY)
        source[~alpha] = 255
        motion = cv2.resize(source, (width, height), interpolation=cv2.INTER_CUBIC)
        mask = cv2.resize(np.uint8(alpha), (width, height), interpolation=cv2.INTER_NEAREST)
        frames.append(cv2.GaussianBlur(motion, (0, 0), 0.65))
        curves.append(outline(mask, lines < 145))
        pool = inside_points(mask, lines)
        if len(pool) < INNER_POINTS:
            raise ValueError('Too few persistent line pixels to place the interior icons.')
        candidates.append(pool)

    interior = track_inner(frames, candidates, curves)
    points = np.concatenate([curves, interior], axis=1).round().astype(int)
    rows = np.concatenate([np.array(durations)[:, None], points.reshape(len(durations), -1)], axis=1)
    return {'width': width, 'height': height, 'outerCount': OUTER_POINTS, 'frames': rows.tolist()}


if __name__ == '__main__':
    cv2.setNumThreads(3)
    source, line_art, output = map(Path, sys.argv[1:])
    data = generate(source, line_art)
    with output.open('w', encoding='utf-8') as target:
        json.dump(data, target, separators=(',', ':'))
        target.write('\n')

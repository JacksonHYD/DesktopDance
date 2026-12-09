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
from scipy.interpolate import PchipInterpolator
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist


OUTER_POINTS = 126
INNER_POINTS = 60
EYE_POINTS = 6
MOUTH_POINTS = 16
# Right foot → rear neck → crown → front neck → right foot. Keep each arc's slots fixed.
OUTER_SECTIONS = (38, 10, 11, 67)
HEAD_SLOTS = np.cumsum(OUTER_SECTIONS)[:3]
NECK_KEYS = np.array([
    [0, 64, 50, 108, 43], [8, 55, 52, 99, 43], [9, 53, 54, 96, 43],
    [10, 39, 62, 80, 41], [16, 30, 74, 67, 47], [24, 39, 64, 82, 42],
    [32, 26, 79, 62, 51], [40, 20, 89, 49, 55], [56, 29, 81, 63, 50],
    [67, 43, 65, 87, 45], [72, 57, 56, 105, 46], [78, 63, 57, 110, 49],
    [79, 64, 50, 108, 43],
])
# Eye centers and mouth bounds, annotated on the 155x208 source for each clear change of expression.
FACE_KEYS = np.array([
    [0, 65, 25, 87, 26, 67, 31, 82, 36],
    [6, 69, 25, 89, 28, 68, 29, 86, 36],
    [8, 58, 28, 78, 28, 56, 33, 81, 46],
    [9, 52, 30, 75, 29, 52, 34, 78, 53],
    [10, 38, 51, 61, 45, 42, 52, 66, 71],
    [12, 34, 56, 56, 53, 36, 60, 63, 79],
    [16, 32, 69, 52, 63, 36, 70, 60, 89],
    [20, 29, 64, 49, 58, 33, 64, 59, 87],
    [24, 36, 53, 57, 48, 39, 55, 63, 77],
    [32, 24, 72, 43, 66, 30, 73, 52, 93],
    [40, 17, 81, 33, 73, 24, 76, 49, 98],
    [47, 29, 66, 49, 59, 31, 61, 58, 84],
    [56, 25, 70, 45, 63, 30, 68, 53, 88],
    [64, 30, 58, 50, 55, 33, 61, 59, 80],
    [67, 41, 44, 62, 41, 43, 47, 68, 64],
    [72, 58, 29, 80, 27, 56, 33, 82, 52],
    [78, 64, 26, 85, 27, 64, 31, 90, 51],
    [79, 65, 25, 87, 26, 67, 31, 82, 36],
])


def face_tracks(marks, mask, lines, guide=None):
    """Use landmark windows to find the existing eyelid and mouth strokes."""
    height, width = mask.shape
    grid_scale = np.array([width / 155, height / 208])
    left, right, mouth_min, mouth_max = marks.reshape(4, 2) * grid_scale
    axis = right - left
    axis /= np.linalg.norm(axis)
    down = np.array([-axis[1], axis[0]])
    dark = np.uint8((lines < 145) & (mask != 0))
    thickness = cv2.distanceTransform(dark, cv2.DIST_L2, 5)
    margin = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    y, x = np.where(dark)
    ink = np.column_stack([x, y])
    # Prefer the middle of a dark stroke over its antialiased edge.
    weight = 1.8 * thickness[y, x] + 0.18 * (145 - lines[y, x].astype(float)) / 145
    selected = []
    reserved = np.zeros(len(ink), dtype=bool)

    for eye in (left, right):
        along = (ink - eye) @ axis
        above = (ink - eye) @ down
        radius_x, radius_y = grid_scale * [7.8, 4.5]
        region = (along / radius_x) ** 2 + (above / radius_y) ** 2
        indices = np.flatnonzero((region <= 1) & ~reserved)
        if len(indices) < EYE_POINTS:
            indices = np.argsort(region + reserved * 1000)[:12]
        # Sample by the observed extent of the eyelid pixels, including partially hidden eyes.
        positions = np.linspace(*np.percentile(along[indices], [12, 88]), EYE_POINTS)
        cost = ((positions[:, None] - along[indices]) ** 2 + 1.15 * above[indices] ** 2
                + np.maximum(0, 3 - margin[y[indices], x[indices]]) - weight[indices])
        if guide is not None:
            cost += 0.5 * cdist(guide[len(selected):len(selected) + EYE_POINTS], ink[indices], 'sqeuclidean')
        _, matched = linear_sum_assignment(cost)
        picked = indices[matched]
        selected.extend(picked)
        reserved |= cdist(ink, ink[picked], 'sqeuclidean').min(axis=1) < 9

    midpoint = (mouth_min + mouth_max) * 0.5
    half_size = (mouth_max - mouth_min) * 0.5
    relative = (ink - midpoint) / half_size
    # Rank each direction by the actual ink in the mouth window. A darker outer lip
    # gets priority over a shorter internal tooth line in the same direction.
    pad = grid_scale * [1.5, 1.5]
    outside = np.maximum(np.abs(ink - midpoint) - half_size - pad, 0)
    region = np.sum(outside ** 2, axis=1)
    indices = np.flatnonzero((region == 0) & ~reserved)
    if len(indices) < MOUTH_POINTS:
        indices = np.argsort(region + reserved * 1000)[:32]
    angles = np.arctan2(relative[indices, 1], relative[indices, 0])
    directions = np.linspace(0, 2 * np.pi, MOUTH_POINTS, endpoint=False)
    radial = np.linalg.norm(relative[indices], axis=1)
    cost = (27 * (1 - np.cos(angles - directions[:, None])) + 12 * (radial - 1) ** 2
            - weight[indices] + 1.4 * np.maximum(0, 2 - margin[y[indices], x[indices]]))
    if guide is not None:
        cost += 0.18 * cdist(guide[2 * EYE_POINTS:], ink[indices], 'sqeuclidean')
    _, matched = linear_sum_assignment(cost)
    selected.extend(indices[matched])
    return ink[selected]


def read_gif(path, mode):
    with Image.open(path) as gif:
        return [(np.asarray(f.convert(mode)), f.info['duration']) for f in ImageSequence.Iterator(gif)]


def outline(mask, ink, neck):
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    points = max(contours, key=cv2.contourArea)[:, 0, :]
    # Start at the right foot. A fixed contact keeps positions on the closed curve in phase.
    foot = points[:, 1] >= points[:, 1].max() - 3
    start = np.flatnonzero(foot)[np.argmax(points[foot, 0])]
    points = np.roll(points, -start, axis=0).astype(float)
    top = points[:, 1].min()
    crown_x = np.median(points[points[:, 1] <= top + 4, 0])
    crown = np.argmin(np.sum((points - [crown_x, top]) ** 2, axis=1))
    height, width = mask.shape
    front, rear = neck.reshape(2, 2) * [width / 155, height / 208]
    back_neck = np.argmin(np.sum((points[:crown] - rear) ** 2, axis=1))
    front_neck = crown + 1 + np.argmin(np.sum((points[crown + 1:] - front) ** 2, axis=1))
    splits = (0, back_neck, crown, front_neck, len(points))
    if any(a >= b for a, b in zip(splits, splits[1:])):
        raise ValueError('The head and body outline arcs are not in order.')
    points = np.vstack([points, points[0]])
    distance = np.r_[0, np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
    at = np.concatenate([np.linspace(distance[a], distance[b], count, endpoint=False)
                         for a, b, count in zip(splits, splits[1:], OUTER_SECTIONS)])
    sampled = np.column_stack([np.interp(at, distance, coord) for coord in points.T])
    # The cleaned gif has the visible stroke center within a few pixels of the alpha boundary.
    dark_y, dark_x = np.where(ink)
    dark = np.column_stack([dark_x, dark_y])
    return dark[np.argmin(cdist(sampled, dark, 'sqeuclidean'), axis=1)].astype(float)


def guide_faces(curves, tracks):
    """Smooth feature tracking in head coordinates, then let the caller resnap to real ink."""
    rear, crown, front = np.asarray(curves)[:, HEAD_SLOTS].transpose(1, 0, 2)
    centers = 0.5 * (front + rear)
    basis = np.stack([rear - front, crown - centers], axis=2)
    local = np.linalg.solve(basis, (np.asarray(tracks) - centers[:, None]).transpose(0, 2, 1))
    smooth = 0.64 * local + 0.14 * (np.roll(local, 1, axis=0) + np.roll(local, -1, axis=0))
    smooth += 0.04 * (np.roll(local, 2, axis=0) + np.roll(local, -2, axis=0))
    return (basis @ smooth).transpose(0, 2, 1) + centers[:, None]


def inside_points(mask, gray, face):
    away_from_outline = cv2.distanceTransform(mask, cv2.DIST_L2, 5) > 6
    dark = np.uint8((gray < 145) & away_from_outline)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    keep = stats[:, cv2.CC_STAT_AREA] >= 8
    keep[0] = False
    y, x = np.where(keep[labels])
    pool = np.column_stack([x, y]).astype(float)
    # The face already has dedicated points. Keep body icons off its small strokes.
    return pool[cdist(pool, face).min(axis=1) > 10]


def seed_inner(candidates, perimeter, size):
    # Preserve the hands and forearms ahead of less distinctive body strokes.
    width, height = size
    marks = np.array([[45, 96], [67, 103], [32, 99], [78, 101], [29, 82], [101, 82]], dtype=float)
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

    frames, masks, curves, candidates, face = [], [], [], [], []
    times = np.r_[0, np.cumsum(durations)]
    marks = PchipInterpolator(times[FACE_KEYS[:, 0]], FACE_KEYS[:, 1:], axis=0)(times[:-1])
    necks = PchipInterpolator(times[NECK_KEYS[:, 0]], NECK_KEYS[:, 1:], axis=0)(times[:-1])
    for (rgba, _), (lines, _), features, neck in zip(original, line_art, marks, necks):
        alpha = rgba[:, :, 3] > 0
        source = cv2.cvtColor(rgba[:, :, :3].copy(), cv2.COLOR_RGB2GRAY)
        source[~alpha] = 255
        motion = cv2.resize(source, (width, height), interpolation=cv2.INTER_CUBIC)
        mask = cv2.resize(np.uint8(alpha), (width, height), interpolation=cv2.INTER_NEAREST)
        frames.append(cv2.GaussianBlur(motion, (0, 0), 0.65))
        masks.append(mask)
        curves.append(outline(mask, lines < 145, neck))
        face.append(face_tracks(features, mask, lines))

    guide = guide_faces(curves, face)
    for i, ((lines, _), mask, features, neck) in enumerate(zip(line_art, masks, marks, necks)):
        facial_points = face_tracks(features, mask, lines, guide[i])
        assert (lines[facial_points[:, 1], facial_points[:, 0]] < 145).all()
        ink = lines < 145
        ink[facial_points[:, 1], facial_points[:, 0]] = False
        curves[i] = outline(mask, ink, neck)
        face[i] = facial_points
        pool = inside_points(mask, lines, facial_points)
        if len(pool) < INNER_POINTS:
            raise ValueError('Too few persistent line pixels to place the interior icons.')
        candidates.append(pool)

    interior = track_inner(frames, candidates, curves)
    points = np.concatenate([curves, interior, face], axis=1).round().astype(int)
    rows = np.concatenate([np.array(durations)[:, None], points.reshape(len(durations), -1)], axis=1)
    return {'width': width, 'height': height, 'outerCount': OUTER_POINTS, 'headSlots': HEAD_SLOTS.tolist(),
            'faceCount': len(face[0]), 'frames': rows.tolist()}


if __name__ == '__main__':
    cv2.setNumThreads(3)
    source, line_art, output = map(Path, sys.argv[1:])
    data = generate(source, line_art)
    with output.open('w', encoding='utf-8') as target:
        json.dump(data, target, separators=(',', ':'))
        target.write('\n')

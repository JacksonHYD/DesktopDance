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
from scipy.ndimage import gaussian_filter1d, median_filter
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
# Right eyelid shifts rapidly left and down on these source frames.
RIGHT_EYE_KEYS = np.array([
    [49, 38.75, 59.88], [50, 35.88, 61.88], [51, 31.38, 67.13],
    [52, 32.38, 67.38], [53, 35.25, 68.63], [54, 35.75, 68.25],
])
# Red contours registered to the 155×208 source, plus two traced poses in the fast dive.
# Slots start at the screen-right rim and return by the upper lip.
LIP_KEYS = {
    7: [[84.2,35],[82.9,37],[80.9,39],[77.1,40.6],[72,38.5],[68.2,39.3],[61.9,39.8],[60.1,38.8],
        [61.1,32.2],[61.4,32.2],[63.9,31.2],[67.2,29.4],[72,29.9],[75.8,30.9],[80.4,31.2],[83.7,32.7]],
    10: [[64.7,62.5],[63.7,65.8],[61.7,68.8],[58.2,71.3],[53.1,71.6],[48.6,70.6],[45.8,68],[45,65],
         [42.2,62.5],[40.7,58.9],[50.1,60.4],[51.6,59.9],[53.1,58.9],[55.6,58.2],[64.5,54.4],[65,58.9]],
    15: [[59.8,78.9],[59.1,82.2],[57.3,85.2],[53.8,87.7],[48.7,87.7],[44.9,85.7],[42.1,83.7],[40.3,81.4],
         [37.3,78.9],[37.3,75.3],[46.9,77.6],[47.9,77.3],[48.7,76.6],[50.2,76.1],[59.6,70.7],[60.6,75.1]],
    31: [[52,84.2],[52,88.5],[49.7,92.5],[45.1,94.8],[40.1,93.6],[37,91],[34.7,89],[32.5,87],
         [28.9,84.2],[28.7,79.9],[37,81.4],[38.5,80.6],[40.3,79.4],[45.1,73.5],[49.9,75.6],[51.5,80.1]],
    51: [[47,84],[47.5,89],[45,92],[42,94.5],[39,95],[35,95],[32,93.5],[28,92],
         [25,89],[23,84],[29,85],[33,82],[36.5,76],[39,71],[44,73],[46,80]],
    52: [[47,84],[48,88],[46,91],[44,93],[41,95],[37,95],[34,93.5],[30,91],
         [25,89],[23,86],[29,87],[33,83],[36,78],[38,72],[43,72],[46,79]],
}
LIP_DIVE = {
    49: (26, 64, 50, 89, 45), 50: (25, 66, 50, 91, 43),
    53: (25, 73, 48, 95, 39), 54: (25, 72, 50, 94, 41),
}


def lip_guides(times, size):
    shapes = {key: np.array(points) for key, points in LIP_KEYS.items()}
    bounds = {int(row[0]): row[5:9] for row in FACE_KEYS}
    profiles = {}
    for index, points in shapes.items():
        low, high = points.min(axis=0), points.max(axis=0)
        bounds[index] = np.r_[low, high]
        profiles[index] = (points - low) / (high - low)
    for index, (left, top, right, bottom, corner) in LIP_DIVE.items():
        bounds[index] = [left, top, right, bottom]
        profile = profiles[31].copy()
        shift = (corner - left) / (right - left) - profile[13, 0]
        profile[12:15, 0] += shift * np.array([0.5, 1, 0.5])
        profiles[index] = profile
    profiles[0] = profiles[79] = profiles[7]
    profiles[72] = profiles[15]
    for index in (56, 67):
        profiles[index] = profiles[31]
    pkeys = sorted(profiles)
    bkeys = sorted(bounds)
    shape = PchipInterpolator(times[pkeys], [profiles[k] for k in pkeys], axis=0)(times[:-1])
    box = PchipInterpolator(times[bkeys], [bounds[k] for k in bkeys], axis=0)(times[:-1])
    return (box[:, None, :2] + shape * (box[:, None, 2:] - box[:, None, :2])) * (np.asarray(size) / [155, 208])


def snap_lips(lines, proposed):
    """Constrain matching to the outside of the mouth component, excluding teeth and tongue."""
    x, y = proposed.min(axis=0).astype(int) - 4
    right, bottom = proposed.max(axis=0).astype(int) + 5
    dark = np.uint8(lines[y:bottom, x:right] < 145)
    closed = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    exterior = np.zeros_like(dark)
    cv2.drawContours(exterior, contours, -1, 1, thickness=4)
    row, col = np.where(dark & exterior)
    rim = np.column_stack([col + x, row + y])
    cost = cdist(proposed, rim, 'sqeuclidean')
    # When the lip stroke is broken or meets the head outline, retain the annotated
    # continuation instead of borrowing an interior line.
    cost = np.column_stack([cost, np.full((MOUTH_POINTS, MOUTH_POINTS), 17.0)])
    _, selected = linear_sum_assignment(cost)
    result = proposed.copy()
    on_ink = selected < len(rim)
    result[on_ink] = rim[selected[on_ink]]
    return result.round().astype(int)


def estimate_eyes(marks, mask, lines):
    """Locate the two eyelid strokes before their head-local temporal pass."""
    height, width = mask.shape
    grid_scale = np.array([width / 155, height / 208])
    left, right = marks.reshape(2, 2) * grid_scale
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
        _, matched = linear_sum_assignment(cost)
        picked = indices[matched]
        selected.extend(picked)
        reserved |= cdist(ink, ink[picked], 'sqeuclidean').min(axis=1) < 9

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


def head_space(curves):
    rear, crown, front = np.asarray(curves)[:, HEAD_SLOTS].transpose(1, 0, 2)
    centers = 0.5 * (front + rear)
    basis = np.stack([rear - front, crown - centers], axis=2)
    return centers, basis


def guide_faces(curves, tracks):
    """Smooth feature tracking in head coordinates, then let the caller resnap to real ink."""
    centers, basis = head_space(curves)
    local = np.linalg.solve(basis, (np.asarray(tracks) - centers[:, None]).transpose(0, 2, 1))
    smooth = 0.64 * local + 0.14 * (np.roll(local, 1, axis=0) + np.roll(local, -1, axis=0))
    smooth += 0.04 * (np.roll(local, 2, axis=0) + np.roll(local, -2, axis=0))
    # An eyelid stays at a consistent place on the head. A one-frame wrong edge should
    # never change that placement, including where one eye nearly merges with the silhouette.
    eyes = local[:, :, :2 * EYE_POINTS]
    regular = gaussian_filter1d(median_filter(eyes, size=(7, 1, 1), mode='wrap'), 1.35, axis=0, mode='wrap')
    smooth[:, :, :2 * EYE_POINTS] = 0.82 * regular + 0.18 * np.median(regular, axis=0)
    return (basis @ smooth).transpose(0, 2, 1) + centers[:, None]


def stabilize_eyes(lines, mask, guide, mouth):
    """Put a fixed row of slots on the nearest supported eye stroke, or leave a slot hidden."""
    dark = np.uint8((lines < 145) & (mask != 0))
    y, x = np.where(dark)
    ink = np.column_stack([x, y])
    core = cv2.distanceTransform(dark, cv2.DIST_L2, 5)[y, x]
    rim = cv2.distanceTransform(mask, cv2.DIST_L2, 5)[y, x]
    reserved = cdist(ink, mouth, 'sqeuclidean').min(axis=1) <= 4
    points, opacity = [], []
    for start in range(0, 2 * EYE_POINTS, EYE_POINTS):
        target = guide[start:start + EYE_POINTS]
        distance = cdist(target, ink)
        candidates = np.flatnonzero((distance.min(axis=0) <= 7.5) & ~reserved)
        delta = distance[:, candidates]
        # Dummy points beat a jump away from the expected eyelid. Such slots fade out.
        cost = delta ** 2 - 0.9 * core[candidates] + 1.2 * np.maximum(0, 2 - rim[candidates])
        cost = np.column_stack([cost, np.full((EYE_POINTS, EYE_POINTS), 53.0)])
        _, picks = linear_sum_assignment(cost)
        for slot, pick in enumerate(picks):
            if pick >= len(candidates):
                points.append(target[slot])
                opacity.append(0)
                continue
            index = candidates[pick]
            reserved[index] = True
            points.append(ink[index])
            strength = np.clip((7.5 - delta[slot, pick]) / 3.2, 0, 1)
            opacity.append(round(100 * strength * strength * (3 - 2 * strength)))
    return np.array(points).round().astype(int), opacity


def bridge_eye_gaps(curves, face, opacity, line_art, times):
    """Carry eyelids through brief gaps in the source in the same space as the moving head."""
    centers, basis = head_space(curves)
    eyes = np.asarray(face)[:, :2 * EYE_POINTS].astype(float)
    confidence = np.asarray(opacity).copy()
    local = np.linalg.solve(basis, (eyes - centers[:, None]).transpose(0, 2, 1)).transpose(0, 2, 1)
    count = len(eyes)
    repaired = np.zeros(confidence.shape, dtype=bool)
    for slot in range(2 * EYE_POINTS):
        clean = np.flatnonzero(confidence[:, slot] >= 55)
        for start, end in zip(clean, np.r_[clean[1:], clean[:1] + count]):
            if not 1 < end - start <= 5:
                continue
            end_time = times[end % count] + (times[-1] if end >= count else 0)
            for index in range(start + 1, end):
                i = index % count
                frame_time = times[i] + (times[-1] if index >= count else 0)
                mix = (frame_time - times[start]) / (end_time - times[start])
                point = (1 - mix) * local[start, slot] + mix * local[end % count, slot]
                eyes[i, slot] = centers[i] + basis[i] @ point
                confidence[i, slot] = round((1 - mix) * confidence[start, slot] + mix * confidence[end % count, slot])
                repaired[i, slot] = True

    for i, (lines, _) in enumerate(line_art):
        y, x = np.where(lines < 145)
        ink = np.column_stack([x, y])
        blocked = np.vstack([eyes[i, ~repaired[i]], face[i][2 * EYE_POINTS:]])
        available = ink[cdist(ink, blocked, 'sqeuclidean').min(axis=1) > 1]
        for slot in np.flatnonzero(repaired[i]):
            cost = np.sum((available - eyes[i, slot]) ** 2, axis=1)
            closest = np.argmin(cost)
            if cost[closest] <= 4:
                eyes[i, slot] = available[closest]
                available = np.delete(available, closest, axis=0)
        face[i][:2 * EYE_POINTS] = eyes[i].round().astype(int)
    # Temper genuine occlusion changes without adding a stroke in a long unsupported gap.
    softened = gaussian_filter1d(confidence.astype(float), 0.7, axis=0, mode='wrap')
    return np.minimum(confidence * 1.35, softened).round().astype(int).tolist()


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


def pin_forearm_slot(tracks, candidates):
    # The 40th interior slot used to jump between the head and the two arms.
    # Place it between the two persistent points on the right forearm instead.
    slot, upper, lower = 39, 38, 5
    for row, pool in zip(tracks, candidates):
        forearm = 0.45 * row[upper] + 0.55 * row[lower]
        occupied = np.delete(row, slot, axis=0)
        separation = cdist(pool, occupied, 'sqeuclidean').min(axis=1)
        cost = np.sum((pool - forearm) ** 2, axis=1)
        cost += 3 * np.maximum(0, 4 - np.sqrt(separation)) ** 2
        cost[separation == 0] = np.inf
        row[slot] = pool[np.argmin(cost)]


def generate(source_path, line_path):
    original = read_gif(source_path, 'RGBA')
    line_art = read_gif(line_path, 'L')
    durations = [delay for _, delay in line_art]
    if durations != [delay for _, delay in original]:
        raise ValueError('Source and line-art frames must have the same timing.')
    height, width = line_art[0][0].shape

    frames, masks, curves, candidates, face, eye_alpha = [], [], [], [], [], []
    times = np.r_[0, np.cumsum(durations)]
    left = PchipInterpolator(times[FACE_KEYS[:, 0]], FACE_KEYS[:, 1:3], axis=0)(times[:-1])
    right_keys = {int(row[0]): row[3:5] for row in FACE_KEYS}
    right_keys.update({int(row[0]): row[1:] for row in RIGHT_EYE_KEYS})
    indices = sorted(right_keys)
    right = PchipInterpolator(times[indices], [right_keys[i] for i in indices], axis=0)(times[:-1])
    marks = np.column_stack([left, right])
    lips = lip_guides(times, (width, height))
    necks = PchipInterpolator(times[NECK_KEYS[:, 0]], NECK_KEYS[:, 1:], axis=0)(times[:-1])
    for (rgba, _), (lines, _), features, neck, lip in zip(original, line_art, marks, necks, lips):
        alpha = rgba[:, :, 3] > 0
        source = cv2.cvtColor(rgba[:, :, :3].copy(), cv2.COLOR_RGB2GRAY)
        source[~alpha] = 255
        motion = cv2.resize(source, (width, height), interpolation=cv2.INTER_CUBIC)
        mask = cv2.resize(np.uint8(alpha), (width, height), interpolation=cv2.INTER_NEAREST)
        frames.append(cv2.GaussianBlur(motion, (0, 0), 0.65))
        masks.append(mask)
        curves.append(outline(mask, lines < 145, neck))
        face.append(np.vstack([estimate_eyes(features, mask, lines), snap_lips(lines, lip)]))

    guide = guide_faces(curves, face)
    for i, ((lines, _), mask) in enumerate(zip(line_art, masks)):
        mouth = face[i][2 * EYE_POINTS:]
        eyes, opacity = stabilize_eyes(lines, mask, guide[i], mouth)
        facial_points = np.vstack([eyes, mouth])
        eye_alpha.append(opacity)
        visible = eyes[np.asarray(opacity) > 0]
        assert (lines[visible[:, 1], visible[:, 0]] < 145).all()
        face[i] = facial_points

    eye_alpha = bridge_eye_gaps(curves, face, eye_alpha, line_art, times)
    for i, ((lines, _), mask, neck) in enumerate(zip(line_art, masks, necks)):
        visible = face[i][np.r_[np.asarray(eye_alpha[i]) > 0, np.ones(MOUTH_POINTS, dtype=bool)]]
        ink = lines < 145
        ink[visible[:, 1], visible[:, 0]] = False
        curves[i] = outline(mask, ink, neck)
        pool = inside_points(mask, lines, visible)
        if len(pool) < INNER_POINTS:
            raise ValueError('Too few persistent line pixels to place the interior icons.')
        candidates.append(pool)

    interior = track_inner(frames, candidates, curves)
    pin_forearm_slot(interior, candidates)
    points = np.concatenate([curves, interior, face], axis=1).round().astype(int)
    rows = np.concatenate([np.array(durations)[:, None], points.reshape(len(durations), -1)], axis=1)
    return {'width': width, 'height': height, 'outerCount': OUTER_POINTS, 'headSlots': HEAD_SLOTS.tolist(),
            'faceCount': len(face[0]), 'eyeAlpha': eye_alpha, 'frames': rows.tolist()}


if __name__ == '__main__':
    cv2.setNumThreads(3)
    source, line_art, output = map(Path, sys.argv[1:])
    data = generate(source, line_art)
    with output.open('w', encoding='utf-8') as target:
        json.dump(data, target, separators=(',', ':'))
        target.write('\n')

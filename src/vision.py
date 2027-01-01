"""Fishing cues in the normalized 960 by 540 client image."""
from dataclasses import dataclass
from pathlib import Path
import cv2
import numpy as np

with np.load(Path(__file__).with_name("signals.npz"), allow_pickle=False) as data:
    FEATURES = {name: data[name] for name in data.files}


@dataclass(frozen=True)
class Pose:
    name: str
    score: float
    x: int
    foot: int
    facing: int  # left -1, right +1


def visible(frame):
    """Require lit masks or silk HUD and rule out a darkened menu."""
    hud = frame[23:117, 24:369]
    return cv2.countNonZero(cv2.inRange(hud, (142, 147, 161), (255, 255, 255))) > 190


def colors(img):
    white = cv2.inRange(img, (126, 142, 162), (255, 255, 255))
    red = cv2.inRange(img, (15, 0, 120), (178, 99, 255))
    # Green ambient light can lift both cool channels of the cloak. Keep
    # salmon highlights only when red still leads both green and blue.
    b, g, r = cv2.split(img)
    tinted = cv2.inRange(img, (10, 100, 138), (190, 185, 255))
    tinted &= cv2.inRange(cv2.subtract(r, cv2.max(b, g)), 30, 255)
    return cv2.addWeighted(white, 1., red | tinted, .75, 0.)


def pose(frame, names=("stand", "wait"), facing=0, near=None):
    if near:
        x, foot = near
        x0, y0 = max(0, x-156), max(0, foot-182)
        x1, y1 = min(960, x+156), min(540, foot+46)
    else:
        x0, y0, x1, y1 = 54, 68, 906, 540
    mask = colors(frame[y0:y1, x0:x1])
    small = cv2.resize(mask, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    best = Pose("", -1., 0, 0, 0)
    for name in names:
        for side in (facing,) if facing else (-1, 1):
            pat = FEATURES[name]
            if side == 1:
                pat = cv2.flip(pat, 1)
            _, score, _, (left, top) = cv2.minMaxLoc(cv2.matchTemplate(small, pat, cv2.TM_CCOEFF_NORMED))
            if score > best.score:
                best = Pose(name, score, x0 + 2*left + 42, y0 + 2*top + 116, side)
    return best


def glow_distance(before, frame, player, shift, foot=None, target=None):
    """Find new glows and dark drops behind the cast, measured from its original stance."""
    # After walking uphill, keep the search above the new foot level and
    # around the observed drop. Distant scenery scrolls at a different speed.
    offsets = np.arange(22, 340)
    if target is not None:
        offsets = offsets[np.abs(offsets - target) <= 34]
    previous = player.x - player.facing * offsets
    current = previous + round(shift)
    valid = (previous >= 0) & (previous < 960) & (current >= 0) & (current < 960)
    if valid.sum() < 43:
        return None
    y = player.foot if foot is None else foot
    # The lip of a sloping bank can brighten right at the boot after a step.
    rows = slice(y - 58, y - 4 if target is not None else y + 4)
    patch = frame[rows, current[valid]]
    b, g, r = cv2.split(patch.astype(np.int16))
    # Rolling waves briefly brighten the bank without creating an item glow.
    brighter = r - before[rows, previous[valid], 2] > 55
    # The diffuse highlight is warmer than the water and less saturated than the cloak.
    warm = (r > 108) & (r < 223) & (g > 92) & (r >= b-24) & (3*g >= 2*r)
    power = np.convolve((brighter & warm).sum(axis=0), np.ones(39), mode='same')
    peak = int(np.argmax(power))
    if power[peak] >= 119:
        return int(offsets[valid][peak])
    if target is not None:
        return None
    # A dark, rolling shell can cover its own halo against a bright bank.
    # Only compare new outlines while stationary, away from the waterline.
    rows = slice(y - 72, y - 8)
    old = cv2.cvtColor(before[rows, previous[valid]], cv2.COLOR_BGR2GRAY)
    new = cv2.cvtColor(frame[rows, current[valid]], cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(new, 60, 125)
    edges[cv2.dilate(cv2.Canny(old, 60, 125), None, iterations=2) != 0] = 0
    count = np.convolve((edges > 0).sum(axis=0), np.ones(43), mode="same")
    count[(offsets[valid] < 70) | (offsets[valid] > 250)] = 0
    peak = int(np.argmax(count))
    if count[peak] < 130:
        return None
    window = slice(max(0, peak-21), peak+22)
    if (cv2.subtract(old[:, window], new[:, window]) > 30).sum() < 150:
        return None
    return int(offsets[valid][peak])


def prompt(frame, x, foot):
    """Find the pickup label above a nearby drop. Return score and horizontal center."""
    left, right = max(0, x-150), min(960, x+150)
    top, bottom = max(0, foot-289), min(540, foot-36)
    gray = cv2.cvtColor(frame[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, None, fx=.75, fy=.75, interpolation=cv2.INTER_AREA)
    _, score, _, (px, _) = cv2.minMaxLoc(cv2.matchTemplate(small, FEATURES["pick"], cv2.TM_CCOEFF_NORMED))
    return score, round(left + (px + 27)/.75)


def flash(frame, x, foot):
    crop = frame[foot-105:foot+12, x-87:x+87]
    return cv2.countNonZero(cv2.inRange(crop, (176, 193, 209), (255, 255, 255)))


def strike(frame, stance, prev=None):
    """Find a bright diagonal against the line, checking its onset in live footage."""
    x, y, direction = stance.x, stance.foot, stance.facing
    # A streak slopes against the line. Test its sign in place so a right
    # cast does not require mirroring the entire frame.
    if direction == 1:
        left, right = x + 77, min(960, x + 586)
    else:
        left, right = max(0, x - 585), x - 76
    if right - left < 29:
        return 0
    top = max(115, y - 132)
    crop = frame[top:min(y+205, 539), left:right]
    if crop.size == 0:
        return 0
    whites = cv2.inRange(crop, (115, 151, 177), (255, 255, 255))
    # Keep streaks with a dense bright core and a long diagonal major axis.
    _, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(whites, None))
    best = 0
    for i, (u, v, w, h, count) in enumerate(stats[1:], 1):
        if top + v + h < y - 20:
            continue
        if not (18 <= w <= 106 and 23 <= h <= 110 and 260 <= count <= 3600):
            continue
        cell = (labels[v:v+h, u:u+w] == i) & (whites[v:v+h, u:u+w] != 0)
        m = cv2.moments(cell.astype(np.uint8), True)
        if m["m00"] < 119:
            continue
        corr = m["mu11"] / max(1., (m["mu20"] * m["mu02"])**.5)
        if -direction * corr > .51 and .29 < w/h < 2.2 and m["mu02"] / m["m00"] > 24:
            if prev is not None:
                # A pale plant can match the diagonal as the camera sways.
                # Check the candidate alone, including a small motion margin.
                row, col = top + v, left + u
                a, b = max(0, row - 2), max(0, col - 2)
                old = cv2.dilate(prev[a:row+h+2, b:col+w+2, 2], None, iterations=2)
                gain = cv2.subtract(crop[v:v+h, u:u+w, 2], old[row-a:row-a+h, col-b:col-b+w])
                if np.count_nonzero(gain[cell] >= 35) < 30:
                    continue
            best = max(best, int(m["m00"]))
    return best

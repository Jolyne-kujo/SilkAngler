"""Conservative checks for a short pickup step in a normalized game frame."""

import cv2
import numpy as np


def deck(frame, x, y, direction, distance):
    """Require textured ground along the planned step and eight pixels beyond it.

    This tests visible continuity only. An occluded route or an off-screen endpoint
    is unsafe even if the character was able to stand at the start.
    """
    if direction not in (-1, 1) or distance <= 0:
        return False
    end = x + direction * (int(np.ceil(distance)) + 8)
    left, right = sorted((x, end))
    if left < 1 or right >= frame.shape[1] - 1 or y < 8 or y + 18 > frame.shape[0]:
        return False

    # A few pixels of idle motion and a sloping bank can push the visible
    # edge away from the nominal boot height. Check each complete path
    # separately, so different rows cannot be spliced to bridge a hole.
    for level in (y, y-4, y+4):
        if 8 <= level <= frame.shape[0]-18 and _continuous(frame, left, right, level):
            return True
    return False


def _continuous(frame, left, right, y):
    strip = cv2.cvtColor(frame[y-8:y+18, left-1:right+2], cv2.COLOR_BGR2GRAY)
    vertical = cv2.absdiff(strip[2:, 1:-1], strip[:-2, 1:-1])
    horizontal = cv2.absdiff(strip[:, 2:], strip[:, :-2])

    # A waterline can have a strong edge. Look for several changes in depth
    # around foot level, with some lateral detail even on a smooth incline.
    depth = (vertical > 5).sum(axis=0)
    support = (vertical[:14].max(axis=0) >= 14) & (vertical.mean(axis=0) >= 7)
    support &= horizontal.mean(axis=0) >= 1.8
    coverage = support.mean()
    if coverage < .70:
        return False

    # A wide average lets the two bright edges of a hole hide its empty center.
    # Keep the weakest span, including gaps between the foot and the destination.
    window = np.ones(8, dtype=np.int32)
    weakest = np.convolve(support, window, "valid").min()
    detail = np.convolve(depth, window, "valid").min()
    if weakest >= 3 and detail >= 80:
        return True
    # A leaf tip can hide some vertical detail on a short step. Require
    # stronger support across the route and in every eight-column span.
    return bool(right - left <= 36 + 8 and coverage >= .85 and weakest >= 4 and detail >= 72)

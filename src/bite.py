"""Detect a newly illuminated fan of streaks in consecutive 960 × 540 BGR views."""

import cv2
import numpy as np


def transient(frame, prev, stance) -> int:
    """Count new pixels in the strongest bite candidate during a steady wait."""
    if prev is None or stance.name != "wait" or stance.score <= .87:
        return 0
    x, y, side = stance.x, stance.foot, stance.facing
    left, right = (x + 90, 960) if side == 1 else (0, x - 89)
    top, bottom = max(115, y - 132), min(540, y + 185)
    if right - left < 14 or top >= bottom:
        return 0

    # Compare with a small neighborhood to suppress moving outlines during shake.
    old = cv2.extractChannel(prev[top:bottom, left:right], 2)
    b, g, r = cv2.split(frame[top:bottom, left:right])
    gain = cv2.subtract(r, cv2.dilate(old, None, iterations=2))
    mask = cv2.inRange(frame[top:bottom, left:right], (63, 80, 93), (255, 255, 255))
    mask &= cv2.inRange(gain, 45, 255)
    mask &= cv2.inRange(cv2.subtract(b, r), 0, 16)
    # Green light tints the thin tips more than the center of the fan.
    mask &= cv2.inRange(cv2.subtract(g, r), 0, 32)

    _, labels, boxes, _ = cv2.connectedComponentsWithStats(cv2.dilate(mask, None))
    best = 0
    for label, (u, v, w, h, size) in enumerate(boxes[1:], 1):
        # Rising luminous pods form a bright crescent well above the water.
        if top + v + h < y - 20:
            continue
        if not (11 <= w <= 116 and 17 <= h <= 116 and 145 <= size <= 3800 and .26 < w/h < 2.1):
            continue
        patch = np.s_[v:v+h, u:u+w]
        lit = (labels[patch] == label) & (mask[patch] != 0)
        m = cv2.moments(lit.astype(np.uint8), True)
        area = m["m00"]
        if area < 85 or gain[patch][lit].mean() < 70 or r[patch][lit].max() < 137:
            continue

        # The narrow-axis variance rejects a straight line even when it is diagonal.
        xx, yy, xy = (m[k] / area for k in ("mu20", "mu02", "mu11"))
        across = .5 * (xx + yy - ((xx - yy)**2 + 4*xy**2)**.5)
        slope = side * xy / max(1., (xx*yy)**.5)
        edge = left + u + w >= 920 if side == 1 else left + u <= 40
        if slope < -.52:
            # Near the screen edge only the upper tips may be visible.
            accepted = (edge and across > 2.2 and yy > 14) or (
                area >= 180 and across > 4 and yy > 30
            )
        else:
            # A streak sloping along the fishing line needs a broad, flared core.
            accepted = (area >= 310 and h >= 30 and across > 11 and yy > 56
                        and (slope > .55 or (slope > .28 and h > 1.5*w)))
        if accepted:
            best = max(best, int(area))
    return best

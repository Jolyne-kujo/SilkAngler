"""Estimate screen-space motion of the ground relative to the first cast."""

from statistics import median

import cv2
import numpy as np


class Anchor:
    """Track independent ground patches in a 960×540 BGR view, without accumulating drift."""

    def __init__(self, frame: np.ndarray, x: int, foot_y: int):
        self._tiles = []
        # Work at half resolution. Keep the templates below the moving character.
        y = max(0, min(int(foot_y) + 2, frame.shape[0] - 40)) // 2 * 2
        self._top = max(0, y - 32)
        self._bottom = min(y + 72, frame.shape[0])
        self._row = (y - self._top) // 2
        ground = self._edges(frame)
        for offset in range(-96, 97, 32):
            left = int(x) // 2 - 15 + offset
            if 0 <= left <= ground.shape[1] - 30:
                patch = ground[self._row:self._row + 20, left:left + 30]
                if patch.std() >= 10:
                    self._tiles.append((left, patch.copy()))

    def _edges(self, frame: np.ndarray) -> np.ndarray:
        strip = frame[self._top:self._bottom]
        gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (gray.shape[1] // 2, gray.shape[0] // 2),
                           interpolation=cv2.INTER_AREA)
        # Ignore horizontal water lines and smooth lighting changes.
        return cv2.Sobel(small, cv2.CV_32F, 1, 0)

    def shift(self, frame: np.ndarray) -> float | None:
        """Return ground displacement in pixels, positive right, or None if ambiguous."""
        ground = self._edges(frame)
        votes = []
        for left, patch in self._tiles:
            start = max(0, left - 152)
            region = ground[:, start:left + patch.shape[1] + 152]
            scores = cv2.matchTemplate(region, patch, cv2.TM_CCORR_NORMED)
            _, score, _, (col, row) = cv2.minMaxLoc(scores)
            if score < .57 or col == 0 or col == scores.shape[1] - 1:
                continue
            a, b, c = map(float, scores[row, col - 1:col + 2])
            scores[:, max(0, col - 2):col + 3] = -1
            if score - scores.max() < .10:
                continue
            # Interpolate the local correlation peak before restoring full pixels.
            subpixel = (c - a) / (2 * (2 * b - a - c) + 1e-6)
            votes.append((2 * (start + col - left + subpixel), 2 * (row - self._row)))

        if len(votes) < 2:
            return None
        dx, dy = map(median, zip(*votes))
        aligned = [u for u, v in votes if abs(u - dx) <= 3 and abs(v - dy) <= 3]
        if len(aligned) * 2 <= len(votes):
            return None
        return float(median(aligned))

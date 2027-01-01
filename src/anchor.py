"""Track camera motion using shoreline landmarks and ground texture."""

from statistics import median

import cv2
import numpy as np


class Anchor:
    """Compare each 960×540 BGR frame directly with the initial fishing spot."""

    def __init__(self, frame: np.ndarray, x: int, foot_y: int):
        # Compute all search bands on one half-resolution horizontal gradient.
        foot = int(foot_y) // 2 * 2
        floor = max(0, min(foot + 2, frame.shape[0] - 40))
        self._top = max(0, foot - 100)
        self._bottom = min(floor + 72, frame.shape[0])
        self._floor_start = (max(0, floor - 32) - self._top) // 2
        self._floor_row = (floor - self._top) // 2 - self._floor_start
        edges = self._edges(frame)
        center = int(x) // 2
        self._shore = []
        self._floor = []

        # Prefer the near bank. A second band 32 px higher can still see landmarks
        # on an incline. Keep votes separate because distant objects move less.
        for baseline in (foot, foot - 32):
            if baseline < 68 or baseline + 20 > frame.shape[0]:
                continue
            start = (baseline - 68 - self._top) // 2
            patches = []
            for side in (-1, 1):
                for offset in range(56, 225, 28):
                    left = center + side * offset - 13
                    if 0 <= left <= edges.shape[1] - 26:
                        patch = edges[start+10:start+34, left:left+26]
                        if patch.std() >= 16 and np.abs(patch).mean() >= 10:
                            patches.append((left, patch.copy()))
            self._shore.append((start, patches))

        # Piers can have a blank background but distinctive planks underfoot.
        row = self._floor_start + self._floor_row
        for offset in range(-96, 97, 32):
            left = center - 15 + offset
            if 0 <= left <= edges.shape[1] - 30:
                patch = edges[row:row+20, left:left+30]
                if patch.std() >= 10:
                    self._floor.append((left, patch.copy()))

    def _edges(self, frame: np.ndarray) -> np.ndarray:
        strip = frame[self._top:self._bottom]
        gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (gray.shape[1] // 2, gray.shape[0] // 2),
                           interpolation=cv2.INTER_AREA)
        # Ignore horizontal water lines and smooth lighting changes.
        return cv2.Sobel(small, cv2.CV_32F, 1, 0)

    def shift(self, frame: np.ndarray) -> float | None:
        """Return landmark displacement in pixels, positive right, or None if ambiguous."""
        edges = self._edges(frame)
        for start, patches in self._shore:
            shore = self._estimate(edges[start:start+44], patches, 10, minimum=3,
                                   threshold=.56, margin=.12, tolerance=4)
            if shore is not None:
                return shore
        return self._estimate(edges[self._floor_start:], self._floor, self._floor_row,
                              minimum=2, threshold=.57, margin=.10, tolerance=3)

    @staticmethod
    def _estimate(edges, patches, origin, *, minimum, threshold, margin, tolerance):
        if len(patches) < minimum:
            return None
        votes = []
        for left, patch in patches:
            start = max(0, left - 152)
            region = edges[:, start:left + patch.shape[1] + 152]
            scores = cv2.matchTemplate(region, patch, cv2.TM_CCORR_NORMED)
            _, score, _, (col, row) = cv2.minMaxLoc(scores)
            if score < threshold or not 0 < col < scores.shape[1] - 1:
                continue
            a, b, c = map(float, scores[row, col - 1:col + 2])
            scores[:, max(0, col - 2):col + 3] = -1
            if score - scores.max() < margin:
                continue
            # Interpolate the local correlation peak before restoring full pixels.
            subpixel = (c - a) / (2 * (2 * b - a - c) + 1e-6)
            votes.append((2 * (start + col - left + subpixel), 2 * (row - origin)))

        # Reject isolated matches from drifting foreground objects or parallax.
        if len(votes) < minimum:
            return None
        dx, dy = map(median, zip(*votes))
        aligned = [u for u, v in votes if abs(u - dx) <= tolerance and abs(v - dy) <= 3]
        if len(aligned) < minimum or len(aligned) * 2 <= len(votes):
            return None
        return float(median(aligned))

"""Grouping buildings into findings (design §4.4).

1. Density clustering (DBSCAN) on centroids with a grid index.
2. Buildings that join no cluster are grouped by 16-point sector and distance band.
3. Clusters wider than max_arc_deg (seen from the pin) split along sector lines;
   clusters deeper than max_depth_m split at the distance bands. Small pieces rejoin
   the largest neighbouring piece of the same cluster.

Every function works on index lists into the caller's points array, so it is pure and
easy to test with synthetic coordinates.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Sequence

import numpy as np

from .geo import bearings_deg, compass16_index, covering_arc
from .params import SiteCheckParams


def dbscan(points: np.ndarray, eps: float, min_samples: int) -> np.ndarray:
    """Labels per point (0..k-1), or -1 for noise. Euclidean, with a grid of eps-sized cells."""
    n = len(points)
    labels = np.full(n, -1, dtype=int)
    if n == 0:
        return labels
    cells: dict[tuple[int, int], list[int]] = defaultdict(list)
    keys = np.floor(points / eps).astype(int)
    for i, (cx, cy) in enumerate(keys):
        cells[(int(cx), int(cy))].append(i)

    eps2 = eps * eps
    neighbours: list[np.ndarray] = []
    for i, (cx, cy) in enumerate(keys):
        cand = [j for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in cells.get((int(cx) + dx, int(cy) + dy), ())]
        cand_arr = np.asarray(cand, dtype=int)
        d2 = np.sum((points[cand_arr] - points[i]) ** 2, axis=1)
        neighbours.append(cand_arr[d2 <= eps2])
    core = np.array([len(nb) >= min_samples for nb in neighbours])

    cluster = 0
    for i in range(n):
        if labels[i] != -1 or not core[i]:
            continue
        labels[i] = cluster
        queue = deque([i])
        while queue:
            p = queue.popleft()
            if not core[p]:
                continue
            for q in neighbours[p]:
                if labels[q] == -1:
                    labels[q] = cluster
                    if core[q]:
                        queue.append(int(q))
        cluster += 1
    return labels


def band_index(distance_m: float, bands: Sequence[float]) -> int:
    for i, edge in enumerate(bands):
        if distance_m < edge:
            return i
    return len(bands)


def _merge_small(pieces: dict[int, list[int]], min_size: int, circular: int | None) -> list[list[int]]:
    """Fold pieces smaller than min_size into the largest adjacent piece (keys are ordered bins)."""
    if len(pieces) <= 1:
        return [v for v in pieces.values() if v]

    def adjacent(a: int, b: int) -> bool:
        d = abs(a - b)
        return d == 1 or (circular is not None and d == circular - 1)

    changed = True
    while changed and len(pieces) > 1:
        changed = False
        for key in sorted(pieces, key=lambda k: len(pieces[k])):
            if len(pieces[key]) >= min_size:
                continue
            others = [k for k in pieces if k != key]
            near = [k for k in others if adjacent(k, key)] or others
            target = max(near, key=lambda k: len(pieces[k]))
            pieces[target].extend(pieces.pop(key))
            changed = True
            break
    return list(pieces.values())


def split_wide(members: list[int], points: np.ndarray, params: SiteCheckParams) -> list[list[int]]:
    """Split a group that is too wide (by sector) or too deep (by band), seen from the pin."""
    xy = points[members]
    bearings = bearings_deg(xy)
    groups: list[list[int]] = [members]
    if len(members) > 1 and covering_arc(bearings).width_deg > params.max_arc_deg:
        by_sector: dict[int, list[int]] = defaultdict(list)
        for m, b in zip(members, bearings, strict=True):
            by_sector[compass16_index(float(b))].append(m)
        groups = _merge_small(by_sector, params.cluster_min_buildings, circular=16)

    out: list[list[int]] = []
    for g in groups:
        dist = np.hypot(points[g, 0], points[g, 1])
        if len(g) > 1 and float(dist.max() - dist.min()) > params.max_depth_m:
            by_band: dict[int, list[int]] = defaultdict(list)
            for m, d in zip(g, dist, strict=True):
                by_band[band_index(float(d), params.distance_bands_m)].append(m)
            out.extend(_merge_small(by_band, params.cluster_min_buildings, circular=None))
        else:
            out.append(g)
    return out


def group_buildings(points: np.ndarray, params: SiteCheckParams) -> list[list[int]]:
    """Indices of buildings for each finding, largest first."""
    labels = dbscan(points, params.cluster_eps_m, params.cluster_min_buildings)
    clusters: dict[int, list[int]] = defaultdict(list)
    scattered: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, lab in enumerate(labels):
        if lab >= 0:
            clusters[int(lab)].append(i)
        else:
            x, y = points[i]
            sector = compass16_index(float(np.degrees(np.arctan2(x, y)) % 360.0))
            band = band_index(float(np.hypot(x, y)), params.distance_bands_m)
            scattered[(sector, band)].append(i)

    groups: list[list[int]] = []
    for members in clusters.values():
        groups.extend(split_wide(members, points, params))
    groups.extend(scattered.values())
    groups.sort(key=lambda g: (-len(g), min(g)))
    return groups

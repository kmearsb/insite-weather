"""Names for findings (design §4.9).

1. A neighborhood/microhood/macrohood that holds most of the cluster's buildings.
2. The road nearest to the most of its buildings (within name_road_search_m).
3. A fallback from distance and direction: "Homes 0.6 mi NE".
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

from shapely import STRtree
from shapely.geometry import Point

from .geo import COMPASS_WORDS, miles_label
from .model import FindingKind

NAMING_DIVISIONS = ("microhood", "neighborhood", "macrohood")  # most specific first
NAMING_ROAD_CLASSES = frozenset(
    {
        "residential",
        "living_street",
        "unclassified",
        "tertiary",
        "secondary",
        "primary",
        "trunk",
    }
)
SUFFIXES = {
    "street": "St",
    "road": "Rd",
    "avenue": "Ave",
    "drive": "Dr",
    "lane": "Ln",
    "court": "Ct",
    "boulevard": "Blvd",
    "place": "Pl",
    "circle": "Cir",
    "highway": "Hwy",
    "parkway": "Pkwy",
    "terrace": "Ter",
    "trail": "Trl",
    "way": "Way",
}
KIND_LABEL: dict[str, str] = {
    "homes": "Homes",
    "workplaces": "Businesses",
    "school": "School",
    "child_care": "Child care",
    "hospital": "Hospital",
    "care_home": "Care home",
    "park": "Park",
    "possibly_on_site": "Building near the pin",
}


def short_road(name: str) -> str:
    """'Elm Street' → 'Elm St'; leaves names without a known suffix alone."""
    words = name.strip().split()
    if len(words) >= 2:
        key = re.sub(r"[^a-z]", "", words[-1].lower())
        if key in SUFFIXES:
            words[-1] = SUFFIXES[key]
    return " ".join(words)


def division_name(centroids: Sequence[Point], divisions: Sequence[tuple[str, str, object]], share: float) -> str | None:
    """Name of the most specific division holding ≥ share of the points. divisions: (name, subtype, geom)."""
    if not centroids:
        return None
    best: tuple[int, float, str] | None = None
    for name, subtype, geom in divisions:
        if subtype not in NAMING_DIVISIONS:
            continue
        covers = geom.covers  # type: ignore[attr-defined]
        inside = sum(1 for c in centroids if covers(c))
        frac = inside / len(centroids)
        if frac >= share:
            rank = NAMING_DIVISIONS.index(subtype)
            cand = (rank, -frac, name)
            if best is None or cand < best:
                best = cand
    return best[2] if best else None


class RoadNamer:
    """Nearest named road to each point, among roads people live on."""

    def __init__(self, roads: Sequence[tuple[str, str | None, object]], search_m: float):
        named = [(n, g) for n, cls, g in roads if n and (cls or "") in NAMING_ROAD_CLASSES]
        self._names = [short_road(n) for n, _ in named]
        self._tree = STRtree([g for _, g in named]) if named else None
        self._search = search_m

    def name_for(self, points: Sequence[Point]) -> str | None:
        if self._tree is None or not points:
            return None
        votes: Counter[str] = Counter()
        for p in points:
            idx = self._tree.query_nearest(p, max_distance=self._search)
            if len(idx):
                votes[self._names[int(idx[0])]] += 1
        if not votes:
            return None
        return votes.most_common(1)[0][0]


def fallback_name(kind: FindingKind, distance_m: float, compass: str) -> str:
    return f"{KIND_LABEL[kind]} {miles_label(distance_m)} {compass}"


def cluster_name(base: str | None, kind: FindingKind, count: int, distance_m: float, compass: str) -> str:
    if base is None:
        return fallback_name(kind, distance_m, compass)
    if kind == "homes":
        return f"{base} {'home' if count == 1 else 'homes'}"
    return f"{base} businesses"


def make_unique(names: list[str], compasses: list[str], distances: list[float]) -> list[str]:
    """Add the compass word, then the distance, to names that repeat."""
    out = list(names)
    for _ in range(2):
        counts = Counter(out)
        for i, n in enumerate(out):
            if counts[n] > 1:
                if "," not in n:
                    out[i] = f"{n}, {COMPASS_WORDS.get(compasses[i], compasses[i])}"
                else:
                    out[i] = f"{n}, {miles_label(distances[i])}"
    return out

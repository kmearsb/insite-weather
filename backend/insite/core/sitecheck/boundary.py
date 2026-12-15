"""The site boundary, suggested from tax parcels and confirmed by the user (design §4.0).

Nothing is mapped until the boundary is confirmed. The suggestion is deliberately small:
only the parcel under the pin. Other parcels with the same owner are offered as candidates
the user may add, because owners often hold vacant or unrelated land nearby.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from shapely import Geometry, union_all
from shapely.geometry import Point

from .geo import SiteFrame, bearing_deg, compass8
from .model import RawParcel

OWNER_SUFFIXES = frozenset(
    {"INC", "LLC", "LLP", "LP", "LTD", "CO", "CORP", "CORPORATION", "COMPANY", "TRUST", "TR", "TRS", "THE", "ET", "AL"}
)


def owner_key(owner: str | None) -> tuple[str, ...]:
    """'T.L. Edwards, Inc.' → ('TL', 'EDWARDS'): upper case, no punctuation or company suffixes."""
    if not owner:
        return ()
    words = re.sub(r"[^A-Z0-9 ]", "", owner.upper().replace(".", "")).split()
    return tuple(w for w in words if w not in OWNER_SUFFIXES)


def same_owner(a: str | None, b: str | None) -> bool:
    """Equal names, or one name extends the other ('TL Edwards Inc' and 'TL Edwards Family LLC')."""
    ka, kb = owner_key(a), owner_key(b)
    if not ka or not kb:
        return False
    short, long_ = sorted((ka, kb), key=len)
    return long_[: len(short)] == short


@dataclass(frozen=True)
class Candidate:
    parcel: RawParcel
    touches: bool  # shares an edge or corner with the suggested boundary
    distance_m: float
    compass: str


@dataclass
class BoundarySuggestion:
    parcels: list[RawParcel] = field(default_factory=list)  # included: the parcel under the pin
    candidates: list[Candidate] = field(default_factory=list)  # same owner, offered, not included
    note: str = ""

    @property
    def geometry(self) -> Geometry | None:
        return union_all([p.geometry for p in self.parcels]) if self.parcels else None


def suggest_boundary(
    parcels: Sequence[RawParcel], lat: float, lon: float, search_m: float = 2000.0
) -> BoundarySuggestion:
    pin = Point(lon, lat)
    under = [p for p in parcels if p.geometry.covers(pin)]
    if not under:
        return BoundarySuggestion(note="The pin is not inside any parcel. Draw the boundary, or move the pin.")
    # Stacked parcels (condominiums) can repeat a footprint: take the largest.
    main = max(under, key=lambda p: p.geometry.area)
    frame = SiteFrame(lat, lon)
    main_local = frame.to_local(main.geometry)
    candidates: list[Candidate] = []
    if main.owner:
        for p in parcels:
            if p.id == main.id or not same_owner(main.owner, p.owner):
                continue
            g = frame.to_local(p.geometry)
            d = float(g.distance(main_local))
            if d > search_m:
                continue
            c = g.centroid
            candidates.append(Candidate(p, d < 1.0, d, compass8(bearing_deg(c.x, c.y))))
    candidates.sort(key=lambda c: c.distance_m)
    note = f"Suggested: the parcel under the pin ({main.address or main.id})."
    if candidates:
        note += f" The same owner has {len(candidates)} other parcel(s) nearby; add any that are part of the site."
    return BoundarySuggestion([main], candidates, note)


def boundary_from_parcels(parcels: Sequence[RawParcel], ids: Sequence[str]) -> Geometry:
    by_id = {p.id: p for p in parcels}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise KeyError(f"Unknown parcel id(s): {', '.join(missing)}")
    return union_all([by_id[i].geometry for i in ids])

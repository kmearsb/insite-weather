"""Sensitive receptors: schools, child care, hospitals, care homes, parks (design §4.6).

Overture place categories are matched by keyword rules over the place's most specific
labels (taxonomy primary and alternates, and basic_category), so small taxonomy renames
don't break matching. Parent labels in the hierarchy are ignored: they are too general
("education" would match a driving school).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import numpy as np
from shapely import Geometry, STRtree, union_all
from shapely.geometry import Point

from .cluster import dbscan
from .geo import SiteFrame
from .model import Building, RawPlace, Receptor, ReceptorKind
from .params import SiteCheckParams

NOT_SCHOOL = frozenset(
    {
        "driving_school",
        "music_school",
        "dance_school",
        "language_school",
        "cooking_school",
        "art_school",
        "flight_school",
        "traffic_school",
        "beauty_school",
        "massage_school",
        "ski_school",
        "surf_school",
        "swimming_school",
        "acting_school",
        "specialty_school",
        "vocational_school",
        "vocational_and_technical_school",
        "first_aid_class",
        "trade_school",
        "cosmetology_school",
        "nursing_school",
        "bartending_school",
        "real_estate_school",
        "dog_training_school",
    }
)
NOT_PARK = frozenset(
    {
        "amusement_park",
        "theme_park",
        "water_park",
        "trailer_park",
        "rv_park",
        "business_park",
        "industrial_park",
        "office_park",
        "car_park",
        "parking",
        "skate_park",
        "trampoline_park",
        "mobile_home_park",
        "technology_park",
        "science_park",
    }
)
NOT_HOSPITAL = frozenset({"animal_hospital", "veterinary_hospital", "pet_hospital", "doll_hospital"})
CARE_HOME_WORDS = (
    "nursing_home",
    "assisted_living",
    "retirement_home",
    "retirement_community",
    "senior_living",
    "memory_care",
    "skilled_nursing",
    "adult_day_care",
    "elder_care",
    "hospice",
)
CHILD_CARE_WORDS = ("child_care", "childcare", "day_care", "daycare")
# Places where children gather outside school hours (Boys & Girls Clubs, YMCAs' youth programs).
CHILD_CARE_LABELS = frozenset({"youth_organization", "youth_center", "after_school_program", "summer_camp"})
# Outdoor sports fields are used like parks, mostly by children.
PARK_LABELS = frozenset(
    {
        "park",
        "playground",
        "sport_field",
        "soccer_field",
        "baseball_field",
        "softball_field",
        "football_field",
        "athletic_field",
    }
)
# Overture files trade, beauty, language and similar schools under specialty_school; none is a
# school in the sensitive-receptor sense, whatever its own label ends in.
SPECIALTY_SCHOOL = "specialty_school"
# Vets, pet hospitals and doggy day care are not receptors, whatever their labels end in.
# Matched as whole words, so a dog park is still a park.
ANIMAL_WORDS = frozenset({"pet", "pets", "animal", "veterinary", "veterinarian", "vet"})
ANIMAL_PARENT = "animal_or_pet_service"
CAMPUS_USE: dict[str, str] = {"school": "school", "hospital": "medical"}


def _kind_of_label(label: str) -> ReceptorKind | bool | None:
    """A kind, False if the label rules a place out, or None if it says nothing."""
    s = label.strip().lower()
    if not s:
        return None
    if ANIMAL_WORDS & set(s.split("_")):
        return False
    if any(w in s for w in CARE_HOME_WORDS):
        return "care_home"
    if any(w in s for w in CHILD_CARE_WORDS) or s in CHILD_CARE_LABELS:
        return "child_care"
    if s in NOT_HOSPITAL:
        return False
    if s == "hospital" or s.endswith("_hospital"):
        return "hospital"
    if s in NOT_SCHOOL:
        return False
    if s in ("school", "preschool", "kindergarten") or s.endswith("_school"):
        return "school"
    if s in NOT_PARK or "parking" in s:
        return False
    if s in PARK_LABELS or s.endswith("_park"):
        return "park"
    return None


def receptor_kind(place: RawPlace) -> ReceptorKind | None:
    """The receptor kind of a place, deciding on its most specific label first."""
    if ANIMAL_PARENT in (*place.taxonomy_hierarchy, place.basic_category):
        return None
    labels = [place.taxonomy_primary or "", place.basic_category or "", *place.taxonomy_alternates]
    for label in labels:
        k = _kind_of_label(label)
        if k is False:
            return None
        if k == "school" and SPECIALTY_SCHOOL in (*place.taxonomy_hierarchy, place.basic_category):
            return None
        if isinstance(k, str):
            return k
    return None


def find_receptors(
    places: Iterable[RawPlace],
    buildings: Sequence[Building],
    frame: SiteFrame,
    params: SiteCheckParams,
    site: Geometry | None = None,
    search_area: Geometry | None = None,
) -> list[Receptor]:
    """Receptors from places, plus unnamed schools from large education buildings.

    With a confirmed boundary, places inside it are the site itself and are skipped.
    """
    origin = Point(0.0, 0.0)
    candidates: list[tuple[ReceptorKind, RawPlace, Point]] = []
    for p in places:
        if (p.operating_status or "").lower() == "permanently_closed":
            continue
        if p.confidence is not None and p.confidence < params.place_min_confidence:
            continue
        kind = receptor_kind(p)
        if kind is None:
            continue
        pt = frame.to_local(p.geometry)
        if search_area is not None:
            if not search_area.covers(pt) or (site is not None and site.covers(pt)):
                continue
        elif pt.distance(origin) > params.radius_m:
            continue
        candidates.append((kind, p, pt))

    # Same kind within place_dedupe_m → one receptor; the most confident name wins.
    candidates.sort(key=lambda c: -(c[1].confidence if c[1].confidence is not None else 0.0))
    kept: list[tuple[ReceptorKind, list[RawPlace], Point]] = []
    for kind, p, pt in candidates:
        for k2, group, pt2 in kept:
            if k2 == kind and pt.distance(pt2) <= params.place_dedupe_m:
                group.append(p)
                break
        else:
            kept.append((kind, [p], pt))

    tree = STRtree([b.footprint for b in buildings]) if buildings else None
    receptors: list[Receptor] = []
    for kind, group, pt in kept:
        outline = None
        building_ids: tuple[str, ...] = ()
        if tree is not None and kind != "park":
            hits = tree.query(pt, predicate="intersects")
            if len(hits) == 0:
                idx = tree.query_nearest(pt, max_distance=params.place_footprint_search_m)
                hits = idx[:1] if len(idx) else hits
            if len(hits):
                b = buildings[int(hits[0])]
                outline, building_ids = b.footprint, (b.id,)
        if outline is None:
            r = params.park_buffer_m if kind == "park" else params.receptor_buffer_m
            outline = pt.buffer(r, quad_segs=8)
        campus_use = CAMPUS_USE.get(kind)
        if campus_use is not None:
            # Other school (or medical) buildings nearby belong to the same campus.
            extra = [
                b
                for b in buildings
                if b.use == campus_use
                and b.id not in building_ids
                and b.footprint.distance(outline) <= params.unnamed_school_match_m
            ]
            if extra:
                outline = union_all([outline, *(b.footprint for b in extra)])
                building_ids = (*building_ids, *(b.id for b in extra))
        best = group[0]
        receptors.append(
            Receptor(kind, best.name, outline, "places", tuple(p.id for p in group), building_ids, best.confidence)
        )

    receptors.extend(_unnamed_schools(buildings, receptors, params))
    return receptors


def _unnamed_schools(
    buildings: Sequence[Building], named: Sequence[Receptor], params: SiteCheckParams
) -> list[Receptor]:
    schools = [b for b in buildings if b.use == "school"]
    if not schools:
        return []
    pts = np.array([[b.centroid.x, b.centroid.y] for b in schools])
    labels = dbscan(pts, eps=50.0, min_samples=1)
    named_schools = [r.outline for r in named if r.kind == "school"]
    out: list[Receptor] = []
    for lab in sorted(set(labels.tolist())):
        members = [schools[i] for i in np.flatnonzero(labels == lab)]
        if sum(b.area for b in members) < params.unnamed_school_min_area_m2:
            continue
        outline = union_all([b.footprint for b in members])
        if any(outline.distance(o) <= params.unnamed_school_match_m for o in named_schools):
            continue
        out.append(Receptor("school", None, outline, "fema", (), tuple(b.id for b in members)))
    return out

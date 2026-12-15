"""User corrections and how they carry across re-runs (design §5).

Corrections are append-only. Each keeps a snapshot of its target's outline, so a later
run can find the same finding again even though finding ids change between runs.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Literal

from shapely import Geometry

from .facts import display_outline, outline_facts
from .model import Finding, FindingKind
from .params import SiteCheckParams

Action = Literal["confirm", "rename", "remove", "add", "on_site"]
POINT_MATCH_M = 50.0
OVERLAP_SHARE = 0.5


@dataclass(frozen=True)
class Correction:
    action: Action
    created_at: datetime
    target_id: str | None = None
    target_outline: Geometry | None = None  # local metres, snapshot at creation
    value: dict[str, Any] = field(default_factory=dict)


def same_place(a: Geometry, b: Geometry) -> bool:
    """Overlap ≥ 50% of the smaller outline, or centroids within 50 m."""
    if a.centroid.distance(b.centroid) <= POINT_MATCH_M:
        return True
    smaller = min(a.area, b.area)
    return bool(smaller > 0 and a.intersection(b).area >= OVERLAP_SHARE * smaller)


def carry_over(corrections: Sequence[Correction], findings: Sequence[Finding]) -> list[Correction]:
    """Point each correction at the matching finding of a new run; drop ones with no match."""
    out: list[Correction] = []
    for c in corrections:
        if c.action == "add":
            out.append(c)
            continue
        if c.target_outline is None:
            if any(f.id == c.target_id for f in findings):
                out.append(c)
            continue
        match = next((f for f in findings if same_place(f.outline, c.target_outline)), None)
        if match is not None:
            out.append(replace(c, target_id=match.id))
    return out


def _added_finding(c: Correction, params: SiteCheckParams) -> Finding:
    outline = display_outline(c.value["outline"])
    kind: FindingKind = c.value.get("kind", "homes")
    facts = outline_facts(outline, params)
    digest = hashlib.sha1(f"{c.created_at.isoformat()}{outline.wkt}".encode()).hexdigest()[:12]
    return Finding(
        id=f"user-{digest}",
        kind=kind,
        name=c.value.get("name") or "Added by you",
        outline=outline,
        distance_m=facts.distance_m,
        bearing_deg=facts.bearing_deg,
        compass=facts.compass,
        sector=facts.sector,
        building_count=int(c.value.get("building_count", 0)),
        home_count=int(c.value.get("home_count", 0)),
        source="user",
        status="confirmed",
        user_added=True,
    )


def apply_corrections(
    findings: Sequence[Finding], corrections: Sequence[Correction], params: SiteCheckParams
) -> list[Finding]:
    """The current view: findings with corrections applied in order. Returns new objects."""
    out = [replace(f) for f in findings]
    by_id = {f.id: f for f in out}
    for c in sorted(corrections, key=lambda c: c.created_at):
        if c.action == "add":
            f = _added_finding(c, params)
            out.append(f)
            by_id[f.id] = f
            continue
        target = by_id.get(c.target_id or "")
        if target is None:
            continue
        if c.action == "confirm":
            target.status = "confirmed"
        elif c.action == "rename":
            target.name = str(c.value.get("name") or target.name)
            target.status = "confirmed"
        elif c.action in ("remove", "on_site"):
            target.status = "removed"
    return out


def excluded_areas(corrections: Sequence[Correction]) -> list[Geometry]:
    """Outlines the user marked as part of the site; later runs leave their buildings out."""
    return [c.target_outline for c in corrections if c.action == "on_site" and c.target_outline is not None]

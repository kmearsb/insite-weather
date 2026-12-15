"""The summary sentence (design §4.11). Every number comes from code."""

from __future__ import annotations

from collections.abc import Sequence

from .geo import miles_label
from .model import RECEPTOR_KINDS, Finding


def _join(items: Sequence[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + ", and " + items[-1]


def summarize(findings: Sequence[Finding], radius_m: float) -> str:
    live = [f for f in findings if f.status != "removed"]
    homes = [f for f in live if f.kind == "homes"]
    receptors = sorted((f for f in live if f.kind in RECEPTOR_KINDS), key=lambda f: f.distance_m)
    n_homes = sum(f.home_count for f in homes)
    parts: list[str] = []
    if homes:
        groups = "group" if len(homes) == 1 else "groups"
        parts.append(f"We found {n_homes} homes in {len(homes)} {groups} within {miles_label(radius_m)}.")
        closest = min(homes, key=lambda f: f.distance_m)
        where = f"{miles_label(closest.distance_m)} {closest.compass}"
        parts.append(f"The closest are the {closest.name}, {where}.")
    else:
        parts.append(f"We found no homes within {miles_label(radius_m)}.")
    if receptors:
        named = [f"{r.name}, {miles_label(r.distance_m)} {r.compass}" for r in receptors[:3]]
        more = f" and {len(receptors) - 3} more" if len(receptors) > 3 else ""
        parts.append(f"Sensitive places nearby: {_join(named)}{more}.")
    return " ".join(parts)

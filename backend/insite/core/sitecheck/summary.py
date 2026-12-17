"""The summary sentence (design §4.11). Every number comes from code."""

from __future__ import annotations

from collections.abc import Sequence

from .geo import miles_label
from .model import RECEPTOR_KINDS, Finding


def _join(items: Sequence[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + ", and " + items[-1]


def _where(f: Finding, article: bool = True) -> str:
    """'the Elm St homes, 0.3 mi W'; a name that already says where ('Homes 0.1 mi SE') stands alone."""
    if miles_label(f.distance_m) in f.name:
        return f.name[0].lower() + f.name[1:] if f.kind == "homes" and f.name.startswith("Homes ") else f.name
    return f"{'the ' if article else ''}{f.name}, {miles_label(f.distance_m)} {f.compass}"


def summarize(findings: Sequence[Finding], radius_m: float, from_boundary: bool = False) -> str:
    """Distances are from the site boundary when there is one, otherwise from the pin."""
    within = f"{miles_label(radius_m)} of the site" if from_boundary else miles_label(radius_m)
    live = [f for f in findings if f.status != "removed"]
    homes = [f for f in live if f.kind == "homes"]
    receptors = sorted((f for f in live if f.kind in RECEPTOR_KINDS), key=lambda f: f.distance_m)
    n_homes = sum(f.home_count for f in homes)
    parts: list[str] = []
    if homes:
        groups = "group" if len(homes) == 1 else "groups"
        parts.append(f"We found {n_homes} homes in {len(homes)} {groups} within {within}.")
        closest = min(homes, key=lambda f: f.distance_m)
        verb = "is" if closest.home_count == 1 else "are"
        parts.append(f"The closest {verb} {_where(closest)}.")
    else:
        parts.append(f"We found no homes within {within}.")
    if receptors:
        named = [_where(r, article=False) for r in receptors[:3]]
        more = f" and {len(receptors) - 3} more" if len(receptors) > 3 else ""
        parts.append(f"Sensitive places nearby: {_join(named)}{more}.")
    return " ".join(parts)

"""The receptor boost the dust rule uses (design §6).

A moderate dust hour becomes high when the wind is at least 8 mph and comes from inside
any exposure sector (a neighbor cluster, a sensitive receptor, or a community-report
override). It never lowers a tier and never applies to stormwater.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from .model import ExposureSector
from .params import DEFAULT_PARAMS

Tier = Literal["none", "moderate", "high", "severe"]


@dataclass(frozen=True)
class BoostResult:
    tier: Tier
    boosted: bool
    sector: ExposureSector | None = None  # the closest finding the wind blows toward

    @property
    def reason(self) -> str | None:
        if not self.boosted or self.sector is None:
            return None
        s = self.sector
        status = "" if s.status == "confirmed" else " (unconfirmed)"
        return f"wind toward {s.name}{status}"


def receptor_boost(
    tier: Tier,
    wind_speed_ms: float,
    wind_from_deg: float,
    sectors: Sequence[ExposureSector],
    min_speed_ms: float = DEFAULT_PARAMS.boost_min_speed_ms,
) -> BoostResult:
    if tier != "moderate" or wind_speed_ms < min_speed_ms:
        return BoostResult(tier, False)
    hits = [s for s in sectors if s.status != "removed" and s.arc.contains(wind_from_deg)]
    if not hits:
        return BoostResult(tier, False)
    closest = min(hits, key=lambda s: s.distance_m)
    return BoostResult("high", True, closest)

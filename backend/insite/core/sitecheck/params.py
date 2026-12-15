"""The versioned parameter set for the site check (design §4).

Every run records the version and the full set, so a finding can be reproduced.
Change a value → bump VERSION.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

MPH = 0.44704  # metres per second in one mile per hour


@dataclass(frozen=True)
class SiteCheckParams:
    version: int = 2
    radius_m: float = 2000.0
    on_site_radius_m: float = 150.0
    on_site_min_area_m2: float = 50.0
    cluster_eps_m: float = 75.0
    cluster_min_buildings: int = 3
    max_arc_deg: float = 45.0
    max_depth_m: float = 1000.0
    distance_bands_m: tuple[float, ...] = (500.0, 1000.0)
    home_share: float = 0.6
    unknown_home_min_area_m2: float = 50.0
    unknown_home_max_area_m2: float = 500.0
    unknown_home_context_m: float = 100.0
    accessory_gap_m: float = 15.0
    place_min_confidence: float = 0.5
    place_dedupe_m: float = 100.0
    place_footprint_search_m: float = 50.0
    receptor_buffer_m: float = 50.0
    park_buffer_m: float = 100.0
    unnamed_school_min_area_m2: float = 500.0
    unnamed_school_match_m: float = 150.0
    division_share: float = 0.6
    sector_widen_deg: float = 15.0
    name_road_search_m: float = 100.0
    exit_road_m: float = 300.0
    boost_min_speed_ms: float = round(8 * MPH, 2)  # 3.58
    dust_speed_ms: float = round(15 * MPH, 2)  # 6.71
    wind_years: int = 3

    def as_dict(self) -> dict[str, object]:
        d = asdict(self)
        d["distance_bands_m"] = list(self.distance_bands_m)
        return d


DEFAULT_PARAMS = SiteCheckParams()

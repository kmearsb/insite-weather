import pytest
from shapely.geometry import Point, box

from insite.core.sitecheck.buildings import prepare_buildings, split_on_site, use_of
from insite.core.sitecheck.geo import SiteFrame
from insite.core.sitecheck.model import Building, RawBuilding, RawPlace
from insite.core.sitecheck.params import DEFAULT_PARAMS
from insite.core.sitecheck.receptors import find_receptors, receptor_kind

FRAME = SiteFrame(34.95, -120.44)


def raw(bid: str, source: str, geom, **kw) -> RawBuilding:  # type: ignore[no-untyped-def]
    return RawBuilding(bid, source, FRAME.to_wgs84(geom), **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("b", "use"),
    [
        (RawBuilding("a", "fema", box(0, 0, 1, 1), occupancy="Residential"), "home"),
        (RawBuilding("a", "fema", box(0, 0, 1, 1), occupancy="Religion"), "workplace"),
        (RawBuilding("a", "fema", box(0, 0, 1, 1), occupancy="Industrial"), "ignore"),
        (RawBuilding("a", "fema", box(0, 0, 1, 1), occupancy=None), "unknown"),
        (RawBuilding("a", "overture", box(0, 0, 1, 1), subtype="medical"), "medical"),
        (RawBuilding("a", "overture", box(0, 0, 1, 1), subtype=None, cls="house"), "home"),
        (RawBuilding("a", "overture", box(0, 0, 1, 1)), "unknown"),
    ],
)
def test_use_of(b: RawBuilding, use: str) -> None:
    assert use_of(b) == use


def test_fema_wins_and_untyped_houses_count() -> None:
    house = box(500, 500, 514, 512)
    out = prepare_buildings(
        [
            raw("f1", "fema", house, occupancy="Residential"),
            raw("o1", "overture", box(501, 501, 515, 513), subtype="residential"),  # duplicate of f1
            raw("o2", "overture", box(700, 700, 714, 712)),  # untyped, 168 m² → home
            raw("o3", "overture", box(900, 900, 960, 940)),  # untyped, 2400 m² → dropped
            raw("f2", "fema", box(300, -300, 360, -260), occupancy="Industrial"),
            raw("far", "fema", box(5000, 5000, 5014, 5012), occupancy="Residential"),
        ],
        FRAME,
        DEFAULT_PARAMS,
    )
    ids = {b.id: b for b in out}
    assert set(ids) == {"f1", "o2"}
    assert ids["o2"].use == "home" and ids["o2"].inferred


def test_excluded_area_drops_buildings() -> None:
    out = prepare_buildings(
        [raw("f1", "fema", box(500, 500, 514, 512), occupancy="Residential")],
        FRAME,
        DEFAULT_PARAMS,
        excluded_local=[box(480, 480, 530, 530)],
    )
    assert out == []


def test_split_on_site() -> None:
    near = Building("n", "fema", box(40, -40, 60, -30), "workplace")
    far = Building("f", "fema", box(400, 0, 414, 12), "home")
    a, b = split_on_site([near, far], DEFAULT_PARAMS)
    assert [x.id for x in a] == ["n"] and [x.id for x in b] == ["f"]


def place(primary: str, alternates: tuple[str, ...] = (), basic: str | None = None, **kw) -> RawPlace:  # type: ignore[no-untyped-def]
    return RawPlace(
        "p", "X", Point(0, 0), taxonomy_primary=primary, taxonomy_alternates=alternates, basic_category=basic, **kw
    )


@pytest.mark.parametrize(
    ("primary", "kind"),
    [
        ("elementary_school", "school"),
        ("high_school", "school"),
        ("preschool", "school"),
        ("driving_school", None),
        ("music_school", None),
        ("child_care_and_day_care", "child_care"),
        ("hospital", "hospital"),
        ("childrens_hospital", "hospital"),
        ("animal_hospital", None),
        ("nursing_home", "care_home"),
        ("assisted_living_facility", "care_home"),
        ("park", "park"),
        ("dog_park", "park"),
        ("playground", "park"),
        ("amusement_park", None),
        ("parking", None),
        ("restaurant", None),
    ],
)
def test_receptor_kind(primary: str, kind: str | None) -> None:
    assert receptor_kind(place(primary)) == kind


def test_receptor_kind_specific_label_wins() -> None:
    # A driving school whose alternates mention school must not count.
    assert receptor_kind(place("driving_school", alternates=("school",))) is None
    # A place whose primary says nothing falls through to its alternates.
    assert receptor_kind(place("community_center", alternates=("child_care",))) == "child_care"


def test_find_receptors_filters_dedupes_and_uses_footprint() -> None:
    school_fp = box(1610, -25, 1690, 25)
    buildings = [
        Building("s1", "fema", school_fp, "school"),
        Building("s2", "fema", box(1714, 40, 1726, 50), "school"),  # portable on the same campus
        Building("u1", "fema", box(-1000, 0, -960, 30), "school"),  # another school, no place → unnamed
    ]
    places = [
        RawPlace("a", "Ridgeview Elementary", FRAME.to_wgs84(Point(1650, 5)), "elementary_school", confidence=0.9),
        RawPlace("b", "Ridgeview Elementary School", FRAME.to_wgs84(Point(1630, 30)), "school", confidence=0.6),
        RawPlace(
            "c",
            "Closed",
            FRAME.to_wgs84(Point(0, 500)),
            "child_care",
            confidence=0.9,
            operating_status="permanently_closed",
        ),
        RawPlace("d", "Weak", FRAME.to_wgs84(Point(0, -500)), "park", confidence=0.2),
        RawPlace("e", "Green", FRAME.to_wgs84(Point(300, 300)), "park", confidence=0.8),
    ]
    recs = find_receptors(places, buildings, FRAME, DEFAULT_PARAMS)
    by_kind = {(r.kind, r.name): r for r in recs}
    assert set(by_kind) == {("school", "Ridgeview Elementary"), ("park", "Green"), ("school", None)}
    school = by_kind[("school", "Ridgeview Elementary")]
    assert set(school.place_ids) == {"a", "b"}
    assert set(school.building_ids) == {"s1", "s2"}
    park = by_kind[("park", "Green")]
    assert park.outline.area == pytest.approx(3.14159 * 100**2, rel=0.05)

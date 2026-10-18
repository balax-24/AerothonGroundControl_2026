"""Mission validation, file formats, fence conversion and geometry."""
import pytest

from gcs import geo
from gcs import mission as M

HOME = [12.9716, 77.5946, 0]


def wp(lat, lon, alt=10, cmd=16, **kw):
    return M.MissionItem(command=cmd, lat=lat, lon=lon, alt=alt, **kw)


def good_plan():
    a = geo.offset(HOME[0], HOME[1], 20, 0)
    b = geo.offset(HOME[0], HOME[1], 20, 20)
    return M.Plan(home=HOME, items=[M.MissionItem(command=22, alt=5), wp(*a), wp(*b), M.MissionItem(command=20)])


def test_valid_plan_and_summary():
    r = M.validate_plan(good_plan())
    assert r["ok"], r["errors"]
    assert r["summary"]["items"] == 4 and 55 < r["summary"]["distance_m"] < 70
    assert "TAKEOFF" in r["summary"]["commands"]


@pytest.mark.parametrize("item,needle", [
    (wp(91, 77.5), "invalid latitude"),
    (wp(12.9, 181), "invalid latitude/longitude"),
    (wp(0, 0), "invalid latitude/longitude"),
    (wp(12.9716, 77.5947, cmd=999), "unsupported command"),
    (wp(12.9716, 77.5947, alt=500), "exceeds operator limit"),
    (M.MissionItem(command=177, param1=99), "out of range"),
    (M.MissionItem(command=183, param1=9, param2=5000), "PWM"),
    (wp(12.9716, 77.5947, frame=99), "unsupported frame"),
])
def test_invalid_items_are_rejected(item, needle):
    p = good_plan()
    p.items.insert(2, item)
    r = M.validate_plan(p)
    assert not r["ok"]
    assert any(needle in e for e in r["errors"]), r["errors"]


def test_empty_plan_rejected_and_warnings():
    assert not M.validate_plan(M.Plan())["ok"]
    p = M.Plan(home=HOME, items=[wp(*geo.offset(HOME[0], HOME[1], 10, 0))])
    r = M.validate_plan(p)
    assert r["ok"] and any("TAKEOFF" in w for w in r["warnings"]) and any("RETURN_TO_LAUNCH" in w for w in r["warnings"])


def test_fence_and_red_zone_validation():
    p = good_plan()
    p.fence.inclusion = [list(geo.offset(HOME[0], HOME[1], n, e)) for n, e in [(-50, -50), (-50, 50), (50, 50), (50, -50)]]
    assert M.validate_plan(p)["ok"]
    far = geo.offset(HOME[0], HOME[1], 100, 0)
    p.items.insert(2, wp(*far))
    assert any("outside the geofence" in e for e in M.validate_plan(p)["errors"])
    p = good_plan()
    tgt = p.items[1]
    zone = [list(geo.offset(tgt.lat, tgt.lon, n, e)) for n, e in [(-3, -3), (-3, 3), (3, 3), (3, -3)]]
    p.fence.exclusions = [M.Zone(name="R1", points=zone)]
    r = M.validate_plan(p)
    assert any("inside restricted zone 'R1'" in e for e in r["errors"])


def test_leg_crossing_red_zone_warns():
    p = good_plan()
    a, b = p.items[1], p.items[2]
    mid = ((a.lat + b.lat) / 2, (a.lon + b.lon) / 2)
    p.fence.exclusions = [M.Zone(name="Mid", points=[list(geo.offset(mid[0], mid[1], n, e)) for n, e in [(-2, -2), (-2, 2), (2, 2), (2, -2)]])]
    r = M.validate_plan(p)
    assert r["ok"] and any("crosses restricted zone 'Mid'" in w for w in r["warnings"])


def test_waypoints_file_roundtrip():
    p = good_plan()
    text = M.to_waypoints_text(p)
    assert text.startswith("QGC WPL 110")
    q = M.from_waypoints_text(text, "x")
    assert len(q.items) == len(p.items)
    assert [i.command for i in q.items] == [i.command for i in p.items]
    assert abs(q.items[1].lat - p.items[1].lat) < 1e-7
    with pytest.raises(ValueError):
        M.from_waypoints_text("hello")


def test_json_roundtrip():
    p = good_plan()
    p.fence.exclusions = [M.Zone(name="Z", points=[[1, 1], [1, 2], [2, 2]])]
    q = M.plan_from_json(M.plan_to_json(p))
    assert q == p


def test_fence_wire_roundtrip():
    f = M.Fence(inclusion=[[12.97, 77.59], [12.97, 77.60], [12.98, 77.60]],
                exclusions=[M.Zone(points=[[12.975, 77.595], [12.975, 77.596], [12.976, 77.596], [12.976, 77.595]])],
                circle=M.Circle(lat=12.97, lon=77.59, radius=150), return_point=[12.971, 77.591])
    wire = M.fence_to_wire(f)
    assert sum(1 for w in wire if w["command"] == M.FENCE_POLYGON_INCLUSION) == 3
    g = M.wire_to_fence(wire)
    assert g.inclusion == f.inclusion and g.exclusions[0].points == f.exclusions[0].points
    assert g.circle.radius == 150 and g.return_point == f.return_point


def test_mission_wire_has_home_at_seq0():
    wire = M.plan_to_mission_wire(good_plan())
    assert wire[0]["x"] == int(round(HOME[0] * 1e7)) and len(wire) == 5
    home, items = M.mission_wire_to_items(wire)
    assert home[0] == pytest.approx(HOME[0]) and len(items) == 4


def test_parse_coordinates_decimal_and_dms():
    pts = M.parse_coordinates_text("# fence\n12.9716, 77.5946\n12.9720 77.5950\n12°58'17.8\"N 77°35'40.6\"E\n")
    assert len(pts) == 3 and pts[2][0] == pytest.approx(12.971611, abs=1e-5) and pts[2][1] == pytest.approx(77.594611, abs=1e-5)
    with pytest.raises(ValueError):
        M.parse_coordinates_text("95, 10")


def test_skyscan_template_altitudes_follow_rulebook():
    p = M.skyscan_template(HOME, 45)
    alts = [i.alt for i in p.items if i.command in (16, 22)]
    assert p.items[0].command == 22 and p.items[0].alt == 5
    assert 3 in alts and 10 in alts and 5 in alts
    assert p.items[-1].command == 21
    assert M.validate_plan(p)["ok"]


def test_geo_helpers():
    sq = [[0, 0], [0, 1], [1, 1], [1, 0]]
    assert geo.point_in_polygon(0.5, 0.5, sq) and not geo.point_in_polygon(1.5, 0.5, sq)
    lat, lon = geo.offset(12.0, 77.0, 100, 0)
    assert geo.haversine_m(12.0, 77.0, lat, lon) == pytest.approx(100, rel=1e-3)
    assert geo.bearing_deg(12.0, 77.0, lat, lon) == pytest.approx(0, abs=0.1)
    ev = geo.evaluate_position(0.5, 0.5, {"inclusion": sq, "exclusions": [{"name": "c", "points": [[0.4, 0.4], [0.4, 0.6], [0.6, 0.6], [0.6, 0.4]]}]})
    assert ev["inside_exclusion"] == "c" and not ev["outside_fence"]
    assert geo.evaluate_position(None, None, {"inclusion": sq})["outside_fence"] is False

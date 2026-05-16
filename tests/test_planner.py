from backend.app.services.planner import AStarPlanner


def test_planner_produces_route_for_clear_target() -> None:
    planner = AStarPlanner(grid_step=0.0003)

    route, error = planner.plan(
        start={"lat": 13.0827, "lon": 80.2707},
        goal={"lat": 13.0867, "lon": 80.2757},
        blocked_zones=[],
    )

    assert error is None
    assert len(route) >= 2
    assert route[0]["lat"] == 13.0827


def test_planner_reports_failure_when_goal_is_fully_blocked() -> None:
    planner = AStarPlanner(grid_step=0.0003, padding_steps=6)

    route, error = planner.plan(
        start={"lat": 13.0827, "lon": 80.2707},
        goal={"lat": 13.0830, "lon": 80.2710},
        blocked_zones=[{"lat": 13.0830, "lon": 80.2710, "radius": 0.005}],
        max_iterations=300,
    )

    assert route == []
    assert error is not None

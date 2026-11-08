from __future__ import annotations

import heapq
import math
from dataclasses import dataclass


@dataclass(frozen=True)
class PlanningNode:
    x: int
    y: int


class AStarPlanner:
    def __init__(self, grid_step: float = 0.0002, padding_steps: int = 2) -> None:
        self.grid_step = grid_step
        self.padding_steps = padding_steps

    def _to_grid(self, lat: float, lon: float, origin_lat: float, origin_lon: float) -> PlanningNode:
        return PlanningNode(
            x=round((lat - origin_lat) / self.grid_step),
            y=round((lon - origin_lon) / self.grid_step),
        )

    def _to_geo(self, node: PlanningNode, origin_lat: float, origin_lon: float) -> dict[str, float]:
        return {
            "lat": origin_lat + node.x * self.grid_step,
            "lon": origin_lon + node.y * self.grid_step,
        }

    @staticmethod
    def _heuristic(a: PlanningNode, b: PlanningNode) -> float:
        return math.hypot(a.x - b.x, a.y - b.y)

    def plan(
        self,
        start: dict[str, float],
        goal: dict[str, float],
        blocked_zones: list[dict[str, float]] | None = None,
        max_iterations: int = 20000,
    ) -> tuple[list[dict[str, float]], str | None]:
        blocked_zones = blocked_zones or []
        origin_lat = min(start["lat"], goal["lat"]) - self.grid_step * 20
        origin_lon = min(start["lon"], goal["lon"]) - self.grid_step * 20
        start_node = self._to_grid(start["lat"], start["lon"], origin_lat, origin_lon)
        goal_node = self._to_grid(goal["lat"], goal["lon"], origin_lat, origin_lon)

        def is_blocked(node: PlanningNode) -> bool:
            point = self._to_geo(node, origin_lat, origin_lon)
            for zone in blocked_zones:
                radius = zone["radius"] + self.padding_steps * self.grid_step
                if math.hypot(point["lat"] - zone["lat"], point["lon"] - zone["lon"]) <= radius:
                    return True
            return False

        frontier: list[tuple[float, int, PlanningNode]] = [(0.0, 0, start_node)]
        came_from: dict[PlanningNode, PlanningNode | None] = {start_node: None}
        g_score: dict[PlanningNode, float] = {start_node: 0.0}
        counter = 0
        neighbors = [
            (-1, 0),
            (1, 0),
            (0, -1),
            (0, 1),
            (-1, -1),
            (-1, 1),
            (1, -1),
            (1, 1),
        ]

        iterations = 0
        while frontier and iterations < max_iterations:
            _, _, current = heapq.heappop(frontier)
            if current == goal_node:
                path: list[PlanningNode] = []
                while current is not None:
                    path.append(current)
                    current = came_from[current]
                path.reverse()
                return [self._to_geo(node, origin_lat, origin_lon) for node in path], None

            iterations += 1
            for dx, dy in neighbors:
                neighbor = PlanningNode(current.x + dx, current.y + dy)
                if is_blocked(neighbor):
                    continue
                tentative = g_score[current] + math.hypot(dx, dy)
                if tentative >= g_score.get(neighbor, float("inf")):
                    continue
                came_from[neighbor] = current
                g_score[neighbor] = tentative
                counter += 1
                priority = tentative + self._heuristic(neighbor, goal_node)
                heapq.heappush(frontier, (priority, counter, neighbor))

        return [], "Planner could not find a safe route around the blocked zones."

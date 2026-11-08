# GCS v1.5 documents

These files describe **GCS v1.5.0 / v1.5.1**, the version that added the Mission Planner feature set
(survey grids, DataFlash logs, PID tuning, Follow Me, formation flying and more).

**The v1.5 source code is not in this repository yet.** The code in `gcs/` is **v1.1.0** (the
reliability upgrade). When a page here mentions something that `gcs/` does not have, such as
`features.e2e.mjs`, `test_sitl_fixes.py` or `frontend/public`, it belongs to v1.5.

| File | What it is |
| --- | --- |
| `GCS_README.md` | v1.5 user guide: every page, configuration option and safety rule |
| `IMPLEMENTATION_STATUS.md` | v1.5 feature list with how each one was tested |
| `plan.md` | v1.5 project plan and folder audit |
| `BENCH_TEST.md` | Step-by-step first hardware test with propellers off |
| `MISSION_PLANNER_GAPS.md` | Mission Planner features compared with this GCS |
| `MISSION_SOFTWARE_INTEGRATION_SPEC.md` | HTTP / WebSocket API contract for mission software (v1.5.1) |

The endpoints that Mission 2 (`mission2/src/gcs_client.py`) and `gcs/examples/mission_client.py`
use (`/api/health`, `/api/status`, `/api/events`, `/api/detections`, `/api/camera/*`,
`/api/gimbal/*`, `/api/mission/*`, `/api/vehicle/*`, `/ws`) are all present in v1.1 as well.

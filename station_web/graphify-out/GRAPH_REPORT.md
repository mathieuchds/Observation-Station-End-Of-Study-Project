# Graph Report - station_web  (2026-12-23)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 278 nodes · 664 edges · 9 communities (7 shown, 2 thin omitted)
- Extraction: 81% EXTRACTED · 19% INFERRED · 0% AMBIGUOUS · INFERRED: 123 edges (avg confidence: 0.86)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `e6cdbd49`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- __main__.py
- Station
- control.py
- app.js
- Handler
- SimulatedController
- Handler
- AutomaticTracker
- Handler

## God Nodes (most connected - your core abstractions)
1. `Station` - 49 edges
2. `VisionEngine` - 41 edges
3. `CameraRemote` - 27 edges
4. `main()` - 23 edges
5. `WebStationTest` - 18 edges
6. `simulated_battery()` - 18 edges
7. `VisionTest` - 17 edges
8. `AutomaticTracker` - 15 edges
9. `SimulatedController` - 14 edges
10. `render()` - 12 edges

## Surprising Connections (you probably didn't know these)
- `LocalServer` --uses--> `Station`  [INFERRED]
  __main__.py → control.py
- `WebStationTest` --uses--> `SimulatedController`  [INFERRED]
  test_control.py → control.py
- `LocalServer` --uses--> `VisionEngine`  [INFERRED]
  __main__.py → vision.py
- `LocalServer` --uses--> `CameraRemote`  [INFERRED]
  __main__.py → camera_remote.py
- `main()` --indirect_call--> `simulated_battery()`  [INFERRED]
  __main__.py → control.py

## Import Cycles
- None detected.

## Communities (9 total, 2 thin omitted)

### Community 0 - "__main__.py"
Cohesion: 0.11
Nodes (6): load_tilt_center(), simulated_battery(), Station, valid_angle(), validate_motion_settings(), WebStationTest

### Community 1 - "Station"
Cohesion: 0.08
Nodes (3): ButtonHold, validate_camera_settings(), validate_settings()

### Community 2 - "control.py"
Cohesion: 0.12
Nodes (4): FakeFrame, VisionTest, _is_v4l2_capture(), VisionEngine

### Community 3 - "app.js"
Cohesion: 0.14
Nodes (30): angle(), buttons, byId(), cameraSettingsForm, canStep(), clearMoves(), command(), drainMoves() (+22 more)

### Community 4 - "Handler"
Cohesion: 0.08
Nodes (8): SimulatedController, LocalServer, main(), auto_capture_enabled(), take_automatic_photo(), monitor_battery(), PanConsole, SettingsFile

### Community 5 - "SimulatedController"
Cohesion: 0.13
Nodes (8): nearest_equivalent(), tilt_max(), tilt_min(), tracking_target(), TrackingTarget, vertical_fov(), wrap_angle(), GeometryTest

### Community 7 - "AutomaticTracker"
Cohesion: 0.18
Nodes (4): FakeVision, target(), TrackingTest, AutomaticTracker

## Knowledge Gaps
- **2 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Station` connect `__main__.py` to `Station`, `Handler`, `AutomaticTracker`?**
  _High betweenness centrality (0.222) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `Station` (e.g. with `LocalServer` and `WebStationTest`) actually correct?**
  _`Station` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Should `__main__.py` be split into smaller, more focused modules?**
  _Cohesion score 0.11428571428571428 - nodes in this community are weakly interconnected._
- **Why does `VisionEngine` connect `control.py` to `Station`, `Handler`?**
  _High betweenness centrality (0.219) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `VisionEngine` (e.g. with `LocalServer` and `VisionTest`) actually correct?**
  _`VisionEngine` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Should `Station` be split into smaller, more focused modules?**
  _Cohesion score 0.080338266384778 - nodes in this community are weakly interconnected._
- **Why does `main()` connect `Handler` to `__main__.py`, `Station`, `control.py`, `Handler`, `AutomaticTracker`?**
  _High betweenness centrality (0.143) - this node is a cross-community bridge._
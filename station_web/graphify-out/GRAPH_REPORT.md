# Graph Report - station_web  (2026-12-15)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 152 nodes · 333 edges · 10 communities (3 shown, 7 thin omitted)
- Extraction: 83% EXTRACTED · 17% INFERRED · 0% AMBIGUOUS · INFERRED: 56 edges (avg confidence: 0.86)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `a344d37c`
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
1. `Station` - 45 edges
2. `WebStationTest` - 17 edges
3. `simulated_battery()` - 17 edges
4. `VisionEngine` - 15 edges
5. `SimulatedController` - 15 edges
6. `AutomaticTracker` - 13 edges
7. `TrackingTest` - 10 edges
8. `main()` - 10 edges
9. `Handler` - 8 edges
10. `render()` - 8 edges

## Surprising Connections (you probably didn't know these)
- `LocalServer` --uses--> `Station`  [INFERRED]
  __main__.py → control.py
- `TrackingTest` --uses--> `AutomaticTracker`  [INFERRED]
  test_tracking.py → tracking.py
- `WebStationTest` --uses--> `SimulatedController`  [INFERRED]
  test_control.py → control.py
- `WebStationTest` --uses--> `Station`  [INFERRED]
  test_control.py → control.py
- `TrackingTest` --uses--> `Station`  [INFERRED]
  test_tracking.py → control.py

## Import Cycles
- None detected.

## Communities (10 total, 7 thin omitted)

### Community 1 - "Station"
Cohesion: 0.19
Nodes (20): angle(), buttons, byId(), canStep(), clearMoves(), command(), drainMoves(), endHold() (+12 more)

### Community 2 - "control.py"
Cohesion: 0.14
Nodes (5): LocalServer, main(), monitor_battery(), FakeVision, AutomaticTracker

### Community 4 - "Handler"
Cohesion: 0.17
Nodes (3): _is_v4l2_capture(), validate_settings(), VisionEngine

## Knowledge Gaps
- **7 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Station` connect `Handler` to `__main__.py`, `control.py`, `app.js`, `SimulatedController`, `.move`, `Handler`?**
  _High betweenness centrality (0.322) - this node is a cross-community bridge._
- **Are the 3 inferred relationships involving `Station` (e.g. with `LocalServer` and `WebStationTest`) actually correct?**
  _`Station` has 3 INFERRED edges - model-reasoned connections that need verification._
- **Should `__main__.py` be split into smaller, more focused modules?**
  _Cohesion score 0.10967741935483871 - nodes in this community are weakly interconnected._
- **Why does `VisionEngine` connect `Handler` to `__main__.py`, `control.py`?**
  _High betweenness centrality (0.148) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `WebStationTest` (e.g. with `SimulatedController` and `Station`) actually correct?**
  _`WebStationTest` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Should `control.py` be split into smaller, more focused modules?**
  _Cohesion score 0.1437908496732026 - nodes in this community are weakly interconnected._
- **Why does `SimulatedController` connect `SimulatedController` to `__main__.py`, `control.py`, `app.js`?**
  _High betweenness centrality (0.091) - this node is a cross-community bridge._
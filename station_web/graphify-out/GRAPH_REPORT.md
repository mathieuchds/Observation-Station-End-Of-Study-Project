# Graph Report - station_web  (2026-12-15)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 145 nodes · 313 edges · 11 communities (3 shown, 8 thin omitted)
- Extraction: 85% EXTRACTED · 15% INFERRED · 0% AMBIGUOUS · INFERRED: 48 edges (avg confidence: 0.86)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `3b444eac`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Station
- control.py
- app.js
- Handler
- SimulatedController
- Handler
- AutomaticTracker
- Handler
- .reference_pan

## God Nodes (most connected - your core abstractions)
1. `Station` - 41 edges
2. `VisionEngine` - 15 edges
3. `SimulatedController` - 15 edges
4. `WebStationTest` - 15 edges
5. `simulated_battery()` - 15 edges
6. `AutomaticTracker` - 12 edges
7. `TrackingTest` - 10 edges
8. `main()` - 10 edges
9. `Handler` - 8 edges
10. `render()` - 8 edges

## Surprising Connections (you probably didn't know these)
- `TrackingTest` --uses--> `Station`  [INFERRED]
  test_tracking.py → control.py
- `TrackingTest` --uses--> `AutomaticTracker`  [INFERRED]
  test_tracking.py → tracking.py
- `WebStationTest` --uses--> `SimulatedController`  [INFERRED]
  test_control.py → control.py
- `LocalServer` --uses--> `Station`  [INFERRED]
  __main__.py → control.py
- `WebStationTest` --uses--> `Station`  [INFERRED]
  test_control.py → control.py

## Import Cycles
- None detected.

## Communities (11 total, 8 thin omitted)

### Community 1 - "Station"
Cohesion: 0.22
Nodes (18): angle(), buttons, byId(), canStep(), clearMoves(), command(), drainMoves(), endHold() (+10 more)

### Community 2 - "control.py"
Cohesion: 0.17
Nodes (3): _is_v4l2_capture(), validate_settings(), VisionEngine

### Community 4 - "Handler"
Cohesion: 0.21
Nodes (3): LocalServer, main(), monitor_battery()

## Knowledge Gaps
- **8 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Station` connect `SimulatedController` to `__main__.py`, `app.js`, `Handler`, `Handler`, `.move`, `.reference_pan`?**
  _High betweenness centrality (0.314) - this node is a cross-community bridge._
- **Are the 3 inferred relationships involving `Station` (e.g. with `LocalServer` and `WebStationTest`) actually correct?**
  _`Station` has 3 INFERRED edges - model-reasoned connections that need verification._
- **Should `__main__.py` be split into smaller, more focused modules?**
  _Cohesion score 0.13043478260869565 - nodes in this community are weakly interconnected._
- **Why does `VisionEngine` connect `control.py` to `__main__.py`, `Handler`?**
  _High betweenness centrality (0.156) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `SimulatedController` (e.g. with `WebStationTest` and `TrackingTest`) actually correct?**
  _`SimulatedController` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Why does `SimulatedController` connect `app.js` to `__main__.py`, `Handler`, `Handler`?**
  _High betweenness centrality (0.094) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `WebStationTest` (e.g. with `SimulatedController` and `Station`) actually correct?**
  _`WebStationTest` has 2 INFERRED edges - model-reasoned connections that need verification._
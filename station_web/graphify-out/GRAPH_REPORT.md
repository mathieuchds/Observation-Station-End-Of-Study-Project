# Graph Report - station_web  (2026-11-28)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 94 nodes · 203 edges · 6 communities (3 shown, 3 thin omitted)
- Extraction: 84% EXTRACTED · 16% INFERRED · 0% AMBIGUOUS · INFERRED: 33 edges (avg confidence: 0.86)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `05487ece`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- __main__.py
- Station
- control.py
- app.js
- Handler
- SimulatedController

## God Nodes (most connected - your core abstractions)
1. `Station` - 33 edges
2. `WebStationTest` - 14 edges
3. `SimulatedController` - 12 edges
4. `simulated_battery()` - 12 edges
5. `Handler` - 8 edges
6. `main()` - 8 edges
7. `render()` - 7 edges
8. `drainMoves()` - 6 edges
9. `canStep()` - 5 edges
10. `command()` - 5 edges

## Surprising Connections (you probably didn't know these)
- `WebStationTest` --uses--> `Station`  [INFERRED]
  test_control.py → control.py
- `LocalServer` --uses--> `Station`  [INFERRED]
  __main__.py → control.py
- `main()` --indirect_call--> `simulated_battery()`  [INFERRED]
  __main__.py → control.py
- `main()` --calls--> `SimulatedController`  [EXTRACTED]
  __main__.py → control.py
- `WebStationTest` --uses--> `SimulatedController`  [INFERRED]
  test_control.py → control.py

## Import Cycles
- None detected.

## Communities (6 total, 3 thin omitted)

### Community 0 - "__main__.py"
Cohesion: 0.17
Nodes (3): simulated_battery(), SimulatedController, WebStationTest

### Community 2 - "control.py"
Cohesion: 0.23
Nodes (17): angle(), buttons, byId(), canStep(), clearMoves(), command(), drainMoves(), endHold() (+9 more)

### Community 4 - "Handler"
Cohesion: 0.21
Nodes (3): LocalServer, main(), monitor_battery()

## Knowledge Gaps
- **3 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Station` connect `Station` to `__main__.py`, `app.js`, `Handler`?**
  _High betweenness centrality (0.302) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `Station` (e.g. with `LocalServer` and `WebStationTest`) actually correct?**
  _`Station` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Why does `SimulatedController` connect `__main__.py` to `app.js`, `Handler`?**
  _High betweenness centrality (0.117) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `WebStationTest` (e.g. with `SimulatedController` and `Station`) actually correct?**
  _`WebStationTest` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Why does `Handler` connect `SimulatedController` to `Handler`?**
  _High betweenness centrality (0.114) - this node is a cross-community bridge._
- **Are the 8 inferred relationships involving `simulated_battery()` (e.g. with `main()` and `.test_centre_tilt_persistant_et_limites_reelles()`) actually correct?**
  _`simulated_battery()` has 8 INFERRED edges - model-reasoned connections that need verification._
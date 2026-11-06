# IoT simulator and edge gateway
`run_simulator.py` (one thread per patient, scenario timeline, control API on :8100) · `sensors/wearable.py` · `gateway/edge_gateway.py` (local quality check, offline hard-limit alerts, persistent SQLite store-and-forward, heartbeats, config polling) · `scenarios/scenarios.py` (normal, demo, stress).

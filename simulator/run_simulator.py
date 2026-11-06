"""Smart Vitals IoT simulator: one simulated wearable + edge gateway per synthetic patient.

    python simulator/run_simulator.py --api-url http://localhost:8000 --scenario demo

Each patient runs at the sensor interval configured for them in the backend (the gateway polls
``/api/v1/ingest/config``), so changing the interval on the dashboard changes the stream.
A small control API (default port 8100) lets the presenter trigger scenarios live:

    GET  /status                       -> per-patient state, buffer sizes, gateway statistics
    POST /trigger {"patient": "SV-0003", "action": "episode", "kind": "respiratory", "severity": "CRITICAL", "acute": true}
    POST /trigger {"patient": "SV-0005", "action": "fault", "fault": "artefact", "vital": "spo2"}
    POST /trigger {"patient": "all", "action": "outage", "seconds": 30}

The control API is a DEMO TOOL for the simulated environment, not part of the clinical system.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gateway.edge_gateway import BufferStore, EdgeGateway  # noqa: E402
from scenarios.scenarios import SCENARIOS  # noqa: E402
from sensors.wearable import Wearable  # noqa: E402

import hashlib  # noqa: E402
import hmac  # noqa: E402

from smartvitals_core.generator import StreamConfig, make_cohort  # noqa: E402

log = logging.getLogger("smartvitals.simulator")
DEMO_SEED = 2026  # must match backend/app/db/seed.py


def device_key(secret: str, serial: str) -> str:
    """Provisioning: the simulator plays the role of the installer who holds the device secret."""
    return hmac.new(secret.encode(), serial.encode(), hashlib.sha256).hexdigest()[:40]


class PatientNode:
    def __init__(self, profile, api_url, secret, store, seed, config):
        self.profile = profile
        self.serial = f"DEV-{profile.patient_key.split('-')[1]}"
        self.wearable = Wearable(profile, self.serial, seed, config)
        self.gateway = EdgeGateway(api_url, self.serial, device_key(secret, self.serial), profile.conditions, profile.glucose_monitored, store)
        self.interval = 5.0
        self.status = "ACTIVE"
        self.last_event = ""
        self.lock = threading.Lock()

    def apply(self, action: dict) -> str:
        a = action["action"]
        with self.lock:
            s = self.wearable.stream
            if a == "episode":
                ep = s.force_episode(action["kind"], action["severity"], bool(action.get("acute", False)), action.get("plateau"))
                msg = f"{action['severity']} {action['kind']} episode (ramp {ep.ramp_up} readings)"
            elif a == "fault":
                s.force_fault(action["fault"], int(action.get("duration", 1)), action.get("vital", "spo2"))
                msg = f"fault {action['fault']} on {action.get('vital', 'all')}"
            elif a == "disconnect":
                self.gateway.disconnected_until = time.time() + float(action.get("seconds", 60))
                msg = f"device disconnected for {action.get('seconds', 60)}s"
            elif a == "outage":
                self.gateway.network_down_until = time.time() + float(action.get("seconds", 30))
                msg = f"network outage {action.get('seconds', 30)}s"
            elif a == "duplicate":
                res = self.gateway.retransmit_last()
                msg = f"retransmitted last readings -> {json.dumps({k: res.get(k) for k in ('stored', 'duplicates')}) if res else 'nothing to resend'}"
            elif a == "recover":
                s.clear_episode()
                msg = "episode cleared"
            else:
                raise ValueError(f"unknown action {a}")
        self.last_event = msg
        log.info("[%s] %s", self.profile.patient_key, msg)
        return msg

    def run(self, stop: threading.Event) -> None:
        last_cfg, last_hb = 0.0, 0.0
        while not stop.is_set():
            t0 = time.time()
            if t0 - last_cfg > 30:
                cfg = self.gateway.fetch_config()
                if cfg:
                    self.interval = float(cfg["interval_seconds"])
                    self.status = cfg["monitoring_status"]
                last_cfg = t0
            if not self.gateway.disconnected:
                with self.lock:
                    out = self.wearable.read()
                self.gateway.accept(out["reading"])
                self.gateway.flush()
                if t0 - last_hb > 10:
                    self.gateway.heartbeat(self.wearable.battery_pct)
                    last_hb = t0
            stop.wait(max(0.2, self.interval - (time.time() - t0)))


def pick(nodes: dict, who: str, used: set) -> list:
    if who == "all":
        return list(nodes.values())
    pool = [n for n in nodes.values() if n.profile.patient_key not in used]
    if who in ("HTN", "AF", "T1DM", "T2DM"):
        pool = [n for n in pool if who in n.profile.conditions] or [n for n in nodes.values() if who in n.profile.conditions]
    elif who.startswith("SV-"):
        pool = [nodes[who]] if who in nodes else []
    return pool[:1]


def make_handler(nodes: dict, timeline: list, started_at: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body) -> None:
            data = json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != "/status":
                return self._send(404, {"detail": "not found"})
            self._send(
                200,
                {
                    "patients": [
                        {
                            "mrn": k,
                            "conditions": n.profile.conditions,
                            "interval_seconds": n.interval,
                            "buffered": n.gateway.store.size(n.serial),
                            "network_down": n.gateway.network_down,
                            "disconnected": n.gateway.disconnected,
                            "episode": (n.wearable.stream.episode.kind + "/" + n.wearable.stream.episode.severity) if n.wearable.stream.episode else None,
                            "allowed_episodes": n.wearable.stream.allowed_episode_types(),
                            "last_event": n.last_event,
                            "stats": vars(n.gateway.stats),
                        }
                        for k, n in nodes.items()
                    ],
                    "timeline": timeline,
                    "started_at": started_at,
                },
            )

        def do_POST(self):
            if self.path != "/trigger":
                return self._send(404, {"detail": "not found"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
                targets = pick(nodes, body.get("patient", "any"), set())
                if not targets:
                    return self._send(404, {"detail": "no matching patient"})
                self._send(200, {"applied": [{"mrn": n.profile.patient_key, "result": n.apply(body)} for n in targets]})
            except (ValueError, KeyError) as exc:
                self._send(400, {"detail": str(exc)})

    return Handler


def wait_for_api(api_url: str, timeout: float = 120) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if requests.get(f"{api_url}/api/v1/health", timeout=3).status_code == 200:
                return
        except requests.RequestException:
            pass
        log.info("Waiting for API at %s ...", api_url)
        time.sleep(3)
    raise SystemExit("API not reachable")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api-url", default=os.getenv("API_URL", "http://localhost:8000"))
    ap.add_argument("--scenario", default=os.getenv("SCENARIO", "normal"), choices=sorted(SCENARIOS))
    ap.add_argument("--patients", type=int, default=int(os.getenv("SEED_PATIENTS", "12")))
    ap.add_argument("--buffer", default=os.getenv("BUFFER_PATH", "simulator_buffer.sqlite3"))
    ap.add_argument("--control-port", type=int, default=int(os.getenv("CONTROL_PORT", "8100")))
    ap.add_argument("--duration", type=float, default=float(os.getenv("DURATION", "0")), help="seconds (0 = run until stopped)")
    ap.add_argument("--device-secret", default=os.getenv("DEVICE_KEY_SECRET", "dev-only-device-secret-change-me"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    wait_for_api(args.api_url)
    stress = args.scenario == "stress"
    cfg = StreamConfig(episode_rate_per_day=40.0 if stress else 0.0, fault_scale=3.0 if stress else 0.5)
    profiles = make_cohort(args.patients, DEMO_SEED)
    store = BufferStore(args.buffer)
    nodes = {p.patient_key: PatientNode(p, args.api_url, args.device_secret, store, DEMO_SEED * 100 + i, cfg) for i, p in enumerate(profiles)}

    stop = threading.Event()
    threads = [threading.Thread(target=n.run, args=(stop,), daemon=True, name=k) for k, n in nodes.items()]
    for t in threads:
        t.start()
    timeline: list[dict] = []
    started_at = datetime.now(timezone.utc).isoformat()
    server = ThreadingHTTPServer(("0.0.0.0", args.control_port), make_handler(nodes, timeline, started_at))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("Simulating %d patients, scenario=%s, control API on :%d", len(nodes), args.scenario, args.control_port)

    start, used = time.time(), set()
    pending = sorted(SCENARIOS[args.scenario], key=lambda a: a["at"])
    try:
        while not stop.is_set():
            elapsed = time.time() - start
            while pending and pending[0]["at"] <= elapsed:
                act = pending.pop(0)
                results = []
                for n in pick(nodes, act["who"], used):
                    if act["action"] == "episode" and act["kind"] not in n.wearable.stream.allowed_episode_types():
                        continue
                    if act["who"] != "all":
                        used.add(n.profile.patient_key)
                    results.append((n.profile.patient_key, n.apply(act)))
                if results:
                    who = "all" if act["who"] == "all" else results[0][0]
                    timeline.append({"t": round(elapsed), "at": datetime.now(timezone.utc).isoformat(), "patient": who, "label": act.get("label", act["action"]), "result": results[0][1]})
            if args.duration and elapsed > args.duration:
                break
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    stop.set()
    server.shutdown()
    summary = {k: vars(n.gateway.stats) | {"buffered": store.size(n.serial)} for k, n in nodes.items()}
    log.info("Final gateway statistics: %s", json.dumps(summary))


if __name__ == "__main__":
    main()

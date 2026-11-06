"""Edge gateway (simulated home hub) — the EDGE tier of the hybrid edge/cloud architecture.

Responsibilities at the edge (justified in the Stage 2 edge-vs-cloud comparison):
* Local data-quality pre-check with the shared rules, so problems are tagged at source
  (``edge_quality:<STATUS>`` flag). The cloud re-validates authoritatively; the edge never drops data.
* Local hard-safety-limit check that works OFFLINE: a breach is flagged ``PRIORITY_HARD_LIMIT``,
  sent ahead of the normal queue, and logged as a local alert if the network is down.
* Store-and-forward: every reading is written to a persistent SQLite buffer before sending and
  deleted only after the cloud acknowledges it, so network outages and restarts lose nothing.
  Replayed readings keep their original device timestamps (the cloud marks them LATE).
* Retransmission is safe because the cloud ingests idempotently on (device, sequence_no).
* Heartbeats let the cloud distinguish "device offline" from "patient stable".
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from dataclasses import dataclass, field

import requests

from smartvitals_core.quality import assess_reading, step_overrides_for
from smartvitals_core.vitals import VITALS, hard_limit_breaches

log = logging.getLogger("smartvitals.gateway")


class BufferStore:
    """Persistent, thread-safe store-and-forward buffer shared by all simulated gateways."""

    def __init__(self, path: str) -> None:
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS buffer (serial TEXT, seq INTEGER, priority INTEGER, payload TEXT, PRIMARY KEY (serial, seq))"
            )
            self._conn.commit()

    def put(self, serial: str, seq: int, payload: dict, priority: bool) -> None:
        with self._lock:
            self._conn.execute("INSERT OR IGNORE INTO buffer VALUES (?, ?, ?, ?)", (serial, seq, int(priority), json.dumps(payload)))
            self._conn.commit()

    def take(self, serial: str, limit: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM buffer WHERE serial = ? ORDER BY priority DESC, seq ASC LIMIT ?", (serial, limit)
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def ack(self, serial: str, seqs: list[int]) -> None:
        with self._lock:
            self._conn.executemany("DELETE FROM buffer WHERE serial = ? AND seq = ?", [(serial, s) for s in seqs])
            self._conn.commit()

    def size(self, serial: str | None = None) -> int:
        with self._lock:
            if serial is None:
                return self._conn.execute("SELECT COUNT(*) FROM buffer").fetchone()[0]
            return self._conn.execute("SELECT COUNT(*) FROM buffer WHERE serial = ?", (serial,)).fetchone()[0]


@dataclass
class GatewayStats:
    sent: int = 0
    acked: int = 0
    duplicates_acked: int = 0
    send_failures: int = 0
    local_alerts: int = 0
    edge_flags: dict = field(default_factory=dict)


class EdgeGateway:
    def __init__(self, api_url: str, serial: str, device_key: str, conditions: list[str], glucose_enabled: bool, store: BufferStore, batch_size: int = 200, timeout_s: float = 5.0) -> None:
        self.api_url = api_url.rstrip("/")
        self.serial = serial
        self.store = store
        self.headers = {"X-Device-Serial": serial, "X-Device-Key": device_key}
        self.glucose_enabled = glucose_enabled
        self.overrides = step_overrides_for(conditions)
        self.batch_size = batch_size
        self.timeout_s = timeout_s
        self.history: list[dict] = []
        self.stats = GatewayStats()
        self.network_down_until = 0.0  # simulated outage of THIS gateway's uplink
        self.disconnected_until = 0.0  # simulated device switched off: nothing sent at all
        self.session = requests.Session()
        self.last_ack: list[dict] = []  # recent acknowledged payloads (for duplicate-retransmission tests)

    # ---------------------------------------------------------------- edge processing
    def accept(self, reading: dict) -> dict:
        values = {v: reading.get(v) for v in VITALS}
        q = assess_reading(values, self.history, self.glucose_enabled, max_step_overrides=self.overrides)
        self.history.append({**values, "quality_status": q.status, "quality_detail": q.detail})
        self.history = self.history[-25:]
        flags = [f"edge_quality:{q.status}"]
        self.stats.edge_flags[q.status] = self.stats.edge_flags.get(q.status, 0) + 1
        priority = False
        if q.status in ("VALID", "MISSING") and hard_limit_breaches({k: v for k, v in values.items() if v is not None}):
            flags.append("PRIORITY_HARD_LIMIT")
            priority = True
            if self.network_down:
                self.stats.local_alerts += 1
                log.warning("[%s] LOCAL ALERT (offline): hard safety limit breached %s", self.serial, values)
        if self.network_down or self.disconnected:
            flags.append("buffered_offline")
        reading = {**reading, "gateway_flags": flags}
        self.store.put(self.serial, reading["sequence_no"], reading, priority)
        return reading

    @property
    def network_down(self) -> bool:
        return time.time() < self.network_down_until

    @property
    def disconnected(self) -> bool:
        return time.time() < self.disconnected_until

    # ---------------------------------------------------------------- uplink
    def flush(self) -> int:
        """Send buffered readings oldest-first (priority first). Returns readings acknowledged."""
        if self.disconnected:
            return 0
        total = 0
        while True:
            batch = self.store.take(self.serial, self.batch_size)
            if not batch:
                return total
            if self.network_down:
                return total
            try:
                self.stats.sent += len(batch)
                resp = self.session.post(f"{self.api_url}/api/v1/ingest/readings", json={"readings": batch}, headers=self.headers, timeout=self.timeout_s)
            except requests.RequestException as exc:
                self.stats.send_failures += 1
                log.warning("[%s] uplink error (%s); %d readings kept in buffer", self.serial, exc.__class__.__name__, self.store.size(self.serial))
                return total
            if resp.status_code == 200:
                body = resp.json()
                self.store.ack(self.serial, [r["sequence_no"] for r in batch])
                self.stats.acked += body["stored"]
                self.stats.duplicates_acked += body["duplicates"]
                self.last_ack = (self.last_ack + batch)[-5:]
                total += len(batch)
                for res in body["results"]:
                    if res.get("alert_action") in ("CREATE", "ESCALATE"):
                        log.info("[%s] cloud raised alert: %s (%s)", self.serial, res.get("classification"), res.get("alert_action"))
                if len(batch) < self.batch_size:
                    return total
            elif resp.status_code in (401, 403, 413, 422):
                # Permanent rejection: keep data for inspection but stop retrying this batch.
                log.error("[%s] cloud rejected batch (%s): %s", self.serial, resp.status_code, resp.text[:200])
                self.stats.send_failures += 1
                return total
            else:  # 5xx: database or server problem -> retry later, keep buffer
                self.stats.send_failures += 1
                log.warning("[%s] cloud returned %s; keeping %d buffered", self.serial, resp.status_code, self.store.size(self.serial))
                return total

    def heartbeat(self, battery_pct: float | None) -> bool:
        if self.disconnected or self.network_down:
            return False
        try:
            r = self.session.post(
                f"{self.api_url}/api/v1/ingest/heartbeat",
                json={"device_serial": self.serial, "battery_pct": battery_pct, "buffered_readings": self.store.size(self.serial)},
                headers=self.headers,
                timeout=self.timeout_s,
            )
            return r.status_code == 204
        except requests.RequestException:
            return False

    def fetch_config(self) -> dict | None:
        if self.disconnected or self.network_down:
            return None
        try:
            r = self.session.get(f"{self.api_url}/api/v1/ingest/config", headers=self.headers, timeout=self.timeout_s)
            return r.json() if r.status_code == 200 else None
        except requests.RequestException:
            return None

    def retransmit_last(self) -> dict | None:
        """Re-send the last acknowledged readings (simulates a gateway retry after a lost ACK)."""
        if not self.last_ack:
            return None
        r = self.session.post(f"{self.api_url}/api/v1/ingest/readings", json={"readings": self.last_ack}, headers=self.headers, timeout=self.timeout_s)
        return r.json() if r.status_code == 200 else {"status": r.status_code}

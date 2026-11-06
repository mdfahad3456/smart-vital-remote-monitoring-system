"""Capture GENUINE screenshots of the running system with a headless browser (evidence for the report).

    python scripts/capture_screenshots.py --user admin --shots overview,alerts,patient:SV-0002,config:SV-0001 --prefix 03

Shots: login, overview, patients, alerts, alerts_history, patient:<MRN>, config:<MRN>, admin, audit,
model, simulator, docs, portal (logs in as the patient account).
Requires the stack to be running and Playwright with Chrome/Chromium. Images are real renders of
the live dashboard and are never edited afterwards.
"""
from __future__ import annotations

import argparse
import os
import re
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

BASE = os.getenv("DASHBOARD_URL", "http://localhost:8501")
API = os.getenv("API_URL", "http://localhost:8000")
PASSWORDS = {"admin": "Admin#2026", "dr.patel": "Clinician#2026", "dr.okafor": "Clinician#2026", "dr.chen": "Clinician#2026", "patient.sv0001": "Patient#2026"}


def login(page: Page, user: str) -> None:
    page.goto(BASE)
    page.get_by_label("Username", exact=True).fill(user)
    page.get_by_label("Password", exact=True).fill(PASSWORDS[user])
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_selector("text=Signed in as", timeout=20000)
    time.sleep(3)


def nav(page: Page, title: str, wait: float = 5) -> None:
    page.get_by_role("link", name=title).first.click()
    time.sleep(wait)


def choose(page: Page, mrn: str) -> None:
    page.get_by_role("combobox").first.click()
    time.sleep(0.8)
    page.get_by_role("option", name=re.compile(mrn)).first.click()
    time.sleep(5)


def shot(page: Page, out: Path, name: str, full: bool = True) -> None:
    path = out / f"{name}.png"
    page.screenshot(path=str(path), full_page=full)
    print(f"saved {path}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/evidence/screenshots")
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--user", default="admin")
    ap.add_argument("--shots", required=True)
    ap.add_argument("--chrome", default=os.getenv("CHROME_PATH", "/usr/bin/google-chrome"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chrome if Path(args.chrome).exists() else None, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        logged_in = False
        for item in args.shots.split(","):
            kind, _, arg = item.partition(":")
            name = f"{args.prefix}_{kind}{'_' + arg if arg else ''}"
            if kind == "login":
                page.goto(BASE)
                page.wait_for_selector("text=Sign in", timeout=20000)
                time.sleep(2)
                shot(page, out, name, full=False)
                continue
            if kind == "docs":
                page.goto(f"{API}/docs")
                time.sleep(3)
                shot(page, out, name, full=False)
                continue
            if kind == "portal":
                login(page, "patient.sv0001")
                time.sleep(3)
                shot(page, out, name)
                logged_in = False
                continue
            if not logged_in:
                login(page, args.user)
                logged_in = True
            if kind == "overview":
                nav(page, "Overview")
            elif kind == "patients":
                nav(page, "Patients")
            elif kind in ("alerts", "alerts_history"):
                nav(page, "Alerts")
                if kind == "alerts_history":
                    page.get_by_role("tab", name="History").click()
                    time.sleep(3)
            elif kind == "patient":
                nav(page, "Patient detail")
                choose(page, arg)
            elif kind == "config":
                nav(page, "Configuration")
                choose(page, arg)
            elif kind in ("admin", "audit", "model"):
                nav(page, "Administration")
                if kind != "admin":
                    page.get_by_role("tab", name={"audit": "Audit log", "model": "ML model"}[kind]).click()
                    time.sleep(3)
            elif kind == "simulator":
                nav(page, "Simulator control")
            shot(page, out, name, full=kind not in ("audit",))
        browser.close()


if __name__ == "__main__":
    main()

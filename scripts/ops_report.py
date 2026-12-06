"""Ops report from Cloud Logging for a time window: requests, error rate by type, timeouts, p50/p95
latency, and every ERROR-level app log grouped by message. Writes evals/results/<date>_ops.json.

A3 lost points for a log nobody had read. Every non-zero error class in this file must be explained in
evals/failure_modes.md before it is submitted.

Usage: python scripts/ops_report.py --since 2026-12-05T00:00:00Z [--until ...] [--project assignment-4-516718]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evals.common import RESULTS, commit  # noqa: E402

SERVICE = "exposure-scout"


def read(project: str, flt: str, limit: int = 20000) -> list[dict[str, Any]]:
    out = subprocess.run(
        ["gcloud", "logging", "read", flt, "--project", project, "--format", "json", "--limit", str(limit)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if out.returncode != 0:
        raise SystemExit(out.stderr[-1000:])
    return json.loads(out.stdout or "[]")


def pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))], 3)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True)
    ap.add_argument("--until", default=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    ap.add_argument("--project", default="assignment-4-516718")
    a = ap.parse_args()
    base = (
        f'resource.type="cloud_run_revision" AND resource.labels.service_name="{SERVICE}"'
        f' AND timestamp>="{a.since}" AND timestamp<="{a.until}"'
    )
    reqs = [e for e in read(a.project, base + " AND httpRequest:*") if "httpRequest" in e]
    errs = read(a.project, base + " AND severity>=ERROR AND NOT httpRequest:*")

    status = Counter()
    lat: list[float] = []
    by_path_class = Counter()
    timeouts = 0
    for e in reqs:
        h = e["httpRequest"]
        code = int(h.get("status", 0))
        status[f"{code // 100}xx"] += 1
        path = h.get("requestUrl", "").split("?")[0].split(".run.app", 1)[-1]
        if code >= 400:
            by_path_class[f"{code} {path if len(path) < 60 else path[:60]}"] += 1
        if code in (504, 408):
            timeouts += 1
        if h.get("latency"):
            lat.append(float(str(h["latency"]).rstrip("s")))
    app_errors = Counter()
    for e in errs:
        p = e.get("jsonPayload") or {}
        msg = p.get("message") or (e.get("textPayload") or "")[:120]
        app_errors[f"{p.get('logger', 'text')}: {msg}"] += 1

    n = len(reqs)
    report = {
        "run_at_utc": datetime.now(UTC).isoformat(),
        "commit": commit(),
        "window": {"since": a.since, "until": a.until},
        "requests": n,
        "status_classes": dict(status),
        "error_rate_5xx": round(status.get("5xx", 0) / n, 4) if n else None,
        "rate_4xx": round(status.get("4xx", 0) / n, 4) if n else None,
        "timeouts": timeouts,
        "latency_s": {"p50": pct(lat, 50), "p95": pct(lat, 95), "max": max(lat) if lat else None},
        "non_2xx_by_status_and_path": dict(by_path_class.most_common()),
        "app_error_logs": dict(app_errors.most_common()),
        "note": "4xx include deliberate guardrail and auth refusals made while verifying deploys; see failure_modes.md",
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{datetime.now(UTC).date()}_ops.json"
    out.write_text(json.dumps(report, indent=2))
    print(
        json.dumps(
            {k: v for k, v in report.items() if k not in ("non_2xx_by_status_and_path", "app_error_logs")}, indent=2
        )
    )
    print("non-2xx:", report["non_2xx_by_status_and_path"])
    print("app errors:", report["app_error_logs"])
    print("wrote", out.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())

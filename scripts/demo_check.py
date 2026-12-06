"""Run right before recording. For each demo run page on the deployed site, confirm the evidence each
rubric line needs is on screen. Reads only public run pages (no DB credentials needed).

Usage: python scripts/demo_check.py --url https://... --runs <run_id> [<run_id> ...]
Checks across the given runs:
  F1  a sub-question with 2+ rounds and a refined query
  F2  a "Plan revised" marker with a trigger
  F3  a "Used memory" badge
  F4  an Approval card (a run paused at the gate) or an approval decision recorded
  G   at least one guardrail event on a run page or the Guardrails page
  TZ  every run page shows times with PST/PDT
"""

from __future__ import annotations

import argparse
import re
import sys

import httpx


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--runs", nargs="+", required=True)
    a = ap.parse_args()
    u = a.url.rstrip("/")
    c = httpx.Client(timeout=60)
    pages = {rid: c.get(f"{u}/runs/{rid}").text for rid in a.runs}
    found: dict[str, list[str]] = {k: [] for k in ("F1", "F2", "F3", "F4", "G", "TZ")}
    for rid, h in pages.items():
        rounds = [int(x) for x in re.findall(r"<strong>Round (\d+)</strong>", h)]
        if rounds and max(rounds) >= 2 and "next query" in h:
            found["F1"].append(rid)
        if "Plan revised" in h and "trigger" in h:
            found["F2"].append(rid)
        if 'id="used-memory"' in h:
            found["F3"].append(rid)
        if 'id="approval"' in h or "Decisions:" in h:
            found["F4"].append(rid)
        if re.search(r"<td>G[1-7]</td>", h) or "G2 excluded" in h:
            found["G"].append(rid)
        if re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} P[SD]T", h):
            found["TZ"].append(rid)
    if not found["G"]:
        g = c.get(f"{u}/guardrails").text
        if re.search(r"<td>G[1-7]</td><td>[a-z_]+</td><td>\d+", g):
            found["G"].append("guardrails page")
    ok_all = True
    for k, v in found.items():
        need_all = k == "TZ"
        ok = (len(v) == len(pages)) if need_all else bool(v)
        ok_all &= ok
        print(f"{'PASS' if ok else 'FAIL'}  {k:3s} {', '.join(v) or 'missing'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())

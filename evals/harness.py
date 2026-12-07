"""Evaluation harness.

    python -m evals.harness --suite quality --mode {agent,single_shot} --runs 3
    python -m evals.harness --suite cost --from evals/results/<date>_quality_agent.json
    (memory suite: python -m evals.memory_suite; ops: python scripts/ops_report.py)

Quality runs the real graph in this process: live EDGAR, live NIM, the real G1/G2 code, memory recall
from Neon (agent mode only). Reports go to an in-memory store and the publish gate is off, so evals do
not fill the demo memory with drafts; every LLM call and research round is still logged to Neon.

Gold labels come only from evals/questions.yaml (Agam labels them). A gold entry:
    {company: "GSI Technology", cik: "0001126741", relationship: supplier, source: "<accession>"}
where `relationship` is what the TARGET is to that company (TSMC is GSI's supplier). Questions with no
gold entries still run and report rounds, revisions, drops and tokens, but get no precision/recall.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evals.common import RESULTS, commit  # noqa: E402
from scout import db  # noqa: E402
from scout.agent.deps import DbRecorder, DbRevisions, Deps  # noqa: E402
from scout.agent.graph import build_graph  # noqa: E402
from scout.agent.store import MemoryStore  # noqa: E402
from scout.config import get_settings  # noqa: E402
from scout.edgar.client import SecClient  # noqa: E402
from scout.edgar.companies import company_index, norm_name  # noqa: E402
from scout.edgar.fetch import PostgresCache  # noqa: E402
from scout.llm.nim import LlmError, NimClient  # noqa: E402
from scout.memory.store import DbMemory, EmptyMemory  # noqa: E402

G1_REASONS = {"quote_not_in_passage", "unknown_passage"}


def load_questions(path: Path) -> list[dict[str, Any]]:
    data = yaml.safe_load(path.read_text())
    return [q for q in data.get("questions", []) if q.get("target")]


# CAPMAP:EVAL:start
def key(cik: str | None, name: str) -> str:
    return (cik or "").lstrip("0") or norm_name(name)


def score(findings: list[dict[str, Any]], gold: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not gold:
        return None
    pred = {key(f.get("exposed_cik"), f["exposed_company"]): f["target_role"] for f in findings}
    want = {key(str(g.get("cik") or ""), g["company"]): g.get("relationship") for g in gold}
    hit = set(pred) & set(want)
    return {
        "precision": round(len(hit) / len(pred), 3) if pred else 0.0,
        "recall": round(len(hit) / len(want), 3),
        "relationship_accuracy": round(sum(pred[k] == want[k] for k in hit) / len(hit), 3) if hit else None,
        "true_positives": sorted(hit),
        "false_positives": sorted(set(pred) - set(want)),
        "missed": sorted(set(want) - set(pred)),
    }


async def one_run(deps: Deps, q: dict[str, Any], mode: str) -> dict[str, Any]:
    idx = deps.companies
    target = idx.resolve(q["target"])
    if target is None:
        return {"id": q["id"], "error": f"target {q['target']!r} did not resolve"}
    run_id = str(uuid.uuid4())
    rec = DbRecorder()
    d = Deps(
        **{
            **deps.__dict__,
            "recorder": rec,
            "store": MemoryStore(),
            "memory": DbMemory() if mode == "agent" else EmptyMemory(),
        }
    )
    t0 = time.perf_counter()
    try:
        out = await build_graph(d).ainvoke(
            {
                "run_id": run_id,
                "question": q["question"],
                "target": target.model_dump(),
                "window": [str(q["window"]["start"]), str(q["window"]["end"])],
                "forms": ["10-K", "10-Q", "20-F"],
                "mode": mode,
                "publish_gate": False,
            },
            config={"configurable": {"thread_id": run_id}},
        )
    except LlmError as e:
        return {"id": q["id"], "run_id": run_id, "error": f"llm:{e.kind}"}
    secs = time.perf_counter() - t0
    rounds = rec.rows
    cands = sum(r.get("candidates_found", 0) for r in rounds)
    g1 = sum(1 for r in rounds for x in r.get("drops", []) if x["reason"] in G1_REASONS)
    per_sq = [r["rounds"] for r in out.get("research", [])]
    return {
        "id": q["id"],
        "run_id": run_id,
        "seconds": round(secs, 1),
        "tokens": out.get("tokens", 0),
        "revisions": out.get("revisions", 0),
        "sub_questions": len(per_sq),
        "rounds_per_sub_question": round(statistics.mean(per_sq), 2) if per_sq else 0,
        "candidates": cands,
        "g1_dropped": g1,
        "g1_drop_share": round(g1 / cands, 3) if cands else None,
        "g2_flagged": sum(len(r.get("flagged", [])) for r in rounds),
        "findings": [
            {k: f[k] for k in ("exposed_company", "exposed_cik", "exposed_status", "target_role", "accession")}
            for f in out.get("findings", [])
        ],
        "budget_exceeded": out.get("budget_exceeded", False),
        "score": score(out.get("findings", []), q.get("gold") or []),
    }


def agg(values: list[float]) -> dict[str, float | None]:
    v = [x for x in values if x is not None]
    if not v:
        return {"mean": None, "std": None, "n": 0}
    return {
        "mean": round(statistics.mean(v), 3),
        "std": round(statistics.stdev(v), 3) if len(v) > 1 else 0.0,
        "n": len(v),
    }


async def quality(mode: str, runs: int, path: Path, only: list[str] | None, tag: str = "") -> Path:
    s = get_settings()
    qs = [q for q in load_questions(path) if not only or q["id"] in only]
    labeled = [q for q in qs if q.get("gold")]
    if len(labeled) < 5:
        print(f"note: only {len(labeled)} labeled questions; precision/recall cover those only (AGENTS.md section 8)")
    sec = SecClient(s)
    deps = Deps(
        settings=s,
        sec=sec,
        llm=NimClient(s),
        companies=await company_index(sec),
        cache=PostgresCache(),
        revisions=DbRevisions(),
    )
    all_runs: list[list[dict[str, Any]]] = []
    for r in range(runs):
        batch = []
        for q in qs:
            res = await one_run(deps, q, mode)
            print(
                f"run {r + 1} {q['id']}: {res.get('error') or (res['score'] or {}).get('recall', 'unlabeled')}"
                f" rounds/sq {res.get('rounds_per_sub_question')} rev {res.get('revisions')} tokens {res.get('tokens')}"
            )
            batch.append(res)
        all_runs.append(batch)
    await sec.aclose()

    def metric(name: str, from_score: bool = False) -> dict[str, float | None]:
        per_run = []
        for batch in all_runs:
            vals = [
                ((b.get("score") or {}).get(name) if from_score else b.get(name)) for b in batch if "error" not in b
            ]
            vals = [v for v in vals if v is not None]
            per_run.append(statistics.mean(vals) if vals else None)
        return agg(per_run)  # mean/std ACROSS runs of the per-run mean

    summary = {
        "precision": metric("precision", True),
        "recall": metric("recall", True),
        "relationship_accuracy": metric("relationship_accuracy", True),
        "g1_drop_share": metric("g1_drop_share"),
        "rounds_per_sub_question": metric("rounds_per_sub_question"),
        "revisions_per_run": metric("revisions"),
        "tokens_per_run": metric("tokens"),
        "seconds_per_run": metric("seconds"),
        "errors": sum(1 for b in all_runs for x in b if "error" in x),
    }
    now = datetime.now(UTC)
    suffix = f"_{tag}" if tag else ""
    out = RESULTS / f"{now.date()}_quality_{mode}{suffix}.json"
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "run_at_utc": now.isoformat(),
                "commit": commit(),
                "mode": mode,
                "tag": tag or None,
                "runs": runs,
                "questions": len(qs),
                "labeled": len(labeled),
                "models": {
                    "plan": s.model_plan,
                    "extract": s.model_extract,
                    "grade": s.model_grade,
                    "backup": s.model_backup,
                },
                "summary": summary,
                "per_run": all_runs,
            },
            indent=2,
            default=str,
        )
    )
    print(json.dumps(summary, indent=2))
    print("wrote", out.relative_to(ROOT))
    return out


def cost(results_file: Path, price_per_mtok: float) -> Path:
    data = json.loads(results_file.read_text())
    run_ids = [r["run_id"] for batch in data["per_run"] for r in batch if r.get("run_id")]
    with db.connect("ro") as conn:
        rows = conn.execute(
            "SELECT node, count(*), sum(coalesce(tokens_in,0)), sum(coalesce(tokens_out,0)), avg(latency_ms),"
            " sum(CASE WHEN ok THEN 0 ELSE 1 END), sum(CASE WHEN is_backup THEN 1 ELSE 0 END)"
            " FROM llm_calls WHERE run_id = ANY(%s) GROUP BY node ORDER BY node",
            (run_ids,),
        ).fetchall()
    by_node = {
        r[0]: {
            "calls": r[1],
            "tokens_in": int(r[2]),
            "tokens_out": int(r[3]),
            "avg_latency_ms": round(float(r[4])),
            "failed_calls": r[5],
            "backup_calls": r[6],
        }
        for r in rows
    }
    total = sum(v["tokens_in"] + v["tokens_out"] for v in by_node.values())
    per_run = total / len(run_ids) if run_ids else 0
    secs = [r["seconds"] for batch in data["per_run"] for r in batch if r.get("seconds") is not None]
    secs_per_run = statistics.mean(secs) if secs else 180.0  # measured wall time per run; 180 s if absent
    assumptions = {
        "runs_per_week": 200,
        "nim": "free tier during the course (0 USD)",
        "priced_rate_usd_per_million_tokens": price_per_mtok,
        "cloud_run": f"1 vCPU / 1 GiB, {secs_per_run:.0f} s per run (measured mean wall time in this file), "
        "instance-based billing (no CPU throttling), ignoring idle time and the free tier; "
        "us-west1 list price about 0.000018 USD per vCPU-second and 0.000002 USD per GiB-second",
        "neon": "free tier (0.5 GB storage) covers this data size",
    }
    cr_secs = assumptions["runs_per_week"] * secs_per_run  # type: ignore[operator]
    weekly = {
        "llm_usd_at_priced_rate": round(per_run * assumptions["runs_per_week"] / 1e6 * price_per_mtok, 2),  # type: ignore[operator]
        "cloud_run_usd": round(cr_secs * (0.000018 + 0.000002), 2),
        "neon_usd": 0.0,
        "nim_usd_free_tier": 0.0,
    }
    out = results_file.with_name(results_file.name.replace("_quality_", "_cost_"))
    out.write_text(
        json.dumps(
            {
                "run_at_utc": datetime.now(UTC).isoformat(),
                "commit": commit(),
                "from": results_file.name,
                "runs": len(run_ids),
                "tokens_total": total,
                "tokens_per_run": round(per_run),
                "by_node": by_node,
                "weekly_estimate": weekly,
                "assumptions": assumptions,
            },
            indent=2,
        )
    )
    print(json.dumps({"tokens_per_run": round(per_run), "by_node": by_node, "weekly_estimate": weekly}, indent=2))
    print("wrote", out.relative_to(ROOT))
    return out


# CAPMAP:EVAL:end


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", choices=["quality", "cost"], required=True)
    ap.add_argument("--mode", choices=["agent", "single_shot"], default="agent")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--questions", default=str(ROOT / "evals" / "questions.yaml"))
    ap.add_argument("--only", default="", help="comma-separated question ids")
    ap.add_argument("--from", dest="from_file", help="quality results file for the cost suite")
    ap.add_argument("--tag", default="", help="suffix for the results file, e.g. pilot (unlabeled runs)")
    ap.add_argument("--price-per-mtok", type=float, default=0.60, help="stated paid-rate assumption, USD")
    a = ap.parse_args()
    if a.suite == "quality":
        asyncio.run(quality(a.mode, a.runs, Path(a.questions), [x for x in a.only.split(",") if x] or None, a.tag))
    else:
        if not a.from_file:
            raise SystemExit("--from <quality results file> is required for the cost suite")
        cost(Path(a.from_file).resolve(), a.price_per_mtok)
    return 0


if __name__ == "__main__":
    sys.exit(main())

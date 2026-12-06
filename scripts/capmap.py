"""Generate the README Capability-to-Code Map from CAPMAP markers.

Mark code with paired comments:
    # CAPMAP:F1:start
    ...
    # CAPMAP:F1:end
(`//` comments work too, for TS/JS files.)

Usage:
    python scripts/capmap.py          # rewrite the table in README.md
    python scripts/capmap.py --check  # exit 1 if any claimed ID has no marker
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
BEGIN, END = "<!-- CAPMAP:BEGIN -->", "<!-- CAPMAP:END -->"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
EXTS = {".py", ".ts", ".tsx", ".js", ".sql", ".yaml", ".yml", ".toml", ".sh"}
EXTRA_FILES = ["Dockerfile"]  # files without a matching extension that may carry markers

# ID -> (category, claim, key class/function, notes). Keep in sync with docs/CAPABILITY_MAP_TEMPLATE.md.
# Remove a row if that feature is cut.
ROWS: dict[str, tuple[str, str, str, str]] = {
    "F1": ("Advanced Feature 1", "Agentic RAG with iterative retrieval", "build_research_graph(), search_edgar(), fetch_sections()", "Keyword queries refined over up to N rounds; code-verified quotes"),
    "F2": ("Advanced Feature 2", "Multi-step planning with self-correction", "code_triggers(), check_plan, revise_plan", "Revisions stored with trigger, before, after"),
    "F3": ("Advanced Feature 3", "Long-term memory, cross-session", "DbMemory.recall(), load_memory, AsyncPostgresSaver", "Neon Postgres; deterministic recall, newest wins; survives redeploy"),
    "F4": ("Advanced Feature 4", "HITL approvals", "approval_gate / budget_gate (interrupt), finalize", "Web UI approval card; resumes after restart"),
    "G1": ("Guardrail 1", "Evidence verification", "verify_candidates()", "Exact substring, date window, CIK resolution"),
    "G2": ("Guardrail 2", "Untrusted-content isolation", "wrap_untrusted(), detect_injection()", "Flagged passages excluded; schema-validated outputs"),
    "G3": ("Guardrail 3", "Network allowlist + SEC rate limit", "SecClient", "Only sec.gov hosts; token bucket, timeouts, backoff"),
    "G4": ("Guardrail 4", "Permission scoping", "db roles (ro/writer/log/ckpt), POST /runs/{id}/approval", "Agent role is read-only; approvals need the admin token"),
    "G5": ("Guardrail 5", "Budget and rate limits", "BudgetGuard, rate limiter", "Per-run caps; per-IP limits"),
    "G6": ("Guardrail 6", "Input validation", "validate_question(), validate_company()", "Length, characters, company resolution"),
    "G7": ("Guardrail 7", "Memory write sanitization", "save_correction(), clean_note()", "Structured fields; flagged notes never reach the LLM"),
    "ADV": ("Adversarial Evals", "4 real prompt injection tests", "evals/adversarial/run_attacks.py", "Guardrails off/on traces"),
    "EVAL": ("Evaluation Harness", "Custom harness: quality, memory, ops, cost", "evals/harness.py", "P/R vs gold, agent vs single-shot; memory suite; ops report; cost"),
    "DEPLOY": ("Deployment / Persistence", "Cloud Run + Neon Postgres", "Dockerfile, deploy/deploy.sh", "State survives restarts and redeploys"),
}

MARK = re.compile(r"(?:#|//)\s*CAPMAP:([A-Z0-9]+):(start|end)\b")


def iter_files() -> list[Path]:
    out = []
    for p in ROOT.rglob("*"):
        if any(part in SKIP_DIRS for part in p.parts) or not p.is_file():
            continue
        if p.suffix in EXTS or p.name in EXTRA_FILES:
            if p.resolve() != Path(__file__).resolve():
                out.append(p)
    return sorted(out)


def scan() -> tuple[dict[str, list[str]], list[str]]:
    found: dict[str, list[str]] = defaultdict(list)
    errors: list[str] = []
    for path in iter_files():
        rel = path.relative_to(ROOT).as_posix()
        open_marks: dict[str, int] = {}
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(lines, start=1):
            m = MARK.search(line)
            if not m:
                continue
            cid, kind = m.groups()
            if kind == "start":
                if cid in open_marks:
                    errors.append(f"{rel}:{n} nested start for {cid}")
                open_marks[cid] = n
            else:
                start = open_marks.pop(cid, None)
                if start is None:
                    errors.append(f"{rel}:{n} end without start for {cid}")
                else:
                    found[cid].append(f"{rel} (L{start}-L{n})")
        for cid, n in open_marks.items():
            errors.append(f"{rel}:{n} start without end for {cid}")
    return found, errors


def build_table(found: dict[str, list[str]]) -> str:
    head = (
        "| Category | Claimed Feature / Guardrail / Eval | Source File(s) & Line Numbers | Key Class / Function | Notes / Scope |\n"
        "|---|---|---|---|---|"
    )
    rows = []
    for cid, (cat, claim, key, notes) in ROWS.items():
        locs = "<br>".join(found.get(cid, [])) or "MISSING"
        rows.append(f"| {cat} | {claim} | {locs} | `{key}` | {notes} |")
    return "\n".join([head, *rows])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    found, errors = scan()
    missing = [cid for cid in ROWS if cid not in found]
    unknown = [cid for cid in found if cid not in ROWS]
    for e in errors:
        print(f"marker error: {e}", file=sys.stderr)
    for cid in missing:
        print(f"missing marker for claimed ID: {cid}", file=sys.stderr)
    for cid in unknown:
        print(f"marker for unclaimed ID: {cid} (add it to ROWS or remove it)", file=sys.stderr)

    if args.check:
        text = README.read_text(encoding="utf-8") if README.exists() else ""
        stale = BEGIN in text and build_table(found) not in text
        if stale:
            print("README table is stale, run scripts/capmap.py", file=sys.stderr)
        return 1 if (errors or missing or unknown or stale or BEGIN not in text) else 0

    text = README.read_text(encoding="utf-8") if README.exists() else ""
    block = f"{BEGIN}\n{build_table(found)}\n{END}"
    if BEGIN in text and END in text:
        pre, rest = text.split(BEGIN, 1)
        _, post = rest.split(END, 1)
        text = pre + block + post
    else:
        text = text.rstrip() + "\n\n## Capability-to-Code Map\n\n" + block + "\n"
    README.write_text(text, encoding="utf-8")
    print(f"wrote table with {len(ROWS)} rows, {len(missing)} missing")
    return 0


if __name__ == "__main__":
    sys.exit(main())

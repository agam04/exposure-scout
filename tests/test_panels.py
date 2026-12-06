"""Render the run page panels with realistic data, so a template error fails CI, not the demo."""

from __future__ import annotations

from datetime import UTC, date, datetime

from scout.web.templating import templates

NOW = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)
SQ = {"id": "sq1", "relationship_type": "supplier", "queries": ['"TSMC" foundry'], "hypothesis": "h"}
CTX = {
    "run": {
        "id": "r1",
        "status": "done",
        "mode": "agent",
        "window_start": date(2024, 12, 5),
        "window_end": date(2026, 12, 5),
        "created_at": NOW,
        "updated_at": NOW,
        "error": None,
    },
    "active": False,
    "rounds_by_sq": {
        "sq1": [
            {
                "created_at": NOW,
                "sub_question_id": "sq1",
                "round": 1,
                "query": '"TSMC" foundry',
                "data": {
                    "total_hits": 3,
                    "docs_fetched": ["GSI"],
                    "passages_read": 4,
                    "candidates_found": 2,
                    "kept": [{}],
                    "flagged": [{"passage_id": "a:1", "patterns": ["override_instructions"]}],
                    "drops": [{"reason": "quote_not_in_passage", "company": "X", "counterparty": "TSMC", "quote": "q"}],
                    "decision": "refine",
                    "reason": "variant",
                    "refined_query": '"Taiwan Semiconductor"',
                    "errors": [],
                },
            }
        ]
    },
    "report": {"summary": "1 company disclosed a link.", "target_name": "TSMC"},
    "findings": [
        {
            "id": "f1",
            "exposed_company": "GSI TECHNOLOGY INC",
            "exposed_cik": "0001126741",
            "exposed_status": "resolved",
            "target_role": "supplier",
            "quote": "We use TSMC.",
            "doc_url": "https://www.sec.gov/x",
            "form": "10-K",
            "filing_date": date(2026, 6, 5),
            "filer_name": "GSI",
            "accession": "a",
        }
    ],
    "plan": [SQ],
    "original_plan": [SQ],
    "plan_source": "llm",
    "research": [],
    "tokens": 1234,
    "revisions": [
        {
            "created_at": NOW,
            "revision": 1,
            "trigger": "zero_findings",
            "triggers": [{"type": "zero_findings", "sub_question_id": "sq1", "detail": "none"}],
            "before": [SQ],
            "after": [SQ, {**SQ, "id": "r1s1"}],
            "rationale": "use the legal name",
        }
    ],
    "events": [{"created_at": NOW, "rule": "G2", "action": "passage_excluded", "input_hash": "ab", "detail": {"p": 1}}],
    "memory": {
        "corrections": [
            {
                "id": "c0ffee00-0000-0000-0000-000000000000",
                "counterparty": "ACME",
                "relationship_type": "supplier",
                "verdict": "wrong",
                "created_at": "2026-12-05",
                "suppressed": 1,
            }
        ],
        "reports": [
            {
                "id": "abcdef00-0000-0000-0000-000000000000",
                "created_at": "2026-12-04",
                "status": "draft",
                "n_findings": 2,
            }
        ],
        "watchlist": None,
    },
    "admin": True,
}


def test_panels_render_every_section() -> None:
    html = templates.get_template("_panels.html").render(CTX)
    for needle in (
        "Report",
        "Retrieval",
        "Plan revised",
        "zero_findings",
        "quote_not_in_passage",
        "2026-12-05 12:00 PST",
        "filed 2026-06-05",
        "G2 excluded 1 passage",
        "Taiwan Semiconductor",
        "Used memory",
        "correction c0ffee00",
        "suppressed 1 candidate this run",
        "/findings/f1/correction",
    ):
        assert needle in html, needle


def test_panels_render_empty_run() -> None:
    ctx = {
        **CTX,
        "rounds_by_sq": {},
        "report": None,
        "findings": [],
        "plan": [],
        "original_plan": [],
        "revisions": [],
        "events": [],
        "tokens": None,
        "active": True,
        "memory": {},
        "admin": False,
        "run": {**CTX["run"], "status": "running"},
    }
    html = templates.get_template("_panels.html").render(ctx)
    assert "Researching" in html and 'hx-trigger="every 3s"' in html


def test_approval_card_for_admin_and_for_visitors() -> None:
    run = {**CTX["run"], "status": "awaiting_approval", "pending_gate": "publish", "gate_payload": {"kind": "publish"}}
    ctx = {**CTX, "run": run, "approvals": []}
    html = templates.get_template("_panels.html").render(ctx)
    assert "Approval needed" in html and 'name="exclude" value="f1"' in html and 'value="approve"' in html
    html2 = templates.get_template("_panels.html").render({**ctx, "admin": False})
    assert "Waiting for an admin" in html2 and 'value="approve"' not in html2
    budget = {
        **run,
        "pending_gate": "budget",
        "gate_payload": {"kind": "budget", "estimate": 200000, "cap": 150000, "sub_questions": 4},
    }
    html3 = templates.get_template("_panels.html").render({**ctx, "run": budget})
    assert "200000" in html3 and "Research has not started" in html3

"""Eval scoring: multi-role gold, judged negatives, unjudged findings, undisclosed skipped."""

from evals.harness import score

GOLD = [
    {"company": "GSI Technology", "cik": "0001126741", "relationship": "supplier"},
    {"company": "Intel Corp", "cik": "0000050863", "relationship": ["supplier", "competitor"]},
    {"company": "Kellanova", "cik": "0000055067", "relationship": "none"},
    {"company": "Astera Labs", "cik": "0001736297", "relationship": "supplier"},
]


def f(name: str, cik: str | None, role: str, status: str = "resolved") -> dict[str, object]:
    return {"exposed_company": name, "exposed_cik": cik, "target_role": role, "exposed_status": status}


def test_score_counts_judged_and_unjudged_separately() -> None:
    s = score(
        [
            f("GSI TECHNOLOGY INC", "0001126741", "supplier"),
            f("INTEL CORP", "0000050863", "competitor"),
            f("INTEL CORP", "0000050863", "customer"),  # wrong role for a true company
            f("KELLANOVA", "0000055067", "partner"),  # judged: no relationship
            f("Some New Co", "0000999999", "supplier"),  # not judged yet
            f("Customer A", None, "customer", "undisclosed"),  # nothing to match
        ],
        GOLD,
    )
    assert s is not None
    assert s["true_positives"] == ["1126741", "50863"]
    assert s["judged_wrong"] == ["55067"] and s["unjudged"] == ["999999"]
    assert s["precision"] == round(2 / 3, 3)  # 2 hits / (2 hits + 1 judged wrong)
    assert s["precision_strict"] == round(2 / 4, 3)  # unjudged counts as wrong
    assert s["recall"] == round(2 / 3, 3)  # GSI, Intel of GSI, Intel, Astera
    assert s["relationship_accuracy"] == round(2 / 3, 3)  # supplier ok, competitor ok, customer wrong
    assert s["missed"] == ["1736297"]


def test_no_gold_means_no_score() -> None:
    assert score([f("X", "1", "supplier")], []) is None


def test_empty_output_has_undefined_precision() -> None:
    s = score([], GOLD)
    assert s is not None
    assert s["precision"] is None and s["precision_strict"] is None  # nothing predicted: not "0% correct"
    assert s["recall"] == 0.0

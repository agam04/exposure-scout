"""Pydantic schemas for every LLM output (G2: nothing the model says is used without passing one)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Relationship = Literal["supplier", "customer", "competitor", "partner"]


class Candidate(BaseModel):
    company_name: str = Field(
        max_length=200, description="The exposed company: normally the filer of the document, as named in it."
    )
    counterparty_name: str = Field(
        max_length=200,
        description="The company the passage names as the other side, e.g. 'TSMC'. Use the exact name used "
        "in the passage. For anonymous parties like 'Customer A', copy that label.",
    )
    relationship_type: Relationship = Field(
        description=("What the counterparty is to the exposed company: supplier, customer, competitor or partner.")
    )
    quote: str = Field(
        min_length=20,
        max_length=1200,
        description=("One or two sentences copied character for character from the passage. No edits, no ellipses."),
    )
    passage_id: str = Field(max_length=80, description="The id attribute of the passage the quote comes from.")
    undisclosed: bool = Field(
        default=False, description="True when the counterparty is not named (e.g. 'Customer A', 'a foundry')."
    )


class Extraction(BaseModel):
    candidates: list[Candidate] = Field(default_factory=list, max_length=20)


class Grade(BaseModel):
    decision: Literal["enough", "refine", "give_up"] = Field(
        description="enough: the verified findings answer this sub-question. refine: a better keyword query "
        "would likely find more. give_up: further searching is unlikely to help."
    )
    reason: str = Field(max_length=400)
    refined_query: str | None = Field(
        default=None,
        max_length=120,
        description="Only for refine: a new EDGAR full-text search query. Keywords and quoted phrases only.",
    )


class SubQuestion(BaseModel):
    id: str = Field(max_length=8, description="Short id like 'sq1'.")
    relationship_type: Relationship = Field(description="What the target would be to the exposed companies.")
    queries: list[str] = Field(min_length=1, max_length=3, description="EDGAR full-text keyword queries.")
    hypothesis: str = Field(max_length=300)
    expected_evidence: str = Field(max_length=300)


class Plan(BaseModel):
    sub_questions: list[SubQuestion] = Field(min_length=1, max_length=6)


class Judge(BaseModel):
    revise: bool = Field(description="True if the remaining plan should change given the evidence so far.")
    reason: str = Field(max_length=400)


class Revision(BaseModel):
    rationale: str = Field(max_length=600, description="Why the plan changes, tied to the trigger.")
    sub_questions: list[SubQuestion] = Field(
        min_length=1, max_length=4, description="The sub-questions to research next (new or rewritten)."
    )

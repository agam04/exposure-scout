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
        description=(
            "What the counterparty is to the exposed company: supplier, customer, competitor or partner."
        )
    )
    quote: str = Field(
        min_length=20,
        max_length=1200,
        description=(
            "One or two sentences copied character for character from the passage. No edits, no ellipses."
        ),
    )
    passage_id: str = Field(
        max_length=80, description="The id attribute of the passage the quote comes from."
    )
    undisclosed: bool = Field(
        default=False, description="True when the counterparty is not named (e.g. 'Customer A', 'a foundry')."
    )


class Extraction(BaseModel):
    candidates: list[Candidate] = Field(default_factory=list, max_length=20)

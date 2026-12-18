"""Pydantic schemas for RFQ extraction and required JSON output."""

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class MatchMethod(str, Enum):
    """Supported product matching methods."""

    RIDGELINE_PART_NUMBER = "ridgeline_part_number"
    CROSS_REFERENCE = "cross_reference"
    DESCRIPTION = "description"
    LLM = "llm"


class RFQLine(BaseModel):
    """A single output line for an RFQ."""

    model_config = ConfigDict(extra="forbid")

    line: int = Field(ge=1)
    as_written: str = Field(min_length=1)
    quantity: Optional[float] = None
    unit: Optional[str] = None
    ridgeline_part_number: Optional[str] = None
    match_method: Optional[MatchMethod] = None
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    needs_review: bool
    flags: list[str]
    note: Optional[str] = None


class RFQDraft(BaseModel):
    """Required top-level JSON output for one RFQ."""

    model_config = ConfigDict(extra="forbid")

    rfq_id: str = Field(min_length=1)
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    lines: list[RFQLine] = Field(min_length=1)
    non_item_rows: list[str] = Field(default_factory=list)

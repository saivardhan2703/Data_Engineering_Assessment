"""Pydantic models for the required RFQ output JSON format."""

from typing import List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, model_validator


Number = Union[StrictInt, float]
MatchMethod = Literal["ridgeline_part_number", "cross_reference", "description", "llm"]


class RFQLine(BaseModel):
    """A single RFQ line in the required output format."""

    model_config = ConfigDict(extra="forbid", strict=True)

    line: StrictInt = Field(gt=0)
    as_written: StrictStr = Field(min_length=1)
    quantity: Optional[Number] = None
    unit: Optional[StrictStr] = None
    ridgeline_part_number: Optional[StrictStr] = None
    match_method: Optional[MatchMethod] = None
    confidence: Optional[Number] = Field(default=None, ge=0, le=1)
    needs_review: StrictBool
    flags: List[StrictStr]
    note: Optional[StrictStr] = None

    @model_validator(mode="after")
    def validate_stub_review(self):
        if "stub" in self.flags:
            if not self.needs_review:
                raise ValueError("stub lines must set needs_review to true")
            if self.note is None or not self.note.strip():
                raise ValueError("stub lines must provide a non-empty note")
        return self


class RFQDraft(BaseModel):
    """The top-level required RFQ output document."""

    model_config = ConfigDict(extra="forbid", strict=True)

    rfq_id: StrictStr = Field(min_length=1)
    customer_id: Optional[StrictStr] = None
    lines: List[RFQLine] = Field(min_length=1)
    customer_name: Optional[StrictStr] = None
    non_item_rows: List[StrictStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_line_sequence(self):
        expected = list(range(1, len(self.lines) + 1))
        actual = [item.line for item in self.lines]
        if actual != expected:
            raise ValueError("lines must be numbered sequentially starting at 1")
        return self

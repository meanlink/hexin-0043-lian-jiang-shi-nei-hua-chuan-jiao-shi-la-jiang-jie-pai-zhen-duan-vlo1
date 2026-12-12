from typing import Annotated

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StringConstraints, model_validator

Ref = Annotated[str, Field(min_length=3, max_length=28, pattern=r"^[A-Z0-9]+(?:-[A-Z0-9]+)*$")]
Code = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=160)]


class SessionIn(BaseModel):
    """Create a lesson session up front (registration also creates it lazily)."""

    model_config = ConfigDict(populate_by_name=True)

    code: Code = Field(validation_alias=AliasChoices("code", "session_code", "lesson_code"))
    groups: list[Ref] = Field(
        default_factory=list,
        validation_alias=AliasChoices("groups", "crew_codes", "group_codes", "crews"),
    )


class SegmentIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    reference: Ref = Field(validation_alias=AliasChoices("reference", "segment_reference"))
    crew_code: Ref = Field(validation_alias=AliasChoices("crew_code", "group_code", "group"))
    sample_count: int = Field(ge=12, le=80)
    # Optional session registration: this segment is piece `piece_index` of run
    # `run_no`, which has `piece_count` pieces in total.
    session_code: Code | None = Field(
        default=None,
        validation_alias=AliasChoices("session_code", "lesson_code", "class_code", "lesson"),
    )
    run_no: int | None = Field(
        default=None, ge=1, le=999,
        validation_alias=AliasChoices("run_no", "lap_no", "run", "set_no"),
    )
    piece_count: int | None = Field(
        default=None, ge=1, le=12,
        validation_alias=AliasChoices("piece_count", "total_pieces", "piece_total", "pieces", "segment_count"),
    )
    piece_index: int | None = Field(
        default=None, ge=1, le=12,
        validation_alias=AliasChoices(
            "piece_index", "piece_no", "piece_order", "segment_index", "sequence", "piece"),
    )

    @model_validator(mode="after")
    def session_shape(self):
        given = (self.session_code, self.run_no, self.piece_count, self.piece_index)
        if all(value is None for value in given):
            return self
        if any(value is None for value in given):
            raise ValueError("session_code, run_no, piece_count and piece_index must be given together")
        if self.piece_index > self.piece_count:
            raise ValueError("piece_index cannot exceed piece_count")
        return self


class PieceIn(BaseModel):
    """A piece registered through the session sub-resource instead of /segments."""

    model_config = ConfigDict(populate_by_name=True)

    reference: Ref
    sample_count: int = Field(ge=12, le=80)
    piece_count: int = Field(
        ge=1, le=12,
        validation_alias=AliasChoices("piece_count", "total_pieces", "piece_total", "pieces", "segment_count"),
    )
    piece_index: int = Field(
        ge=1, le=12,
        validation_alias=AliasChoices("piece_index", "piece_no", "piece_order", "segment_index", "sequence", "piece"),
    )

    @model_validator(mode="after")
    def piece_in_range(self):
        if self.piece_index > self.piece_count:
            raise ValueError("piece_index cannot exceed piece_count")
        return self


class SampleIn(BaseModel):
    tick: int = Field(ge=0, le=79)
    load_value: int = Field(ge=0, le=120)
    slide_value: int = Field(ge=0, le=100)


class TicksIn(BaseModel):
    samples: list[SampleIn] = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def distinct_ticks(self):
        if len({row.tick for row in self.samples}) != len(self.samples):
            raise ValueError("Tick offsets must be unique within the batch")
        return self


class CardIn(BaseModel):
    start_tick: int = Field(ge=0, le=79)
    coach_ref: Ref


class AcceptIn(BaseModel):
    note: Note

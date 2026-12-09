"""Signal contracts for opt-in skill distillation."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from dagent.schemas.results import LoopStatus, RunStateKind


class _DistillationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SkillDistillationPolicy(_DistillationModel):
    """Cheap candidate selection; the distiller still assesses reusable value."""

    allowed_statuses: tuple[LoopStatus, ...] = ("completed",)
    allowed_run_kinds: tuple[RunStateKind, ...] = ("tool", "dynamic_dag")
    skip_if_skill_saved: bool = True
    on_explicit_feedback: bool = True
    on_explicit_evidence: bool = True
    on_user_steer: bool = True
    on_reviewer_feedback: bool = True
    on_tool_recovery: bool = True
    on_validation_retry: bool = True
    on_multi_run_batch: bool = True
    min_batch_runs: int = Field(default=2, ge=2, strict=True)
    min_capability_calls: int | None = Field(default=6, ge=1, strict=True)
    min_model_turns: int = Field(default=4, ge=1, strict=True)
    min_distinct_capabilities: int = Field(default=2, ge=1, strict=True)
    require_file_mutation_for_exploration: bool = False
    on_file_mutation: bool = False


SignalKind = Literal[
    "explicit_feedback", "explicit_evidence", "user_steer", "reviewer_feedback",
    "tool_recovery", "validation_retry", "multi_step_exploration", "file_mutation", "multi_run_batch",
]


class SkillDistillationSignal(_DistillationModel):
    kind: SignalKind
    run_ids: tuple[str, ...]
    detail: str = ""


class SkillDistillationAssessment(_DistillationModel):
    should_distill: bool
    eligible_run_ids: tuple[str, ...] = ()
    signals: tuple[SkillDistillationSignal, ...] = ()
    skipped_run_ids: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()

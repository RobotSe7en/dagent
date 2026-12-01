"""Context-window, compaction, and normalized-result policies."""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator


from dagent.schemas.content import ContentReference
from dagent.schemas.images import ImageBudgetAssessment


DEFAULT_CONTEXT_WINDOW_TOKENS = 131072


ReasoningReplayMode: TypeAlias = Literal["none", "active_run", "all_runs"]
ReasoningEffort: TypeAlias = Literal[
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
]


class ContextPolicy(BaseModel):
    """Immutable policy for model-context assembly."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reasoning_replay: ReasoningReplayMode = "active_run"
    compaction_trigger_ratio: float = Field(default=0.8, gt=0, le=1)
    compaction_retain_ratio: float = Field(default=0.16, gt=0, lt=1)
    summary_max_tokens: int = Field(default=8192, ge=64)
    compaction_reasoning_effort: ReasoningEffort = "low"
    max_tool_result_tokens: int = Field(default=2048, ge=64)
    max_total_tool_result_tokens: int = Field(
        default=16384,
        ge=64,
        description=(
            "Deprecated since 0.9.18; retained for saved policies and ignored. "
            "Overall context pressure determines when history is summarized."
        ),
        json_schema_extra={"deprecated": True},
    )
    token_safety_margin: float = Field(default=0.15, ge=0, le=1)
    compaction_strategy: Literal["legacy", "chunked", "cache_aware"] = "legacy"
    allow_reference_fallback: bool = False
    compaction_timeout_seconds: float | None = Field(default=None, gt=0)

    @model_serializer(mode="wrap")
    def serialize_strategy(self, serializer):
        payload = serializer(self)
        # Omitted new options must preserve released checkpoint fingerprints.
        for name, default in (("compaction_strategy", "legacy"),
                              ("allow_reference_fallback", False),
                              ("compaction_timeout_seconds", None)):
            if getattr(self, name) == default:
                payload.pop(name, None)
        return payload

    @model_validator(mode="after")
    def validate_compaction_ratios(self) -> "ContextPolicy":
        if self.compaction_retain_ratio >= self.compaction_trigger_ratio:
            raise ValueError(
                "compaction_retain_ratio must be smaller than "
                "compaction_trigger_ratio."
            )
        return self


class ResultStoragePolicy(BaseModel):
    """Run-workspace storage policy for large capability results."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_inline_bytes: int = Field(default=256 * 1024, ge=1024)
    max_shell_output_bytes: int = Field(default=64 * 1024 * 1024, ge=1024)


class ContextUsage(BaseModel):
    """Observable token estimate and reductions for one model request."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    context_window_tokens: int = Field(ge=1)
    max_output_tokens: int | None = Field(default=None, ge=1)
    input_budget_tokens: int = Field(ge=1)
    compaction_trigger_tokens: int = Field(ge=1)
    compaction_retain_tokens: int = Field(ge=1)
    estimated_input_tokens: int = Field(ge=0)
    image_count: int = Field(default=0, ge=0)
    image_pipeline_upgraded: bool = False
    estimated_image_tokens: int = Field(default=0, ge=0)
    system_tokens: int = Field(default=0, ge=0)
    schema_tokens: int = Field(default=0, ge=0)
    summary_tokens: int = Field(default=0, ge=0)
    history_tokens: int = Field(default=0, ge=0)
    tool_result_tokens: int = Field(default=0, ge=0)
    included_items: int = Field(default=0, ge=0)
    compacted_items: int = Field(default=0, ge=0)
    truncated_tool_results: int = Field(default=0, ge=0)
    tool_result_metadata_tokens: int = Field(default=0, ge=0)
    tool_result_body_tokens: int = Field(default=0, ge=0)
    source_truncated_tool_results: int = Field(default=0, ge=0)
    unrecoverable_tool_results: int = Field(default=0, ge=0)
    estimator: Literal["heuristic", "custom", "vllm"] = "heuristic"
    server_max_model_len: int | None = Field(default=None, ge=1)
    model_context_window_tokens: int | None = Field(default=None, ge=1)
    configured_context_limit: int | None = Field(default=None, ge=1)
    context_window_source: Literal["configured", "server", "model", "fallback"] | None = None
    reasoning_replay_mode: ReasoningReplayMode = "active_run"
    # These are context-projection statistics, not final HTTP serialization counts.
    replayed_reasoning_items: int = Field(default=0, ge=0)
    replayed_reasoning_tokens: int = Field(default=0, ge=0)
    omitted_reasoning_items: int = Field(default=0, ge=0)
    omitted_reasoning_tokens: int = Field(default=0, ge=0)
    compacted_active_run_items: int = Field(default=0, ge=0)
    compaction_method: Literal["none", "model", "deterministic_fallback", "reference_fallback"] = "none"
    compaction_reason: str | None = None
    count_precision: Literal["rendered", "tokenized_estimate", "estimated", "exact"] | None = None
    request_fingerprint: str | None = None
    prefix_break_reason: Literal["compaction", "emergency_result_reference", "image_pipeline_upgrade"] | None = None

    @model_serializer(mode="wrap")
    def serialize_budget_details(self, serializer):
        payload = serializer(self)
        if not self.image_pipeline_upgraded:
            payload.pop("image_pipeline_upgraded", None)
        if not self.image_count:
            payload.pop("image_count", None)
            payload.pop("estimated_image_tokens", None)
        for name in ("count_precision", "request_fingerprint", "prefix_break_reason"):
            if getattr(self, name) is None:
                payload.pop(name, None)
        return payload


class ModelTokenUsage(BaseModel):
    """Provider-reported token usage when an endpoint supplies it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    cached_input_tokens: int | None = Field(default=None, ge=0)

    @model_serializer(mode="wrap")
    def serialize_cache_usage(self, serializer):
        payload = serializer(self)
        # Preserve released usage records unless cache statistics are known.
        if self.cached_input_tokens is None:
            payload.pop("cached_input_tokens", None)
        return payload

    @model_validator(mode="after")
    def validate_total(self) -> "ModelTokenUsage":
        minimum = (self.input_tokens or 0) + (self.output_tokens or 0)
        if self.total_tokens is not None and self.total_tokens < minimum:
            raise ValueError("total_tokens cannot be less than input_tokens + output_tokens.")
        return self


ReasoningOmissionReason: TypeAlias = Literal[
    "policy_none", "outside_active_run", "context_budget", "explicit_omit",
    "auto_unsupported", "request_override", "no_reasoning_available",
]


class RequestReasoning(BaseModel):
    """Text reasoning carried by a serialized request, not server-side usage."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    resolved_field: Literal["reasoning", "reasoning_content", "omit"]
    serialized_fields: tuple[Literal["reasoning", "reasoning_content", "omit"], ...]
    serialized_items: int = Field(ge=0)
    serialized_characters: int = Field(ge=0)
    omission_reasons: tuple[ReasoningOmissionReason, ...] = ()


class ModelCallAttempt(BaseModel):
    """One model request attempt, including failures before a response exists."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    attempt: int = Field(ge=1)
    elapsed_seconds: float = Field(ge=0)
    exception_type: str | None = None
    http_status: int | None = None
    retry_delay_seconds: float | None = Field(default=None, ge=0)


class ModelCallMetadata(BaseModel):
    """Resolved protocol and reasoning controls for one provider call."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    protocol: Literal["chat_completions", "responses"]
    request_purpose: Literal["generation", "compaction"] = "generation"
    requested_reasoning_effort: str | None = None
    effective_reasoning_effort: str | None = None
    requested_max_output_tokens: int | None = Field(default=None, ge=1)
    effective_max_output_tokens: int | None = Field(default=None, ge=1)
    output_limit_field: Literal[
        "max_tokens",
        "max_completion_tokens",
        "max_output_tokens",
    ] | None = None
    ignored_parameters: tuple[str, ...] = ()
    fallback_reason: str | None = None
    # None means unobserved (including old persisted records), never zero sent.
    request_reasoning: RequestReasoning | None = None
    # Actual server values. None means unknown, never inferred success.
    finish_reason: str | None = None
    response_status: str | None = None
    attempts: tuple[ModelCallAttempt, ...] = ()
    request_images: ContentReference | None = None
    image_budget: ImageBudgetAssessment | None = None

    @model_serializer(mode="wrap")
    def serialize_image_evidence(self, serializer):
        payload = serializer(self)
        for name in ("request_images", "image_budget"):
            if getattr(self, name) is None:
                payload.pop(name, None)
        return payload


class ContextWindowExceeded(RuntimeError):
    """Raised before provider invocation when mandatory input cannot fit."""

    def __init__(self, message: str, *, usage: ContextUsage) -> None:
        self.usage = usage
        # Populated by Runner only when a complete failed run has been saved.
        self.result = None
        super().__init__(message)


__all__ = [
    "ContextPolicy",
    "ContextUsage",
    "ContextWindowExceeded",
    "ModelCallMetadata",
    "ModelCallAttempt",
    "ModelTokenUsage",
    "ReasoningEffort",
    "ReasoningReplayMode",
    "RequestReasoning",
    "ResultStoragePolicy",
]

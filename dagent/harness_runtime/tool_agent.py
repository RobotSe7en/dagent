"""Bounded tool-using agent loop."""

from __future__ import annotations

from dagent.harness_runtime.images import source_images, merge_image_references
from dagent.capabilities.images import ImageInputError
from dagent.harness_runtime.context import compaction_source

import asyncio
from threading import Event as ThreadEvent, get_ident

from dagent.harness_runtime.conversation_changes import (
    ResponseRecorder, current_changes, publish_state, flush_resources,
    observe_tool, tool_observations,
)
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Sequence
from uuid import uuid4

from dagent.harness_runtime.stream_delivery import PersistenceDeliveryError
from dagent.capabilities.toolsets import CapabilityToolAdapter
from dagent.capabilities.providers import check_tool_boundary_for_review
from dagent.schemas.conversation import conversation_with_images
from dagent.capabilities.workspace import current_workspace_root
from dagent.capabilities.execution_context import parallel_dispatch, validate_concurrency
from dagent.harness_runtime.dag_builder import (
    MAX_EXECUTION_CONTEXT_CHARS,
    context_excerpt,
)
from dagent.harness_runtime.capability_executor import (
    CapabilityExecutionCallbacks,
    CapabilityExecutionContext,
    CapabilityExecutor,
)
from dagent.harness_runtime.capability_scope import (
    CapabilityScope,
    DEFAULT_CAPABILITY_SCOPE,
    capability_scope_from_state,
    capability_scope_to_state,
)
from dagent.harness_runtime.execution_usage import record_model_turn
from dagent.harness_runtime.model_observation import ContextObserver, provider_events
from dagent.harness_runtime.runtime_events import (
    LoopEventHandler,
    ResponseStreamContext,
    TokenHandler,
    response_token_stream,
)
from dagent.harness_runtime.steering import (
    QueuedSteer,
    current_run_steering_control,
)
from dagent.harness_runtime.llm_retry import (
    DEFAULT_LLM_RETRY_POLICY,
    LLMRetryPolicy,
    LLMRetrySleep,
    run_with_llm_retries,
)
from dagent.review import CapabilityReviewDecision, ReviewDecision, ReviewLevel, _append_reviewer_feedback, _review_policy
from dagent.profiles import AgentProfile
from dagent.providers import ChatProvider, ChatResponse, ToolCall
from dagent.providers.base import normalize_chat_response
from dagent.providers.openai_compatible import (
    ProviderCapabilityError, ProviderReprepareRequired, ProviderRequestError, ProviderResponseError,
)
from dagent.providers.model_io import (
    ModelRequest,
    ModelResponse,
    chat_response_from_model,
    complete_model,
    stream_model,
)
from dagent.schemas import (
    AssistantMessage,
    Boundary,
    LoopOutcome,
    PendingReview,
    CapabilityDefinition,
    CapabilityInvocation,
    CapabilityResult,
    ContentReference,
    ContextPolicy,
    ContextSummary,
    ContextUsage,
    ConversationItem,
    ConversationState,
    ResultStoragePolicy,
    RunState,
    RunTrace,
    RunTraceError,
    RunTraceNode,
    ToolCallItem,
    ToolResultMessage,
    UserMessage,
)
from dagent.state import PromptBuilder, PromptRequest
from dagent.state.prompt_builder import PromptSkill
from dagent.harness_runtime.context import ContextAssembler, PreparedModelContext
from dagent.harness_runtime.result_storage import normalize_capability_result_async, ResultStore, ResultStorageError
from dagent.harness_runtime.result_projection import ResultBudgetExceeded, read_file_available
from dagent.schemas.retention import ResultRetention
from dagent.schemas.context import ContextWindowExceeded
from dagent.schemas.conversation import (
    StoredContent,
    ToolResultStatus,
    inline_content,
    stored_content_text,
)
from dagent.schemas.common import validate_runtime_directory
from dagent.schemas.results import PendingCapabilityReviewItem, _PendingToolBatch, _PendingToolCall
from dagent.schemas.conversation_changes import ConversationToolObservation
from dagent.harness_runtime.user_interactions import invocation_interactions
from dagent.user_interactions import UserInteractionFatalError


@dataclass
class _ToolLoopState:
    conversation: ConversationState
    error: RunTraceError | None = None
    checkpoint_eligible: bool = True


@dataclass(frozen=True)
class _CompletedToolCall:
    message: ToolResultMessage
    observations: tuple[ConversationToolObservation, ...]


class ToolResultStorageFailure(RuntimeError):
    """Carry the stopped loop snapshot to the public Runner boundary."""

    def __init__(self, cause: ResultStorageError, outcome: LoopOutcome) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.outcome = outcome


class ToolContextFailure(RuntimeError):
    """Carry a context failure and the latest complete loop state to Runner."""

    def __init__(self, cause: Exception, outcome: LoopOutcome) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.outcome = outcome


def _record_storage_failure(
    trace: RunTrace | None, invocation: CapabilityInvocation, error: ResultStorageError,
) -> None:
    if trace is None:
        return
    node = _find_capability_node(trace.root, invocation.invocation_id)
    if node is None:
        node = RunTraceNode.capability_call(
            parent_id=trace.root.id,
            invocation=invocation,
            result=error.audit_result,
        )
        trace.root.children.append(node)
    else:
        assert node.capability_execution is not None
        node.capability_execution.result = error.audit_result
    node.status = "failed"
    node.ended_at = datetime.now(timezone.utc)
    node.error = RunTraceError(message=str(error), code="ResultStorageError")
    trace.root.status = "failed"
    trace.root.error = node.error.model_copy()
    trace.root.ended_at = datetime.now(timezone.utc)


MAX_TOOL_RESULT_CONTEXT_CHARS = 4000
_STEER_SKIPPED_TOOL_CONTENT = (
    "[TOOL_SKIPPED] Not executed because the user steered the active run before "
    "this tool call started. Reconsider the call against the latest user guidance."
)
_STEER_STEP_LIMIT_FAILURE_DIAGNOSTIC = (
    "The task could not apply a user steering update because the maximum model "
    "steps were exhausted. The preceding assistant response was discarded."
)


SkillPromptResolver = Callable[[tuple[str, ...] | None], Sequence[PromptSkill]]


_RETRYABLE_RESPONSE_ERRORS = frozenset({
    "empty_response", "reasoning_only_response", "max_output_tokens",
    "missing_finish_reason", "missing_terminal_response", "invalid_tool_call",
})


def _can_retry_response(error: RunTraceError, response: ChatResponse) -> bool:
    if response.refusal.strip():
        return False
    return error.code in _RETRYABLE_RESPONSE_ERRORS or (
        error.code == "model_response_failed" and response.status == "incomplete"
    )


def _response_recovery_hint(error: RunTraceError) -> str:
    correction = (
        "Shorten the output or split the work into smaller tool calls."
        if error.code == "max_output_tokens" else
        "Return a complete response with final content or valid tool calls with unique ids."
    )
    return f"Runtime response recovery ({error.code}). {correction}"


class ToolAgent:
    """Profile-backed tool agent facade used by the runtime."""

    def __init__(
        self,
        *,
        loop: "ToolAgentLoop",
        profile: AgentProfile,
        prompt_builder: PromptBuilder | None = None,
        max_steps: int = 888,
        extra_system_prompt: str | None = None,
        skill_prompt_resolver: SkillPromptResolver | None = None,
        context_policy: ContextPolicy | None = None,
        result_storage_policy: ResultStoragePolicy | None = None,
        context_assembler: ContextAssembler | None = None,
        prompt_context: str = "",
        context_observability: bool = False,
        response_retries: int = 0,
        max_tool_concurrency: int = 1,
    ) -> None:
        self.context_observability = context_observability
        loop.context_observability = context_observability
        self.loop = loop
        self.profile = profile
        self.prompt_builder = prompt_builder or PromptBuilder()
        self.max_steps = max_steps
        self.response_retries = response_retries
        self.max_tool_concurrency = validate_concurrency(max_tool_concurrency)
        self.extra_system_prompt = extra_system_prompt
        self.skill_prompt_resolver = skill_prompt_resolver
        self.context_policy = context_policy or ContextPolicy()
        self.result_storage_policy = result_storage_policy or ResultStoragePolicy()
        self.context_assembler = context_assembler or ContextAssembler(
            context_window_tokens=getattr(
                loop.provider,
                "configured_context_window_tokens",
                getattr(loop.provider, "context_window_tokens", None),
            ),
            max_output_tokens=getattr(loop.provider, "max_output_tokens", None),
            server_max_model_len=getattr(loop.provider, "server_max_model_len", None),
            model_context_window_tokens=getattr(
                loop.provider, "model_context_window_tokens", None,
            ),
            request_token_counter=getattr(loop.provider, "count_tokens", None),
            image_model_policy=getattr(loop.provider, "image_policy", None),
            image_token_estimator=getattr(loop.provider, "estimate_image_tokens", None),
            request_reasoning_field=getattr(
                loop.provider,
                "context_reasoning_field",
                None,
            ),
            request_preparer=getattr(loop.provider, "prepare_call", None),
            prepared_token_counter=getattr(loop.provider, "count_prepared", None),
        )
        self.prompt_context = prompt_context
        self.tools = self.loop.available_capabilities()
        self.system_message = self._build_system_message(DEFAULT_CAPABILITY_SCOPE)
        self.conversation = ConversationState()
        self.trace: RunTrace | None = None

    def _build_system_message(
        self,
        capability_scope: CapabilityScope,
        *,
        workspace_path: str | Path | None = None,
    ) -> dict[str, str]:
        skills = (
            []
            if self.skill_prompt_resolver is None
            else list(self.skill_prompt_resolver(capability_scope.skills))
        )
        return self.prompt_builder.build_system_message(
            PromptRequest(
                profile=self.profile,
                task_content="",
                skills=skills,
                available_capability_ids=tuple(d.id for d in self.loop.available_capabilities(capability_scope.capability_ids)),
                context=self.prompt_context,
                extra_system_prompt=self.extra_system_prompt,
                workspace_path=workspace_path,
                context_management=self.context_policy.compaction_strategy != "legacy",
            )
        )

    async def run(
        self,
        message: str,
        *,
        run_id: str | None = None,
        review_level: ReviewLevel | None = "fast",
        capability_context: CapabilityExecutionContext | None = None,
        capability_scope: CapabilityScope = DEFAULT_CAPABILITY_SCOPE,
        on_token: TokenHandler | None = None,
        on_event: LoopEventHandler | None = None,
        persistent: bool = False,
    ) -> LoopOutcome:
        """Run one user turn from a new conversation."""
        boundary = Boundary(allowed_paths=["."])
        return await self.run_conversation(
            ConversationState(items=(UserMessage(content=message, run_id=run_id),)),
            run_id=run_id,
            review_level=review_level,
            capability_context=capability_context,
            capability_scope=capability_scope,
            boundary=boundary,
            on_token=on_token,
            on_event=on_event,
            persistent=persistent,
        )

    async def run_conversation(
        self,
        conversation: ConversationState,
        *,
        run_id: str | None = None,
        review_level: ReviewLevel | None = "fast",
        capability_scope: CapabilityScope = DEFAULT_CAPABILITY_SCOPE,
        boundary: Boundary | None = None,
        capability_context: CapabilityExecutionContext | None = None,
        on_token: TokenHandler | None = None,
        on_event: LoopEventHandler | None = None,
        persistent: bool = False,
    ) -> LoopOutcome:
        """Run a provider-neutral conversation state."""
        self.conversation = conversation
        return await self._continue_conversation(
            conversation,
            run_id=run_id,
            review_level=review_level,
            boundary=boundary or Boundary(allowed_paths=["."]),
            capability_scope=capability_scope,
            capability_context=capability_context,
            on_token=on_token,
            on_event=on_event,
            persistent=persistent,
        )

    async def resume_review(
        self,
        state: RunState,
        *,
        approved: bool | None = None,
        capability_decisions: tuple[CapabilityReviewDecision, ...] = (),
        feedback: str | None = None,
        capability_context: CapabilityExecutionContext | None = None,
        on_token: TokenHandler | None = None,
        on_event: LoopEventHandler | None = None,
        persistent: bool = False,
    ) -> LoopOutcome | None:
        """Apply a complete review decision and drain the saved tool round first."""
        pending = state.pending_review
        if pending is None or pending.kind != "capability_review" or state.pending_tool_batch is None:
            return None
        scope = capability_scope_from_state(state.capability_scope)
        for item in state.pending_tool_batch.calls:
            if item.invocation is None:
                continue
            definition = self.loop.tool_adapter.ensure_allowed(
                item.invocation.capability_id, enabled_toolsets=self.loop.enabled_toolsets,
                capability_ids=scope.capability_ids,
            )
            if item.call.name != self.loop.tool_adapter.function_name(definition):
                raise ValueError("Pending capability review tool name does not match its invocation.")
        decision = ReviewDecision(
            review_id=pending.review_id, approved=approved,
            capability_decisions=capability_decisions, feedback=feedback,
        )
        decisions = decision.decisions_for(pending)
        restored = state.model_copy(deep=True)
        batch = restored.pending_tool_batch
        assert batch is not None
        expected = tuple(item.review for item in batch.calls[batch.next_index:]
                         if item.review is not None and item.approved is None)
        if pending.capability_items != expected:
            raise ValueError("Pending capability review does not match its invocation batch.")
        for item in batch.calls[batch.next_index:]:
            if item.call.id in decisions:
                item.approved = decisions[item.call.id]
                item.feedback = feedback
        conversation = restored.model_thread or restored.conversation
        if conversation is None:
            raise ValueError("Tool review checkpoint has no model thread.")
        scope = capability_scope_from_state(restored.capability_scope)
        return await self._continue_conversation(
            conversation, run_id=restored.run_id, review_level=restored.review_level,
            boundary=batch.boundary, capability_scope=scope,
            capability_context=replace(
                capability_context or CapabilityExecutionContext(task_id=restored.run_id),
                task_id=restored.run_id, workspace_path=restored.workspace_path,
                skills=scope.skills, extra_system_prompt=self.extra_system_prompt,
            ),
            on_token=on_token, on_event=on_event, resume_state=restored,
            persistent=persistent,
        )

    async def _continue_conversation(
        self,
        conversation: ConversationState,
        *,
        run_id: str | None = None,
        review_level: ReviewLevel | None,
        boundary: Boundary,
        capability_scope: CapabilityScope = DEFAULT_CAPABILITY_SCOPE,
        capability_context: CapabilityExecutionContext | None = None,
        on_token: TokenHandler | None = None,
        on_event: LoopEventHandler | None = None,
        resume_state: RunState | None = None,
        persistent: bool = False,
    ) -> LoopOutcome:
        """Resume a tool-agent conversation from typed state."""
        if capability_context is not None:
            capability_context = replace(
                capability_context,
                extra_system_prompt=self.extra_system_prompt,
            )
        system_message = self._build_system_message(
            capability_scope,
            workspace_path=(
                capability_context.workspace_path
                if capability_context is not None
                and capability_context.workspace_path is not None
                else current_workspace_root(
                    self.loop.capability_executor.workspace_root
                )
            ),
        )
        failure: ToolResultStorageFailure | ToolContextFailure | None = None
        try:
            outcome = await self.loop.run(
                conversation,
                run_id=run_id,
                boundary=boundary,
                max_steps=self.max_steps,
                response_retries=self.response_retries,
                max_tool_concurrency=self.max_tool_concurrency,
                system_message=system_message,
                context_policy=self.context_policy,
                result_storage_policy=self.result_storage_policy,
                context_assembler=self.context_assembler,
                resume_state=resume_state,
                review_level=review_level,
                capability_ids=capability_scope.capability_ids,
                capability_scope=capability_scope,
                capability_context=capability_context,
                skills=capability_scope.skills,
                on_token=on_token,
                on_event=on_event,
                persistent=persistent,
            )
        except (ToolResultStorageFailure, ToolContextFailure) as exc:
            failure = exc
            outcome = exc.outcome

        if review_level is not None:
            outcome = outcome.model_copy(
                update={
                    "state": outcome.state.model_copy(
                        update={"review_level": review_level}
                    )
                }
            )
        self.conversation = outcome.state.model_thread or conversation
        self.trace = outcome.state.trace
        if failure is not None:
            failure.outcome = outcome
            raise failure
        return outcome

    def reviewable_tool_names(self, capability_scope: CapabilityScope = DEFAULT_CAPABILITY_SCOPE) -> set[str]:
        return self.loop.reviewable_tool_names(capability_scope.capability_ids)


class ToolAgentLoop:
    """Runs one bounded tool-using agent loop."""

    def __init__(
        self,
        *,
        provider: ChatProvider,
        capability_executor: CapabilityExecutor,
        tool_adapter: CapabilityToolAdapter,
        runtime_directory: str,
        enabled_toolsets: Sequence[str] = ("builtin",),
        _llm_retry_policy: LLMRetryPolicy = DEFAULT_LLM_RETRY_POLICY,
        _llm_retry_sleep: LLMRetrySleep = asyncio.sleep,
    ) -> None:
        self.context_observability = False
        self.provider = provider
        self.capability_executor = capability_executor
        self.tool_adapter = tool_adapter
        self.runtime_directory = validate_runtime_directory(runtime_directory)
        self.enabled_toolsets = tuple(enabled_toolsets)
        self.llm_retry_policy = _llm_retry_policy
        self.llm_retry_sleep = _llm_retry_sleep

    def available_capabilities(
        self,
        capability_ids: Sequence[str] | None = None,
    ) -> list[CapabilityDefinition]:
        return self.tool_adapter.capabilities(
            self.enabled_toolsets,
            capability_ids=capability_ids,
        )

    def reviewable_tool_names(self, capability_ids: Sequence[str] | None = None) -> set[str]:
        return self.tool_adapter.reviewable_names(
            self.enabled_toolsets,
            capability_ids=capability_ids,
        )

    def _preflight_call(
        self, call: ToolCallItem, boundary: Boundary,
        review_level: ReviewLevel | None, capability_ids: Sequence[str] | None,
        workspace: str | Path,
    ) -> _PendingToolCall:
        """Resolve and review a call without executing its handler."""
        tool_call = ToolCall(id=call.id, name=call.name, arguments=call.arguments)
        try:
            invocation = self.tool_adapter.invocation_from_tool_call(
                tool_call, boundary, enabled_toolsets=self.enabled_toolsets,
                capability_ids=capability_ids,
            )
        except KeyError as exc:
            return _PendingToolCall(call=call, error=f"[TOOL_ERROR] {_exception_message(exc)}")
        definition = self.tool_adapter.definition_from_tool_call(
            tool_call, enabled_toolsets=self.enabled_toolsets, capability_ids=capability_ids,
        )
        item = _PendingToolCall(call=call, invocation=invocation)
        result, paths = check_tool_boundary_for_review(definition, invocation, Path(workspace))
        if result is not None and not _reviewable_boundary_result(result):
            item.error = _tool_content(result)
            item.error_result = result
        elif review_level == "careful" and (
            result is not None or _review_policy(review_level).reviews_tool(definition.policy.risk)
        ):
            is_boundary = result is not None
            item.review = PendingCapabilityReviewItem(
                invocation_id=call.id, capability_id=invocation.capability_id,
                tool_name=call.name, arguments=call.arguments, risk=definition.policy.risk,
                reason="boundary_violation" if is_boundary else "risk",
                boundary_paths=paths, error=None if result is None else result.error or result.content,
                message=(f"Review boundary override: {invocation.capability_id}" if is_boundary
                         else f"Review capability call: {invocation.capability_id}"),
            )
        return item

    async def run(
        self,
        conversation: ConversationState,
        *,
        run_id: str | None = None,
        boundary: Boundary,
        max_steps: int = 888,
        response_retries: int = 0,
        max_tool_concurrency: int = 1,
        system_message: dict[str, Any],
        context_policy: ContextPolicy,
        result_storage_policy: ResultStoragePolicy,
        context_assembler: ContextAssembler,
        resume_state: RunState | None = None,
        review_level: ReviewLevel | None = None,
        capability_ids: Sequence[str] | None = None,
        capability_scope: CapabilityScope = DEFAULT_CAPABILITY_SCOPE,
        on_token: TokenHandler | None = None,
        on_event: LoopEventHandler | None = None,
        skills: tuple[str, ...] | None = None,
        capability_context: CapabilityExecutionContext | None = None,
        persistent: bool = False,
    ) -> LoopOutcome:
        if max_steps < 1:
            raise ValueError("max_steps must be at least 1.")
        validate_concurrency(max_tool_concurrency)

        loop_state = _ToolLoopState(conversation)
        new_items: list[ConversationItem] = []
        context_usages: list[ContextUsage] = list(resume_state.context_usage) if resume_state else []
        failure_diagnostic: str | None = None
        resolved_run_id = run_id or f"tool_run_{uuid4().hex}"
        steering = current_run_steering_control(resolved_run_id)
        trace = (None if persistent else
                 resume_state.trace.model_copy(deep=True) if resume_state and resume_state.trace else
                 RunTrace(run_id=resolved_run_id, root=RunTraceNode.run(run_id=resolved_run_id)))
        result_nodes = _restore_result_nodes(trace, conversation) if resume_state and trace is not None else {}
        execution_context = _execution_context(
            capability_context,
            task_id=resolved_run_id,
            skills=skills,
        )
        execution_context = replace(execution_context, runtime_directory=self.runtime_directory,
                                    max_shell_output_bytes=result_storage_policy.max_shell_output_bytes)
        read_file_tool = read_file_available(self._llm_tool_definitions(capability_ids=capability_ids))
        state_scope = _state_capability_scope(
            capability_scope,
            capability_ids=capability_ids,
            skills=skills,
        )
        capability_callbacks = CapabilityExecutionCallbacks(on_token=on_token, on_event=on_event)
        workspace = execution_context.workspace_path or current_workspace_root(self.capability_executor.workspace_root)

        def files_readable(current: Boundary) -> bool:
            # Oversized results overflow to files only when this model can
            # open them: it has read_file and its boundary admits the files.
            return read_file_tool and ResultStore(
                workspace, self.runtime_directory, read_boundary=current).files_readable()

        changes = current_changes()
        if changes is not None:
            changes.loop_state = loop_state
            if changes.public:
                changes.publisher.loop_state = loop_state
        await publish_state(loop_state.conversation)

        async def apply_steers(steers: tuple[QueuedSteer, ...]) -> None:
            items = loop_state.conversation.items
            if steers and items and isinstance(items[-1], UserMessage) and items[-1].purpose == "response_retry":
                # A real instruction supersedes the generic recovery hint.
                # The hint remains in the journal, outside the active context.
                loop_state.conversation = loop_state.conversation.model_copy(update={
                    "items": items[:-1], "revision": loop_state.conversation.revision + 1,
                })
            steer_items: list[ConversationItem] = []
            for steer in steers:
                item = UserMessage(
                    id=steer.steer_id,
                    run_id=resolved_run_id,
                    content=steer.content,
                )
                loop_state.conversation = _append_item(loop_state.conversation, item)
                new_items.append(item)
                steer_items.append(item)
            await publish_state(loop_state.conversation, tuple(steer_items))
            if steering is not None:
                steering.emit_applied(resolved_run_id, steers)

        async def append_skipped(tool_calls: Sequence[ToolCall]) -> None:
            loop_state.conversation, skipped_items = _append_skipped_tool_results(
                loop_state.conversation,
                tool_calls,
                run_id=resolved_run_id,
                content=_STEER_SKIPPED_TOOL_CONTENT,
            )
            if not persistent:
                new_items.extend(skipped_items)
            await publish_state(loop_state.conversation, skipped_items)
            for call in tool_calls:
                node = None if trace is None else _find_capability_node(trace.root, call.id)
                if node is not None:
                    node.status = "skipped"
                    node.ended_at = datetime.now(timezone.utc)

        def failed_outcome() -> LoopOutcome:
            if trace is not None:
                trace.root.status = "failed"
            return LoopOutcome(
                state=_tool_run_state(
                    run_id=resolved_run_id,
                    status="failed",
                    conversation=loop_state.conversation,
                    trace=trace, loop_state=loop_state,
                    context_usage=context_usages,
                    capability_scope=state_scope,
                    workspace_path=(
                        None
                        if execution_context.workspace_path is None
                        else str(execution_context.workspace_path)
                    ),
                ),
                execution_context=(
                    failure_diagnostic
                    or _format_capability_execution_context(loop_state.conversation)
                ),
                new_items=tuple(new_items),
            )

        async def handle_pending_steers(
            steers: tuple[QueuedSteer, ...],
            *,
            step: int,
            skipped_calls: Sequence[ToolCall] = (),
        ) -> bool:
            """Apply steers and continue, or discard them at the hard step limit."""

            nonlocal failure_diagnostic

            if not steers:
                return False
            if skipped_calls:
                await append_skipped(skipped_calls)
            if step >= max_steps:
                if steering is not None:
                    steering.set_phase(resolved_run_id, "finishing")
                    steering.emit_discarded(
                        resolved_run_id,
                        steers,
                        "step_limit_exhausted",
                    )
                failure_diagnostic = _STEER_STEP_LIMIT_FAILURE_DIAGNOSTIC
                return False
            await apply_steers(steers)
            return True

        async def process_batch(batch: _PendingToolBatch, *, step: int) -> LoopOutcome | None:
            nonlocal boundary

            def pending_outcome() -> LoopOutcome:
                requirements = tuple(item.review for item in batch.calls[batch.next_index:]
                                     if item.review is not None and item.approved is None)
                single = requirements[0] if len(requirements) == 1 else None
                pending = PendingReview(
                    review_id=f"review_{uuid4().hex}", kind="capability_review",
                    message=single.message if single else f"Review {len(requirements)} capability calls",
                    capability_call=single.call() if single else None,
                    capability_calls=() if single else requirements,
                    payload=single.single_payload() if single else {},
                    queued_call_count=len(batch.calls) - batch.next_index - len(requirements),
                )
                if trace is not None:
                    trace.root.status = "awaiting_review"
                for item in batch.calls[batch.next_index:] if trace is not None else ():
                    if item.invocation is None:
                        continue
                    node = _find_capability_node(trace.root, item.call.id)
                    if node is None:
                        node = RunTraceNode.capability_call(
                            parent_id=trace.root.id, invocation=item.invocation,
                            status="awaiting_review" if item.review and item.approved is None else "planned",
                        )
                        if trace is not None:
                            trace.root.children.append(node)
                        if item.review is not None and not item.started:
                            self._emit_capability_event(on_event, item.invocation, "capability_call", run_id=resolved_run_id)
                            item.started = True
                    else:
                        node.status = "awaiting_review" if item.review and item.approved is None else "planned"
                return LoopOutcome(
                    state=_tool_run_state(
                        run_id=resolved_run_id, status="awaiting_review", conversation=loop_state.conversation,
                        trace=trace, loop_state=loop_state, context_usage=context_usages, pending_review=pending,
                        pending_tool_batch=batch, capability_scope=state_scope,
                        workspace_path=None if execution_context.workspace_path is None else str(execution_context.workspace_path),
                    ),
                    execution_context=_format_capability_execution_context(loop_state.conversation),
                    new_items=tuple(new_items),
                )

            unresolved = any(item.review is not None and item.approved is None
                             for item in batch.calls[batch.next_index:])
            if unresolved:
                pending_steers = (() if steering is None else
                                  steering.drain_or_transition(resolved_run_id, "awaiting_review"))
                if pending_steers:
                    remaining = [ToolCall(id=i.call.id, name=i.call.name, arguments=i.call.arguments)
                                 for i in batch.calls[batch.next_index:]]
                    if await handle_pending_steers(pending_steers, step=step, skipped_calls=remaining):
                        return None
                    return failed_outcome()
                return pending_outcome()

            if trace is not None:
                trace.root.status = "running"

            def prepare_call(item: _PendingToolCall) -> bool:
                nonlocal boundary
                denied = item.approved is False
                if not denied:
                    if item.approved is True and item.review and item.review.reason == "boundary_violation":
                        batch.boundary = _boundary_with_reviewed_paths(batch.boundary, item.review.single_payload())
                        boundary = batch.boundary
                    fresh = self._preflight_call(item.call, batch.boundary, review_level, capability_ids, workspace)
                    if fresh.review is not None and (
                        item.approved is not True or fresh.review.reason == "boundary_violation"
                    ):
                        item.review = fresh.review
                        item.approved = None
                        item.invocation = fresh.invocation
                        return False
                    item.invocation = fresh.invocation
                    item.error = fresh.error
                    item.error_result = fresh.error_result

                return True

            completed_calls: dict[str, _CompletedToolCall] = {}

            async def run_call(item: _PendingToolCall, *, parallel: bool) -> _CompletedToolCall:
                tool_call = ToolCall(id=item.call.id, name=item.call.name, arguments=item.call.arguments)
                denied = item.approved is False
                invocation = item.invocation
                result_files = files_readable(batch.boundary)
                node = None if invocation is None or trace is None else _find_capability_node(trace.root, item.call.id)
                if trace is not None and invocation is not None and node is None:
                    node = RunTraceNode.capability_call(parent_id=trace.root.id, invocation=invocation, status="running")
                    if trace is not None:
                        trace.root.children.append(node)
                if invocation is not None and node is not None:
                    node.status = "running"
                    if not item.started:
                        self._emit_capability_event(on_event, invocation, "capability_call", run_id=resolved_run_id)
                        item.started = True
                result = item.error_result
                stored_content = None
                normalized = None
                content = item.error or ""
                if denied:
                    content = "[DENIED] Human reviewer denied this tool call. Continue without executing it."
                elif invocation is not None and item.error is None:
                    call_context = replace(execution_context, result_files=result_files)
                    definition = self.tool_adapter.ensure_allowed(
                        invocation.capability_id, enabled_toolsets=self.enabled_toolsets, capability_ids=capability_ids,
                    )
                    boundary_result, _ = check_tool_boundary_for_review(definition, invocation, Path(workspace))
                    if boundary_result is not None and _reviewable_boundary_result(boundary_result) and review_level == "fast":
                        call_context = replace(call_context, approved_boundary_invocation_id=invocation.invocation_id)
                    await observe_tool(item.call.id, invocation.capability_id, "starting")
                    try:
                        assistant = next(message for message in reversed(loop_state.conversation.items)
                                         if isinstance(message, AssistantMessage)
                                         and any(call.id == item.call.id for call in message.tool_calls))
                        with parallel_dispatch(parallel), invocation_interactions(resolved_run_id, invocation, assistant.id) as ui:
                            call_context = replace(call_context, ui=ui)
                            execution_loop = asyncio.get_running_loop()
                            execution_thread = get_ident()
                            active = ThreadEvent()
                            active.set()

                            def guarded(callback):
                                def emit(value):
                                    if not active.is_set():
                                        return
                                    if get_ident() == execution_thread:
                                        callback(value)
                                    else:
                                        # Recheck active on delivery so cancellation
                                        # also drops callbacks queued by workers.
                                        execution_loop.call_soon_threadsafe(emit, value)
                                return None if callback is None else emit

                            callbacks = (CapabilityExecutionCallbacks(
                                on_token=guarded(on_token), on_event=guarded(on_event),
                            ) if parallel else capability_callbacks)
                            try:
                                result = await self.capability_executor.execute(invocation, context=call_context, callbacks=callbacks)
                            finally:
                                active.clear()
                    except PersistenceDeliveryError:
                        raise
                    except asyncio.CancelledError:
                        if max_tool_concurrency > 1 and node is not None:
                            node.status = "failed"
                            node.ended_at = datetime.now(timezone.utc)
                            node.error = RunTraceError(code="outcome_unknown", message="Tool execution was interrupted; its outcome is unknown.")
                        await observe_tool(item.call.id, invocation.capability_id, "outcome_unknown")
                        raise
                    except Exception as exc:
                        if isinstance(exc, UserInteractionFatalError) and exc.result is None:
                            loop_state.error = RunTraceError(code=type(exc).__name__, message=str(exc))
                            loop_state.checkpoint_eligible = False
                            if trace is not None:
                                trace.root.error = loop_state.error
                            if node is not None:
                                node.status = "failed"
                                node.ended_at = datetime.now(timezone.utc)
                                node.error = loop_state.error
                            await observe_tool(item.call.id, invocation.capability_id, "failed", error=loop_state.error)
                            raise ToolContextFailure(exc, failed_outcome()) from exc
                        result = CapabilityResult.failed(invocation, str(exc), stop_reason=type(exc).__name__)
                    content = _tool_content(result)
                if result is not None:
                    try:
                        normalized = await normalize_capability_result_async(
                            result, workspace_path=workspace, runtime_directory=self.runtime_directory,
                            policy=result_storage_policy, on_event=on_event, result_files=result_files,
                        )
                    except ImageInputError as exc:
                        # MCP images also appear in artifacts; discard their rejected payloads.
                        result = result.model_copy(update={
                            "images": (),
                            "artifacts": [artifact for artifact in result.artifacts if artifact.get("type") != "image"],
                            "status": "failed", "error": str(exc), "stop_reason": "ImageInputError",
                        })
                        normalized = await normalize_capability_result_async(
                            result, workspace_path=workspace, runtime_directory=self.runtime_directory,
                            policy=result_storage_policy, on_event=on_event, result_files=result_files,
                        )
                    except ResultStorageError as exc:
                        assert invocation is not None
                        loop_state.error = RunTraceError(code="ResultStorageError", message=str(exc))
                        loop_state.checkpoint_eligible = False
                        _record_storage_failure(trace, invocation, exc)
                        await observe_tool(item.call.id, invocation.capability_id,
                                           "completed" if exc.audit_result.status == "completed" else "failed",
                                           retention=exc.audit_result.retention)
                        raise ToolResultStorageFailure(exc, failed_outcome()) from exc
                    result = normalized.result
                    stored_content = normalized.content
                    content = stored_content_text(stored_content)
                separate_feedback = context_policy.compaction_strategy != "legacy"
                if separate_feedback and stored_content is None:
                    stored_content = inline_content(content)
                content = _append_reviewer_feedback(content, item.feedback)
                if item.feedback and stored_content is not None and not separate_feedback:
                    stored_content = (stored_content.model_copy(update={"preview": content})
                                      if isinstance(stored_content, ContentReference) else inline_content(content))
                status = "denied" if denied else "completed" if result is not None and result.status == "completed" else "failed"
                tool_item = _tool_result_item(
                    tool_call=tool_call, run_id=resolved_run_id, status=status, content=content,
                    capability_id=None if invocation is None else invocation.capability_id,
                    stored_content=stored_content, retention=None if result is None else result.retention,
                    value=None if result is None else result.value,
                    value_reference=None if normalized is None else normalized.value_reference,
                    artifacts=() if normalized is None else normalized.references,
                    images=() if result is None else result.images,
                )
                if separate_feedback and item.feedback and item.feedback.strip():
                    tool_item = tool_item.model_copy(update={"reviewer_feedback": item.feedback.strip()})
                if node is not None and invocation is not None:
                    node.status = "completed" if status == "completed" else "failed"
                    node.ended_at = datetime.now(timezone.utc)
                    if node.capability_execution is not None:
                        node.capability_execution.invocation = invocation
                        node.capability_execution.result = result
                    result_nodes[tool_item.id] = node
                    _sync_tool_result(node, tool_item)
                    if denied:
                        node.error = RunTraceError(message="Human reviewer denied this capability call.", code="review_denied")
                    elif result is not None and result.error:
                        node.error = RunTraceError(message=result.error, code=result.stop_reason)
                    self._emit_capability_event(
                        on_event, invocation, "capability_result" if status == "completed" else "capability_error",
                        run_id=resolved_run_id, content=content,
                    )
                observations = (() if invocation is None or denied else tool_observations(
                    item.call.id, invocation.capability_id,
                    "completed" if result is not None and result.status == "completed" else "failed", tool_item.id,
                    error=(RunTraceError(code=result.stop_reason or "CapabilityError", message=result.error)
                           if result is not None and result.error else None),
                ))
                outcome = _CompletedToolCall(tool_item, observations if max_tool_concurrency == 1 else ())
                completed_calls[item.call.id] = outcome
                if max_tool_concurrency > 1 and invocation is not None and not denied:
                    await observe_tool(
                        item.call.id, invocation.capability_id,
                        "completed" if result is not None and result.status == "completed" else "failed",
                        error=(RunTraceError(code=result.stop_reason or "CapabilityError", message=result.error)
                               if result is not None and result.error else None),
                    )
                return outcome

            async def commit(outcome: _CompletedToolCall) -> None:
                nonlocal boundary
                tool_item, observations = outcome.message, outcome.observations
                loop_state.conversation = _append_item(loop_state.conversation, tool_item)
                if not persistent:
                    new_items.append(tool_item)
                completed_calls.pop(tool_item.call_id, None)
                batch.next_index += 1
                boundary = batch.boundary
                await publish_state(loop_state.conversation, (tool_item,), observations)

            def allows_parallel(item: _PendingToolCall) -> bool:
                if max_tool_concurrency == 1 or item.invocation is None or item.error or item.approved is False:
                    return False
                # Path grants change the batch's boundary and are always barriers.
                if item.review is not None and item.review.reason == "boundary_violation":
                    return False
                definition = self.capability_executor.catalog.get(item.invocation.capability_id)
                return definition is not None and definition.parallel_safe

            running: dict[asyncio.Task[_CompletedToolCall], int] = {}
            settled: dict[int, _CompletedToolCall] = {}
            completions: asyncio.Queue[asyncio.Task[_CompletedToolCall]] = asyncio.Queue()
            dispatch_index = batch.next_index
            stop_steers: tuple[QueuedSteer, ...] = ()
            review_stop = False

            async def commit_ready() -> None:
                while batch.next_index in settled:
                    await commit(settled.pop(batch.next_index))

            async def cancel_running() -> None:
                for task in running:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*running, return_exceptions=True)
                # On a failed/cancelled run there may be holes. Retain actual
                # completed messages; open-group repair prevents their replay.
                for item in batch.calls:
                    outcome = completed_calls.get(item.call.id)
                    if outcome is None:
                        continue
                    tool_item = outcome.message
                    loop_state.conversation = _append_item(loop_state.conversation, tool_item)
                    if not persistent:
                        new_items.append(tool_item)

            try:
                # The final commit can finish the batch while a drained steer
                # still awaits application (or explicit step-limit discard).
                while batch.next_index < len(batch.calls) or stop_steers:
                    while not completions.empty():
                        task = completions.get_nowait()
                        index = running.pop(task)
                        settled[index] = task.result()
                    await commit_ready()
                    if not stop_steers and steering is not None:
                        stop_steers = steering.drain(resolved_run_id)
                    while (not stop_steers and not review_stop and loop_state.error is None
                           and dispatch_index < len(batch.calls)):
                        item = batch.calls[dispatch_index]
                        parallel = allows_parallel(item)
                        immediate = item.invocation is None or item.error is not None or item.approved is False
                        if not immediate and (len(running) >= max_tool_concurrency or (running and not parallel)):
                            break
                        if not prepare_call(item):
                            review_stop = True
                            break
                        parallel = parallel and allows_parallel(item)
                        if parallel:
                            task = asyncio.create_task(run_call(item, parallel=True))
                            running[task] = dispatch_index
                            task.add_done_callback(completions.put_nowait)
                        else:
                            settled[dispatch_index] = await run_call(item, parallel=False)
                        dispatch_index += 1
                        if not parallel and not immediate:
                            break
                        # A completed fatal call must stop replenishment before
                        # another tool gets a chance to execute.
                        if not completions.empty():
                            break
                    await commit_ready()
                    if not running:
                        if stop_steers:
                            remaining = [ToolCall(id=i.call.id, name=i.call.name, arguments=i.call.arguments)
                                         for i in batch.calls[batch.next_index:]]
                            if await handle_pending_steers(stop_steers, step=step, skipped_calls=remaining):
                                return None
                            return failed_outcome()
                        if review_stop:
                            return pending_outcome()
                        continue
                    task = await completions.get()
                    index = running.pop(task)
                    settled[index] = task.result()
                    await commit_ready()
            except BaseException as exc:
                await cancel_running()
                if (isinstance(exc, asyncio.CancelledError) and completed_calls and changes is not None
                        and not changes.publisher.delivery.closed and changes.publisher.delivery.failure is None):
                    # Out-of-order bodies may have completed before cancellation
                    # while an earlier call kept their messages buffered. Save
                    # those known results before the cancelled terminal batch.
                    await publish_state(loop_state.conversation, tuple(
                        completed_calls[item.call.id].message for item in batch.calls if item.call.id in completed_calls
                    ))
                if isinstance(exc, (ToolContextFailure, ToolResultStorageFailure)):
                    exc.outcome = failed_outcome()
                raise
            return None

        if resume_state is not None and resume_state.pending_tool_batch is not None:
            resumed = await process_batch(resume_state.pending_tool_batch, step=0)
            if resumed is not None:
                return resumed

        async def adopt_context(value: PreparedModelContext) -> None:
            updated_items = {item.id: item for item in value.conversation.items}
            for item in loop_state.conversation.items:
                updated = updated_items.get(item.id)
                if updated is not None and updated is not item and isinstance(updated, ToolResultMessage):
                    node = result_nodes.get(item.id)
                    if node is not None:
                        _sync_tool_result(node, updated)
            loop_state.conversation = value.conversation
            replaced_items: list[ConversationItem] = []
            for index, item in enumerate(new_items):
                updated = updated_items.get(item.id, item)
                if updated is not item:
                    new_items[index] = updated
                    replaced_items.append(updated)
            context_usages.append(value.usage)
            await publish_state(loop_state.conversation, tuple(replaced_items))
            if on_event is not None and value.usage.compaction_method != "none":
                on_event(
                    {
                        "type": "context_compacted",
                        "run_id": resolved_run_id,
                        "scope": "conversation",
                        "usage": value.usage.model_dump(mode="json"),
                    }
                )

        result_store = None
        compaction_run_state = None
        if context_policy.compaction_strategy != "legacy":
            from dagent.harness_runtime.compaction import CompactionRunState

            compaction_run_state = CompactionRunState()
        consecutive_failures = 0
        for step in range(1, max_steps + 1):
            tool_definitions = self._llm_tool_definitions(capability_ids=capability_ids)
            while True:
                if steering is not None:
                    pending_steers = steering.drain(resolved_run_id)
                    if pending_steers:
                        await apply_steers(pending_steers)
                if result_store is None or context_policy.compaction_strategy == "legacy":
                    result_store = ResultStore(workspace, self.runtime_directory, on_event, read_boundary=boundary)
                compactor = None
                if context_policy.compaction_strategy != "legacy":
                    from dagent.harness_runtime.compaction import HistoryCompactor

                    if not callable(getattr(self.provider, "prepare_call", None)):
                        raise ValueError("The new ToolAgent context strategies require a provider with prepared-call support.")

                    async def summarize(request: ModelRequest) -> ModelResponse:
                        return await self._summary_chat(
                            request, max_attempts=compactor.remaining_http_attempts,
                            prepared_call=compactor.prepared_call if compactor.prepared_request is request else None,
                            reprepare=compactor.reprepare, before_attempt=compactor.before_attempt,
                            observer=compactor.observer,
                        )

                    compactor = HistoryCompactor(
                        policy=context_policy, assembler=context_assembler,
                        result_store=result_store, system_message=system_message,
                        tools=tool_definitions, chat=summarize,
                        read_available=read_file_available(tool_definitions),
                        observer=ContextObserver(self.context_observability, on_event, resolved_run_id),
                        run_state=compaction_run_state,
                    )
                try:
                    prepared = await context_assembler.prepare(
                        result_store=result_store,
                        system_message=system_message,
                        conversation=loop_state.conversation,
                        tools=tool_definitions,
                        policy=context_policy,
                        active_run_id=resolved_run_id,
                        compact=lambda summary, items, limit: self._compact_history(
                            summary, items, limit, run_id=resolved_run_id, on_event=on_event,
                            context_assembler=context_assembler, context_policy=context_policy,
                        ),
                        stream=on_token is not None or on_event is not None,
                        history_compactor=compactor,
                        enable_new_strategy=True,
                    )
                except (ContextWindowExceeded, ProviderCapabilityError, ProviderReprepareRequired, ResultBudgetExceeded, OSError, ImageInputError) as exc:
                    if context_policy.compaction_strategy == "legacy" and not isinstance(exc, ImageInputError):
                        raise
                    loop_state.conversation = getattr(exc, "_conversation", loop_state.conversation)
                    await publish_state(loop_state.conversation, tuple(new_items))
                    if isinstance(exc, ContextWindowExceeded):
                        context_usages.append(exc.usage)
                    loop_state.error = RunTraceError(code=type(exc).__name__, message=str(exc))
                    if trace is not None:
                        trace.root.error = loop_state.error
                    if trace is not None:
                        trace.root.ended_at = datetime.now(timezone.utc)
                    raise ToolContextFailure(exc, failed_outcome()) from exc
                await adopt_context(prepared)
                late_steers = (
                    () if steering is None else steering.drain(resolved_run_id)
                )
                if not late_steers:
                    break
                await apply_steers(late_steers)
            async def reprepare_generation():
                nonlocal prepared
                try:
                    fresh = await context_assembler.prepare(
                        result_store=result_store,
                        system_message=system_message,
                        conversation=loop_state.conversation,
                        tools=tool_definitions,
                        policy=context_policy,
                        active_run_id=resolved_run_id,
                        compact=lambda summary, items, limit: self._compact_history(
                            summary, items, limit, run_id=resolved_run_id, on_event=on_event,
                            context_assembler=context_assembler, context_policy=context_policy,
                        ),
                        stream=on_token is not None or on_event is not None,
                        history_compactor=compactor,
                        enable_new_strategy=True,
                    )
                except (ContextWindowExceeded, ProviderCapabilityError, ProviderReprepareRequired, ResultBudgetExceeded, OSError, ImageInputError) as exc:
                    loop_state.conversation = getattr(exc, "_conversation", loop_state.conversation)
                    if isinstance(exc, ContextWindowExceeded):
                        context_usages.append(exc.usage)
                    loop_state.error = RunTraceError(code=type(exc).__name__, message=str(exc))
                    if trace is not None:
                        trace.root.error = loop_state.error
                    if trace is not None:
                        trace.root.ended_at = datetime.now(timezone.utc)
                    raise ToolContextFailure(exc, failed_outcome()) from exc
                prepared = fresh
                await adopt_context(fresh)
                return fresh.prepared_call

            response_record = (None if not persistent and response_retries == 0 else
                               ResponseRecorder(run_id=resolved_run_id, step=step))
            model_error: RunTraceError | None = None
            provider_details: Any = None
            try:
                response = await self._chat(
                    prepared.request, run_id=resolved_run_id, step=step,
                    on_token=on_token, on_event=on_event,
                    prepared_call=prepared.prepared_call, reprepare=reprepare_generation,
                    response_record=response_record,
                )
            except ProviderResponseError as exc:
                response = (chat_response_from_model(exc.response) if exc.response is not None
                            else ChatResponse(status=exc.status))
                model_error = RunTraceError(code=exc.reason, message=str(exc))
                provider_details = exc.details
            except ProviderRequestError as exc:
                response = (chat_response_from_model(exc.response) if exc.response is not None
                            else ChatResponse(status="failed", metadata=exc.metadata))
                model_error = RunTraceError(code="provider_request_failed", message=str(exc))

            if model_error is None:
                if response.status != "completed":
                    model_error = RunTraceError(code="model_response_failed", message=f"Model response status: {response.status}.")
                elif not response.tool_calls and not response.content.strip() and not response.refusal.strip():
                    reason = "reasoning_only_response" if response.reasoning_content.strip() else "empty_response"
                    model_error = RunTraceError(code=reason, message="Model response has no final content, tool calls, or refusal.")

            observed_tool_calls = response.tool_calls
            if model_error is None:
                call_ids = [call.id for call in response.tool_calls]
                if len(call_ids) != len(set(call_ids)):
                    message = "Model tool calls require unique ids within one response."
                    model_error = RunTraceError(code="invalid_tool_call", message=message)
                    provider_details = {
                        "reason": "invalid_tool_call", "message": message,
                        "tool_calls": [{"id": call.id, "name": call.name, "arguments": call.arguments}
                                       for call in response.tool_calls],
                    }
                    response = replace(response, tool_calls=[], status="failed")

            retry_response = (model_error is not None and response_retries > consecutive_failures
                              and step < max_steps and _can_retry_response(model_error, response))
            if response_retries and model_error is not None and response.tool_calls:
                # A failed generation cannot supply executable calls. Keep the
                # original calls in diagnostics even when no retries remain.
                provider_details = {
                    **(provider_details if isinstance(provider_details, dict) else {}),
                    "reason": model_error.code, "message": model_error.message,
                    "tool_calls": [{"id": call.id, "name": call.name, "arguments": call.arguments}
                                   for call in response.tool_calls],
                }
                response = replace(response, tool_calls=[])

            assistant_message = self._assistant_message(
                response, message_id=None if response_record is None else response_record.message_id,
            )
            assistant_message = assistant_message.model_copy(
                update={"run_id": resolved_run_id}
            )
            keep_failed_text = (not observed_tool_calls
                                and bool(response.content.strip() or response.refusal.strip()))
            if not retry_response and (not persistent or model_error is None or keep_failed_text):
                loop_state.conversation = _append_item(loop_state.conversation, assistant_message)
                if not persistent:
                    new_items.append(assistant_message)
            if trace is not None:
                trace.root.children.append(
                    RunTraceNode(
                        parent_id=trace.root.id,
                        kind="model_call",
                        status="failed" if model_error is not None else "completed",
                        error=model_error,
                        label=f"model_step_{step}",
                        ref={"step": str(step)},
                        input={"context_usage": prepared.usage.model_dump(mode="json")},
                        output={
                            "content": response.content,
                            "reasoning": response.reasoning_content,
                            "refusal": response.refusal,
                            "tool_calls": [call.model_dump(mode="json") for call in assistant_message.tool_calls],
                            "usage": response.usage.model_dump(mode="json") if response.usage is not None else None,
                            "model_call": response.metadata.model_dump(mode="json") if response.metadata is not None else None,
                            "status": response.status,
                            "provider_details": provider_details,
                        },
                    )
                )

            if response_record is not None:
                audit_message = assistant_message
                if persistent and model_error is not None and observed_tool_calls:
                    # Failed calls remain factual audit data, but can never
                    # enter the active model context or tool dispatch.
                    audit_message = assistant_message.model_copy(update={"tool_calls": tuple(
                        ToolCallItem(id=call.id, name=call.name, arguments=call.arguments)
                        for call in observed_tool_calls
                    )})
                await response_record.finish(
                    audit_message, state=loop_state.conversation,
                    status="failed" if model_error is not None else "completed",
                    partial=retry_response or response.status != "completed" or (persistent and model_error is not None),
                    error=model_error,
                )
            elif not retry_response:
                await publish_state(loop_state.conversation, (assistant_message,))

            if retry_response:
                consecutive_failures += 1
                assert response_record is not None and model_error is not None
                if on_event is not None:
                    on_event({"type": "response_discarded", **response_record.context.payload(),
                              "error": model_error.model_dump(mode="json"), "retry": consecutive_failures})
                items = loop_state.conversation.items
                if items and isinstance(items[-1], UserMessage):
                    # Never send two user turns in a row: templates that require
                    # alternating roles reject them. Resend the same request.
                    continue
                hint = UserMessage(run_id=resolved_run_id, content=_response_recovery_hint(model_error),
                                   visibility="internal", purpose="response_retry")
                loop_state.conversation = _append_item(loop_state.conversation, hint)
                if not persistent:
                    new_items.append(hint)
                await publish_state(loop_state.conversation, (hint,))
                continue

            if model_error is not None:
                loop_state.error = model_error
                if trace is not None:
                    trace.root.error = model_error
                return failed_outcome()

            consecutive_failures = 0
            if not response.tool_calls:
                pending_steers = (
                    ()
                    if steering is None
                    else steering.drain_or_transition(
                        resolved_run_id,
                        "validation",
                    )
                )
                if pending_steers:
                    if await handle_pending_steers(pending_steers, step=step):
                        continue
                    return failed_outcome()
                if trace is not None:
                    trace.root.status = "completed"
                return LoopOutcome(
                    state=_tool_run_state(
                        run_id=resolved_run_id,
                        status="completed",
                        conversation=loop_state.conversation,
                        trace=trace, loop_state=loop_state,
                        context_usage=context_usages,
                        capability_scope=state_scope,
                        workspace_path=(
                            None
                            if execution_context.workspace_path is None
                            else str(execution_context.workspace_path)
                        ),
                    ),
                    execution_context=_format_capability_execution_context(loop_state.conversation),
                    output_text=response.content.strip() or response.refusal.strip(),
                    new_items=tuple(new_items),
                )

            pending_steers = (
                () if steering is None else steering.drain(resolved_run_id)
            )
            if pending_steers:
                if await handle_pending_steers(
                    pending_steers,
                    step=step,
                    skipped_calls=response.tool_calls,
                ):
                    continue
                return failed_outcome()

            batch = _PendingToolBatch(
                calls=tuple(self._preflight_call(call, boundary, review_level, capability_ids, workspace)
                            for call in assistant_message.tool_calls),
                boundary=boundary,
            )
            batch_outcome = await process_batch(batch, step=step)
            if batch_outcome is not None:
                return batch_outcome

        if steering is not None:
            steering.discard_and_transition(
                resolved_run_id,
                phase="finishing",
                reason="step_limit_exhausted",
            )
        return failed_outcome()

    async def _compact_history(
        self,
        previous: ContextSummary | None,
        items: tuple[ConversationItem, ...],
        max_tokens: int,
        *,
        run_id: str,
        on_event: LoopEventHandler | None,
        context_assembler: ContextAssembler,
        context_policy: ContextPolicy,
    ) -> ContextSummary:
        observer = ContextObserver(self.context_observability, on_event, run_id)
        observer.start(len(items))
        if on_event is not None and not observer.enabled:
            on_event(
                {
                    "type": "context_compaction_started",
                    "run_id": run_id,
                    "item_count": len(items),
                }
            )
        outcome = "failed"
        try:
            summary_output_limit, source_limit = context_assembler.compaction_limits(
                max_tokens
            )
            if source_images(items):
                from dagent.harness_runtime.images import project_images
                import math
                visual_tokens = sum(image.estimated_tokens for image in project_images(source_images(items)))
                source_limit = min(source_limit, max(1, math.floor(
                    (context_assembler.context_window_tokens - summary_output_limit)
                    / (1 + context_policy.token_safety_margin)) - visual_tokens - 256))
            source, source_truncated = context_assembler.truncate_text(
                compaction_source(previous, items),
                max_tokens=source_limit,
            )
            system_message = {
                "role": "system",
                "content": (
                    "Summarize earlier conversation data for later task continuation. "
                    "Preserve facts, decisions, constraints, unresolved work, and important "
                    "tool outcomes. Do not include hidden reasoning. Return only the summary."
                ),
            }
            prepared = await context_assembler.prepare(
                system_message=system_message,
                conversation=ConversationState(
                    schema_version=6 if source_images(items) else 4,
                    items=(
                        UserMessage(
                            content=source,
                            images=source_images(items),
                            scope="compactor",
                            visibility="internal",
                        ),
                    )
                ),
                policy=context_policy,
                max_output_tokens=summary_output_limit,
                reasoning_effort=context_policy.compaction_reasoning_effort,
                purpose="compaction",
                stream=observer.enabled,
            )

            response = await self._chat(
                prepared.request, run_id=run_id, step=0, on_token=None, on_event=None, observer=observer,
                prepared_call=prepared.prepared_call,
            )
            raw_content = response.content.strip()
            if not raw_content:
                raise ValueError("Context compactor returned an empty summary.")
            content, output_truncated = context_assembler.truncate_text(
                raw_content,
                max_tokens=max_tokens,
            )
            summary = ContextSummary(
                content=content,
                images=merge_image_references(previous.images if previous else (), source_images(items)),
                source_item_count=(previous.source_item_count if previous else 0) + len(items),
                method="model",
                source_truncated=source_truncated,
                output_truncated=output_truncated,
                reasoning="",
                usage=response.usage,
                model_call=response.metadata,
                context_usage=prepared.usage,
            )
            outcome = "model"
            return summary
        except asyncio.CancelledError:
            outcome = "canceled"
            raise
        finally:
            observer.end(outcome)

    def _llm_tool_definitions(
        self,
        *,
        capability_ids: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        return self.tool_adapter.definitions(
            self.enabled_toolsets,
            capability_ids=capability_ids,
        )

    async def _chat(
        self, request: ModelRequest, *, run_id: str | None, step: int,
        on_token: TokenHandler | None, on_event: LoopEventHandler | None,
        prepared_call: Any = None,
        reprepare: Callable[[], Awaitable[Any]] | None = None,
        observer: ContextObserver | None = None,
        response_record: ResponseRecorder | None = None,
    ) -> ChatResponse:
        observer = observer or ContextObserver(self.context_observability, on_event, run_id)
        output = response_token_stream(
            on_raw=on_token, on_event=on_event,
            context=(response_record.context if response_record is not None
                     else ResponseStreamContext.create(run_id=run_id, model_step=step)),
        )
        emitted = False

        async def replacement():
            nonlocal prepared_call
            prepared_call = await reprepare()
            return prepared_call

        async def attempt():
            nonlocal emitted
            response = None
            content, reasoning = [], []
            events = provider_events(self.provider, request,
                stream=output is not None or (request.purpose == "compaction" and observer.enabled),
                prepared=prepared_call, reprepare=replacement if reprepare else None, observer=observer)
            try:
                async for event in events:
                    if event.type == "token" and event.content:
                        emitted = emitted or output is not None
                        if event.channel == "reasoning":
                            reasoning.append(event.content)
                            if output is not None:
                                output.emit_channel("reasoning", event.content)
                        else:
                            content.append(event.content)
                            if output is not None:
                                output(event.content)
                    elif event.type == "done":
                        response = event.response
            finally:
                await events.aclose()
            if response is None:
                raise ProviderResponseError("incomplete", reason="missing_terminal_response",
                    response=ModelResponse(content="".join(content), reasoning="".join(reasoning), status="unknown"))
            return chat_response_from_model(response)

        await flush_resources()
        try:
            if response_record is not None:
                await response_record.start()
            if output is not None:
                output.start()
            return normalize_chat_response(await run_with_llm_retries(
                attempt, policy=self.llm_retry_policy, sleep=self.llm_retry_sleep,
                should_retry=lambda _exc: not emitted))
        except PersistenceDeliveryError:
            raise
        except (ProviderRequestError, ProviderResponseError):
            if output is not None:
                output.finish()
            if response_record is not None:
                response_record.capture(output)
            raise
        except BaseException as error:
            if output is not None:
                output.finish()
            if response_record is not None:
                await response_record.interrupt(output, "cancelled" if isinstance(error, asyncio.CancelledError) else "failed", error=error)
            raise
        finally:
            if output is not None:
                output.finish()

    async def _summary_chat(
        self, request: ModelRequest, *, max_attempts: int, prepared_call: Any = None,
        reprepare: Callable[[], Awaitable[Any]] | None = None,
        before_attempt: Callable[[], None] | None = None,
        observer: ContextObserver | None = None,
    ) -> ModelResponse:
        if max_attempts < 1:
            raise RuntimeError("Compaction HTTP attempt budget exhausted.")
        prepared = prepared_call or await self.provider.prepare_call(request, stream=True)

        async def replacement():
            nonlocal prepared
            prepared = await reprepare()
            return prepared

        async def attempt():
            response = None
            events = provider_events(self.provider, request, stream=True, prepared=prepared,
                reprepare=replacement if reprepare else None, observer=observer, before_attempt=before_attempt)
            try:
                async for event in events:
                    if event.type == "done":
                        response = event.response
            finally:
                await events.aclose()
            if response is None:
                raise ProviderResponseError("incomplete", reason="missing_terminal_response")
            return response

        retry_policy = replace(self.llm_retry_policy,
                               max_retries=min(self.llm_retry_policy.max_retries, max_attempts - 1))
        return await run_with_llm_retries(attempt, policy=retry_policy, sleep=self.llm_retry_sleep)

    def _assistant_message(self, response: ChatResponse, *, message_id: str | None = None) -> AssistantMessage:
        return AssistantMessage(
            **({"id": message_id} if message_id is not None else {}),
            content=response.content,
            reasoning=response.reasoning_content,
            refusal=response.refusal,
            usage=response.usage,
            model_call=response.metadata,
            tool_calls=tuple(
                ToolCallItem(
                    id=tool_call.id,
                    name=tool_call.name,
                    arguments=tool_call.arguments,
                )
                for tool_call in response.tool_calls
            ),
        )

    def _emit_capability_event(
        self,
        on_event: LoopEventHandler | None,
        invocation: CapabilityInvocation,
        event_type: str,
        *,
        run_id: str,
        content: str | None = None,
    ) -> None:
        if on_event is None:
            return
        payload: dict[str, Any] = {
            "type": event_type,
            "invocation_id": invocation.invocation_id,
            "capability_id": invocation.capability_id,
            "arguments": invocation.arguments,
            "run_id": run_id,
        }
        if content is not None:
            payload["content"] = content
        on_event(payload)


def _format_capability_execution_context(conversation: ConversationState) -> str:
    """Format ToolAgentLoop tool calls for validation and fallback output."""
    lines: list[str] = []
    for message in conversation.items:
        if isinstance(message, ToolResultMessage):
            name = message.name
            content = context_excerpt(
                stored_content_text(message.content),
                limit=MAX_TOOL_RESULT_CONTEXT_CHARS,
            )
            lines.append(f"  - {name}: {content}")

    if lines:
        return context_excerpt(
            "Tool call results:\n" + "\n".join(lines),
            limit=MAX_EXECUTION_CONTEXT_CHARS,
        )

    final_answer = _last_assistant_content(conversation)
    if final_answer:
        return context_excerpt(
            f"Assistant response:\n{final_answer}",
            limit=MAX_EXECUTION_CONTEXT_CHARS,
        )
    return ""


def _append_item(
    conversation: ConversationState,
    item: ConversationItem,
) -> ConversationState:
    return conversation_with_images(conversation.model_copy(
        update={
            "revision": conversation.revision + 1,
            "items": (*conversation.items, item),
        }
    ))


def _tool_result_item(
    *,
    tool_call: ToolCall,
    run_id: str,
    status: str,
    content: str,
    capability_id: str | None = None,
    stored_content: StoredContent | None = None,
    value: Any = None,
    value_reference: ContentReference | None = None,
    artifacts: tuple[Any, ...] = (),
    images: tuple[Any, ...] = (),
    retention: ResultRetention | None = None,
) -> ToolResultMessage:
    return ToolResultMessage(
        run_id=run_id,
        call_id=tool_call.id,
        name=tool_call.name,
        capability_id=capability_id,
        status=status,  # type: ignore[arg-type]
        content=stored_content or inline_content(content),
        value=value,
        value_reference=value_reference,
        artifacts=artifacts,
        images=images,
        retention=retention,
    )




def _append_skipped_tool_results(
    conversation: ConversationState,
    tool_calls: Sequence[ToolCall],
    *,
    run_id: str,
    content: str,
) -> tuple[ConversationState, list[ToolResultMessage]]:
    skipped: list[ToolResultMessage] = []
    for tool_call in tool_calls:
        item = _tool_result_item(
            tool_call=tool_call,
            run_id=run_id,
            status="skipped",
            content=content,
        )
        conversation = _append_item(conversation, item)
        skipped.append(item)
    return conversation, skipped


def _tool_run_state(
    *,
    run_id: str,
    status: str,
    conversation: ConversationState,
    trace: RunTrace | None,
    loop_state: _ToolLoopState | None = None,
    context_usage: list[ContextUsage],
    pending_review: PendingReview | None = None,
    pending_tool_batch: _PendingToolBatch | None = None,
    capability_scope: CapabilityScope = DEFAULT_CAPABILITY_SCOPE,
    workspace_path: str | None = None,
) -> RunState:
    state = RunState(
        run_id=run_id,
        kind="tool",
        status=status,  # type: ignore[arg-type]
        conversation=conversation,
        model_thread=conversation,
        context_usage=context_usage,
        trace=trace,
        pending_review=pending_review,
        pending_tool_batch=pending_tool_batch,
        capability_scope=capability_scope_to_state(capability_scope),
        runtime_mode="tool",
        workspace_path=workspace_path,
    )

    if loop_state is not None and trace is None:
        state._terminal_error = loop_state.error
        state._checkpoint_eligible = loop_state.checkpoint_eligible
    return state


def _state_capability_scope(
    capability_scope: CapabilityScope,
    *,
    capability_ids: Sequence[str] | None,
    skills: tuple[str, ...] | None,
) -> CapabilityScope:
    if capability_scope != DEFAULT_CAPABILITY_SCOPE:
        return capability_scope
    if capability_ids is None and skills is None:
        return capability_scope
    return CapabilityScope(
        capability_ids=None if capability_ids is None else tuple(capability_ids),
        skills=skills,
    )


def _tool_content(result: CapabilityResult) -> str:
    if result.status == "completed":
        return result.content
    prefix = "[BOUNDARY_VIOLATION]" if result.stop_reason == "BoundaryViolation" else "[TOOL_ERROR]"
    return f"{prefix} {result.error or result.content}"


def _boundary_with_reviewed_paths(boundary: Boundary, payload: dict[str, Any]) -> Boundary:
    raw_paths = payload.get("boundary_paths")
    if not isinstance(raw_paths, list):
        return boundary
    allowed_paths = list(boundary.allowed_paths)
    for path in raw_paths:
        if isinstance(path, str) and path and path not in allowed_paths:
            allowed_paths.append(path)
    return boundary.model_copy(update={"allowed_paths": allowed_paths})


def _reviewable_boundary_result(result: CapabilityResult) -> bool:
    return result.status == "failed" and result.stop_reason == "BoundaryViolation"


def _exception_message(exc: Exception) -> str:
    if isinstance(exc, KeyError) and exc.args:
        return str(exc.args[0])
    return str(exc)


def _find_capability_node(node: RunTraceNode, invocation_id: str) -> RunTraceNode | None:
    # This loop owns the root's direct capability children. Nested agents own
    # their own calls, and a completed call id may be reused by the provider.
    for child in reversed(node.children):
        if (child.kind == "capability_call" and child.ended_at is None
                and child.ref.get("invocation_id") == invocation_id):
            return child
    return None


def _restore_result_nodes(trace: RunTrace, conversation: ConversationState) -> dict[str, RunTraceNode]:
    """Rebuild only unambiguous checkpoint associations without changing records."""
    nodes: dict[str, RunTraceNode | None] = {}
    for node in trace.root.children:
        execution = node.capability_execution
        if execution is not None:
            call_id = execution.invocation.invocation_id
            nodes[call_id] = None if call_id in nodes else node
    items: dict[str, ToolResultMessage | None] = {}
    for item in conversation.items:
        if isinstance(item, ToolResultMessage) and item.run_id in (None, trace.run_id):
            items[item.call_id] = None if item.call_id in items else item
    return {item.id: node for call_id, item in items.items()
            if item is not None and (node := nodes.get(call_id)) is not None}


def _sync_tool_result(node: RunTraceNode, item: ToolResultMessage) -> None:
    execution = node.capability_execution
    if execution is not None and execution.result is not None:
        execution.result = execution.result.model_copy(update={
            "retention": item.retention,
            "content_reference": item.content if isinstance(item.content, ContentReference) else None,
        })


def _execution_context(
    context: CapabilityExecutionContext | None,
    *,
    task_id: str,
    skills: tuple[str, ...] | None,
) -> CapabilityExecutionContext:
    base = context or CapabilityExecutionContext(task_id=task_id)
    return replace(base, skills=skills)


def _last_assistant_content(conversation: ConversationState) -> str:
    for message in reversed(conversation.items):
        if isinstance(message, AssistantMessage) and message.content:
            return message.content
    return ""

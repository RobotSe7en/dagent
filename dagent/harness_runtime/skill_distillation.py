"""Independent skill distillation execution and Runner-owned background scheduling."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import math
import tempfile
import threading
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Sequence
from contextvars import Context, ContextVar
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from dagent.agent import ToolAgent
from dagent.capabilities.cancellation import run_cancellation_context
from dagent.capabilities.decorator import CapabilityBinding, tool
from dagent.capabilities.skills import (
    MutableSkillStoreProtocol, SkillStore, SkillStorageLimits,
    SkillWriteValidator, SkillStoreError, SkillView,
    _FallbackSkillStoreView, _is_relative_to, _read_limited, _format_skill_markdown,
    builtin_skill_dir, skill_authoring_tools,
)
from dagent.capabilities.tools.runtime_paths import RuntimePaths
from dagent.profiles import AgentProfile
from dagent.providers import ChatProvider
from dagent.result import RunResult
from dagent.schemas import ToolResultMessage, UserMessage, ExecutionUsage, ConversationState, RunTrace
from dagent.schemas.conversation import stored_content_text
from dagent.schemas.skill_distillation import (
    SkillDistillationPolicy, SkillDistillationSignal, SkillDistillationAssessment,
)

if TYPE_CHECKING:
    from dagent.runner import Runner

_LOG = logging.getLogger(__name__)
_IN_SKILL_DISTILLATION: ContextVar[bool] = ContextVar("dagent_skill_distillation", default=False)


@dataclass(frozen=True)
class SkillDistillationTrigger:
    runs: tuple[RunResult, ...]
    assessment: SkillDistillationAssessment
    feedback: str | None = None
    extra_evidence: str | None = None


class DistilledSkillRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["created", "updated"]
    view: SkillView


class SkillDistillationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    distillation_run_id: str
    source_run_ids: tuple[str, ...]
    status: Literal["skipped", "no_action", "saved", "failed", "cancelled"]
    assessment: SkillDistillationAssessment
    records: tuple[DistilledSkillRecord, ...] = ()
    usage: ExecutionUsage = Field(default_factory=ExecutionUsage)
    conversation: ConversationState | None = None
    trace: RunTrace | None = None
    workspace_path: str | None = None
    runtime_directory: str | None = None
    output_text: str = ""
    error: str | None = None


@dataclass(frozen=True)
class SkillDistillationConfig:
    policy: SkillDistillationPolicy = field(default_factory=SkillDistillationPolicy)
    signal_filter: Callable[[tuple[RunResult, ...], SkillDistillationAssessment], bool] | None = None
    dispatch: Callable[[SkillDistillationTrigger], None | Awaitable[None]] | None = None
    provider: ChatProvider | None = None
    profile: str | AgentProfile = "skill_distiller"
    save_root: str | Path | None = None
    store: MutableSkillStoreProtocol | None = None
    limits: SkillStorageLimits | None = None
    write_validator: SkillWriteValidator | None = None
    max_steps: int = 16
    timeout_seconds: float = 120.0
    max_concurrency: int = 1
    max_pending: int = 16
    max_evidence_chars: int = 32_000
    allow_source_workspace_read: bool = True
    allow_shell: bool = False
    on_finished: Callable[[SkillDistillationResult], None | Awaitable[None]] | None = None

    def __post_init__(self) -> None:
        for name, minimum in (("max_steps", 1), ("max_concurrency", 1), ("max_pending", 0), ("max_evidence_chars", 1024)):
            if type(getattr(self, name)) is not int or getattr(self, name) < minimum:
                raise ValueError(f"{name} must be an integer >= {minimum}.")
        if isinstance(self.timeout_seconds, bool) or not isinstance(self.timeout_seconds, (int, float)) or not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be a positive finite number.")
        if self.store is not None and self.save_root is not None:
            raise ValueError("Pass store or save_root, not both.")
        if self.store is not None and not isinstance(self.store, MutableSkillStoreProtocol):
            raise TypeError("store must implement MutableSkillStoreProtocol.")
        if self.store is not None and (self.limits is not None or self.write_validator is not None):
            raise ValueError("Configure limits and write_validator on the supplied store.")
        for callback in (self.signal_filter, self.dispatch, self.on_finished):
            if callback is not None and not callable(callback):
                raise TypeError("Distillation callbacks must be callable.")
        if self.dispatch is not None:
            default = type(self)()
            execution_options = [entry.name for entry in fields(self)
                                 if entry.name not in {"policy", "signal_filter", "dispatch"}]
            if any(getattr(self, name) != getattr(default, name) for name in execution_options):
                raise ValueError("dispatch cannot be combined with execution options.")


def _runs_tuple(runs: RunResult | Sequence[RunResult]) -> tuple[RunResult, ...]:
    values = (runs,) if isinstance(runs, RunResult) else tuple(runs)
    if not values or not all(isinstance(run, RunResult) for run in values):
        raise ValueError("Provide at least one RunResult.")
    if len({run.run_id for run in values}) != len(values):
        raise ValueError("Distillation inputs must have unique run IDs.")
    return values


def _items(run: RunResult):
    return tuple(item for item in (run.conversation.items if run.conversation else ()) if item.run_id == run.run_id)


def _trace_nodes(run: RunResult):
    pending = [run.trace.root] if run.trace else []
    while pending:
        node = pending.pop()
        yield node
        pending.extend(reversed(node.children))


def evaluate_distillation_signals(runs: RunResult | Sequence[RunResult], *,
                                  policy: SkillDistillationPolicy | None = None,
                                  feedback: str | None = None, extra_evidence: str | None = None) -> SkillDistillationAssessment:
    """Select candidate runs without I/O or model calls."""
    runs = _runs_tuple(runs)
    policy = policy or SkillDistillationPolicy()
    eligible, skipped, signals, reasons = [], [], [], []
    for run in runs:
        items = _items(run)
        nodes = tuple(_trace_nodes(run))
        saved = any(isinstance(item, ToolResultMessage) and item.capability_id == "skill.save" and item.status == "completed" for item in items)
        saved = saved or any(node.kind == "capability_call" and node.ref.get("capability_id") == "skill.save" and node.status == "completed" for node in nodes)
        if run.status not in policy.allowed_statuses or run.kind not in policy.allowed_run_kinds or (policy.skip_if_skill_saved and saved):
            skipped.append(run.run_id)
            reasons.append(f"Run {run.run_id} excluded by status, kind or prior skill save.")
            continue
        eligible.append(run.run_id)
        def add(kind, detail=""):
            signals.append(SkillDistillationSignal(kind=kind, run_ids=(run.run_id,), detail=detail))
        if policy.on_user_steer and any(isinstance(item, UserMessage) and item.scope == "conversation" and item.visibility == "user" and item.id.startswith("steer_") for item in items):
            add("user_steer")
        if policy.on_reviewer_feedback and (any(isinstance(item, ToolResultMessage) and (item.reviewer_feedback or item.status == "denied" or "\nReviewer feedback: " in stored_content_text(item.content)) for item in items) or any(node.error and node.error.code == "review_denied" for node in nodes)):
            add("reviewer_feedback")
        if policy.on_tool_recovery and run.status == "completed" and (any(isinstance(item, ToolResultMessage) and item.status == "failed" for item in items) or any(node.kind == "capability_call" and node.status == "failed" and (node.error is None or node.error.code != "review_denied") for node in nodes)):
            add("tool_recovery")
        if policy.on_validation_retry and any(isinstance(item, UserMessage) and item.scope == "validator" and item.visibility == "internal" for item in items):
            add("validation_retry")
        mutated = any(isinstance(item, ToolResultMessage) and item.status == "completed" and
                      (item.capability_id or item.name) in {"tool.write_file", "tool.edit_file", "tool_write_file", "tool_edit_file"}
                      for item in items) or any(node.status == "completed" and node.capability_execution is not None and
                      node.capability_execution.invocation.capability_id in {"tool.write_file", "tool.edit_file"} for node in nodes)
        if policy.on_file_mutation and mutated:
            add("file_mutation")
    if eligible:
        if policy.on_explicit_feedback and feedback and feedback.strip():
            signals.append(SkillDistillationSignal(kind="explicit_feedback", run_ids=tuple(eligible), detail=feedback))
        if policy.on_explicit_evidence and extra_evidence and extra_evidence.strip():
            signals.append(SkillDistillationSignal(kind="explicit_evidence", run_ids=tuple(eligible), detail=extra_evidence))
        if policy.on_multi_run_batch and len(eligible) >= policy.min_batch_runs:
            signals.append(SkillDistillationSignal(kind="multi_run_batch", run_ids=tuple(eligible)))
    return SkillDistillationAssessment(should_distill=bool(signals), eligible_run_ids=tuple(eligible),
        signals=tuple(signals), skipped_run_ids=tuple(skipped), reasons=tuple(reasons))


def _briefing(trigger: SkillDistillationTrigger, limit: int) -> str:
    sections = []
    if trigger.feedback:
        sections.append("Feedback:\n" + trigger.feedback)
    if trigger.extra_evidence:
        sections.append("Additional evidence:\n" + trigger.extra_evidence)
    sections.append("Signals: " + ", ".join(signal.kind for signal in trigger.assessment.signals))
    for run in trigger.runs:
        sections.append(f"Source run {run.run_id}; kind={run.kind}; status={run.status}\nTask: {run.state.user_request}\nResult: {run.output_text}")
        items = _items(run)
        priority = [item for item in items if isinstance(item, ToolResultMessage) and (
            item.status != "completed" or item.reviewer_feedback or item.capability_id == "skill.view")]
        rest = [item for item in items if item not in priority]
        for item in [*priority, *rest]:
            if isinstance(item, UserMessage):
                sections.append("Input: " + item.content)
            elif isinstance(item, ToolResultMessage):
                sections.append(f"Tool {item.capability_id or item.name} ({item.status}): " +
                                stored_content_text(item.content) + ("\nFeedback: " + item.reviewer_feedback if item.reviewer_feedback else ""))
            else:
                sections.append("Assistant: " + item.content + "\nCalls: " + json.dumps([
                    {"name": call.name, "arguments": call.arguments} for call in item.tool_calls], ensure_ascii=False))
        if run.trace is not None:
            sections.append("Trace: " + run.trace.model_dump_json())
    output = "\n\n".join(sections)
    return output if len(output) <= limit else output[:limit - 32] + "\n[Evidence briefing truncated]"


async def _callback(callback, value):
    if inspect.iscoroutinefunction(callback):
        return await callback(value)
    result = await asyncio.to_thread(callback, value)
    return await result if inspect.isawaitable(result) else result


async def execute_distillation(owner: Runner, trigger: SkillDistillationTrigger,
                               config: SkillDistillationConfig, cancel: threading.Event) -> SkillDistillationResult:
    """Run in the clean task context established by the Runner-owned controller."""
    from dagent.runner import Runner
    token = _IN_SKILL_DISTILLATION.set(True)
    run_id = f"distill_{uuid4().hex}"
    records: list[DistilledSkillRecord] = []
    result = None
    child = None
    workspace_path = None
    runtime_directory = None
    try:
        target = config.store
        if target is None:
            if config.save_root is not None:
                target = SkillStore([config.save_root], managed_root=config.save_root, limits=config.limits,
                    write_validator=config.write_validator)
            elif type(owner._skill_store) is SkillStore and (config.limits is not None or config.write_validator is not None):
                local = owner._skill_store
                target = SkillStore(list(local.roots), managed_root=local.managed_root,
                    limits=config.limits or local.limits,
                    write_validator=config.write_validator or local.write_validator,
                    shadow_managed=local.shadow_managed)
            else:
                target = owner._skill_store
        read_store = _FallbackSkillStoreView(target, owner._skill_store, shadow_names=False)
        read_store = _FallbackSkillStoreView(read_store, SkillStore([builtin_skill_dir("skill-creator")]))
        base_save = skill_authoring_tools(target)[0]
        def save(invocation, *, context=None, callbacks=None):
            # Resolve identity from the source through the shared store implementation.
            saved = base_save.handler(invocation, context=context, callbacks=callbacks)
            if saved.status == "completed":
                if (config.store is None and config.save_root is None
                        and isinstance(owner._skill_store, SkillStore)):
                    owner._skill_store._ensure_managed_root()
                view = target.view(saved.value["category"] + "/" + saved.value["name"] if saved.value["category"] else saved.value["name"])
                action = "updated" if view.skill.qualified_name in known else "created"
                known.add(view.skill.qualified_name)
                records.append(DistilledSkillRecord(action=action, view=view))
            return saved
        known = {entry.qualified_name for entry in read_store.list()}
        binding = CapabilityBinding(base_save.definition, save, supports_context=True)
        with tempfile.TemporaryDirectory(prefix="dagent-distill-") as temp:
            draft = Path(temp)
            workspace_path = str(draft)
            owner_paths = RuntimePaths.current(owner.workspace, owner.runtime_directory)
            runtime_directory = str(owner_paths.root / "distillations" / run_id)
            sources = {run.run_id: run for run in trigger.runs
                       if run.state.workspace_path is not None}
            limits = config.limits or SkillStorageLimits()
            def draft_path(value: str) -> Path:
                path = (draft / value).resolve()
                if not _is_relative_to(path, draft):
                    raise SkillStoreError("Draft destination must stay inside the distillation workspace.")
                return path
            @tool
            def stage_existing_skill(skill_name: str, dest_dir: str) -> str:
                """Copy an existing skill and its linked binary files into a draft directory."""
                view = read_store.view(skill_name)
                destination = draft_path(dest_dir)
                if destination.exists():
                    raise SkillStoreError("Draft destination already exists.")
                metadata = dict(view.metadata, name=view.name)
                if view.category:
                    metadata["category"] = view.category
                else:
                    metadata.pop("category", None)
                files = {"SKILL.md": _format_skill_markdown(metadata, view.content).encode("utf-8")}
                for paths in view.linked_files.values():
                    for file_path in paths:
                        if Path(file_path).is_absolute() or ".." in Path(file_path).parts:
                            raise SkillStoreError("Unsafe linked skill path.")
                        files[file_path] = read_store.read_bytes(skill_name, file_path, max_bytes=limits.max_binary_file_bytes).data
                for file_path, data in files.items():
                    path = destination / file_path
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                return str(destination)
            @tool
            def import_source_file(source_run_id: str, source_path: str, dest_path: str) -> str:
                """Copy a source workspace file into the distillation draft workspace."""
                source_run = sources.get(source_run_id)
                if source_run is None:
                    raise SkillStoreError("Source run has no workspace.")
                if source_run.plan is None:
                    raise SkillStoreError("Source file imports require the source run's frozen runtime plan.")
                source_root = Path(source_run.state.workspace_path).resolve()
                source = source_root / source_path
                if source.is_symlink() or not _is_relative_to(source, source_root):
                    raise SkillStoreError("Source must be a regular workspace file.")
                source_paths = RuntimePaths.current(source_root, source_run.plan.runtime_directory)
                if any(_is_relative_to(source, path) for path in (source_paths.logical_root, source_paths.root)):
                    raise SkillStoreError("Runtime files cannot be imported as skill assets.")
                data = _read_limited(source, limits.max_binary_file_bytes)
                destination = draft_path(dest_path)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
                return str(destination)
            tools = [binding, stage_existing_skill]
            if config.allow_source_workspace_read and sources:
                tools.append(import_source_file)
            child = Runner(workspace=draft, runtime_directory=runtime_directory,
                           provider=config.provider or owner.runtime.provider,
                           skill_store=read_store, capabilities=tools, profile_root=owner.profile_root,
                           image_input_policy=owner.image_input_policy)
            allowed = {"tool.read_file", "tool.write_file", "tool.edit_file", "tool.list_files", "tool.grep", "tool.read_image",
                       "skill.list", "skill.view", "skill.save", "tool.stage_existing_skill", "tool.import_source_file"}
            if config.allow_shell:
                allowed.add("tool.shell")
            capabilities = [definition.id for definition in child.capabilities if definition.id in allowed]
            briefing = _briefing(trigger, config.max_evidence_chars)
            if config.allow_source_workspace_read:
                briefing += "\n\nSource workspaces: " + json.dumps({
                    key: str(Path(value.state.workspace_path).resolve()) for key, value in sources.items()})
            with run_cancellation_context(cancel):
                result = await asyncio.wait_for(child.run(ToolAgent(profile=config.profile, max_steps=config.max_steps,
                    capabilities=capabilities, review="fast"), input=briefing, run_id=run_id, workspace_path=draft),
                    timeout=config.timeout_seconds)
        status = "failed" if result.status != "completed" else "saved" if records else "no_action"
        return SkillDistillationResult(distillation_run_id=run_id, source_run_ids=tuple(run.run_id for run in trigger.runs),
            status=status, assessment=trigger.assessment, records=tuple(records), usage=result.usage,
            conversation=result.conversation, trace=result.trace, output_text=result.output_text,
            workspace_path=workspace_path, runtime_directory=runtime_directory,
            error=str(result.error) if result.error else None)
    except asyncio.CancelledError:
        cancel.set()
        return SkillDistillationResult(distillation_run_id=run_id, source_run_ids=tuple(run.run_id for run in trigger.runs),
            status="cancelled", assessment=trigger.assessment, records=tuple(records),
            workspace_path=workspace_path, runtime_directory=runtime_directory)
    except Exception as exc:
        cancel.set()
        return SkillDistillationResult(distillation_run_id=run_id, source_run_ids=tuple(run.run_id for run in trigger.runs),
            status="failed", assessment=trigger.assessment, records=tuple(records), error=f"{type(exc).__name__}: {exc}",
            workspace_path=workspace_path, runtime_directory=runtime_directory)
    finally:
        if child is not None:
            child.close()
        _IN_SKILL_DISTILLATION.reset(token)


class _SkillDistillationController:
    """Execution state owned by one Runner; all work starts in a fresh Context."""

    def __init__(self, owner: Runner, config: SkillDistillationConfig | None) -> None:
        self.owner, self.config = owner, config
        self.tasks: dict[asyncio.Task, threading.Event] = {}
        self.completed: deque[SkillDistillationResult] = deque(maxlen=max(64, (config.max_pending if config else 16) * 4))
        self.seen: OrderedDict[str, None] = OrderedDict()
        self._loop = None
        self._semaphores: dict[int, asyncio.Semaphore] = {}
        if config is not None:
            self.validate_target(config)

    def validate_target(self, config: SkillDistillationConfig) -> None:
        if config.dispatch is None and config.store is None and config.save_root is None and not self.owner._explicit_skill_target:
            raise ValueError("Skill distillation requires an explicit store, save_root or managed_skill_root.")
        if (config.dispatch is None and config.store is None and config.save_root is None
                and type(self.owner._skill_store) is not SkillStore
                and (config.limits is not None or config.write_validator is not None)):
            raise ValueError("Configure limits and write_validator on the custom skill store.")

    def start(self, coroutine, cancel: threading.Event) -> asyncio.Task:
        task = Context().run(asyncio.create_task, coroutine)
        self.tasks[task] = cancel
        def done(completed):
            self.tasks.pop(completed, None)
            if not completed.cancelled():
                completed.exception()
        task.add_done_callback(done)
        return task

    def semaphore(self, config: SkillDistillationConfig) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._loop = loop
            self._semaphores.clear()
        if config.max_concurrency not in self._semaphores:
            self._semaphores[config.max_concurrency] = asyncio.Semaphore(config.max_concurrency)
        return self._semaphores[config.max_concurrency]

    async def finish(self, result: SkillDistillationResult, config: SkillDistillationConfig) -> None:
        if config.on_finished is not None:
            try:
                await _callback(config.on_finished, result)
            except Exception:
                _LOG.exception("Skill distillation completion callback failed")
        if not self.owner._closed:
            self.completed.append(result)

    def automatic(self, result: RunResult) -> None:
        config = self.config
        if config is None or self.owner._closed or _IN_SKILL_DISTILLATION.get() or result.status != "completed" or result.run_id in self.seen:
            return
        try:
            assessment = evaluate_distillation_signals(result, policy=config.policy)
            if not assessment.should_distill:
                return
            self.seen[result.run_id] = None
            if len(self.seen) > 256:
                self.seen.popitem(last=False)
            if len(self.tasks) >= config.max_concurrency + config.max_pending:
                _LOG.warning("Skill distillation queue is full; skipping run %s", result.run_id)
                self.completed.append(SkillDistillationResult(distillation_run_id=f"distill_{uuid4().hex}",
                    source_run_ids=(result.run_id,), status="skipped", assessment=assessment, error="Distillation queue is full."))
                return
            trigger = SkillDistillationTrigger((result,), assessment)
            cancel = threading.Event()
            async def execute():
                try:
                    if config.signal_filter is not None and not await _callback(
                        lambda value: config.signal_filter(value.runs, value.assessment), trigger
                    ):
                        await self.finish(SkillDistillationResult(distillation_run_id=f"distill_{uuid4().hex}",
                            source_run_ids=(result.run_id,), status="skipped", assessment=assessment), config)
                        return
                    if config.dispatch is not None:
                        await _callback(config.dispatch, trigger)
                        return
                    async with self.semaphore(config):
                        outcome = await execute_distillation(self.owner, trigger, config, cancel)
                        await self.finish(outcome, config)
                except asyncio.CancelledError:
                    cancel.set()
                except Exception:
                    _LOG.exception("Background skill distillation failed for run %s", result.run_id)
            self.start(execute(), cancel)
        except Exception:
            _LOG.exception("Skill distillation signal assessment failed for run %s", result.run_id)

    async def distill(self, runs, *, feedback=None, extra_evidence=None, config=None, policy=None,
                      force=False, provider=None, save_root=None, store=None) -> SkillDistillationResult:
        values = _runs_tuple(runs)
        config = config or self.config or SkillDistillationConfig()
        overrides = {}
        if provider is not None:
            overrides["provider"] = provider
        if save_root is not None:
            overrides.update(save_root=save_root, store=None)
        if store is not None:
            if save_root is not None:
                raise ValueError("Pass store or save_root, not both.")
            overrides.update(store=store, save_root=None)
        if overrides:
            config = replace(config, **overrides)
        if config.dispatch is not None:
            raise ValueError("distill_skills executes directly; use a config without dispatch.")
        self.validate_target(config)
        assessment = evaluate_distillation_signals(values, policy=policy or config.policy,
                                                   feedback=feedback, extra_evidence=extra_evidence)
        if _IN_SKILL_DISTILLATION.get() or (not force and not assessment.should_distill):
            return SkillDistillationResult(distillation_run_id=f"distill_{uuid4().hex}",
                source_run_ids=tuple(run.run_id for run in values), status="skipped", assessment=assessment)
        eligible = values if force else tuple(run for run in values if run.run_id in assessment.eligible_run_ids)
        trigger = SkillDistillationTrigger(eligible, assessment, feedback, extra_evidence)
        cancel = threading.Event()
        async def execute():
            if not force and config.signal_filter is not None and not await _callback(
                lambda value: config.signal_filter(value.runs, value.assessment), trigger
            ):
                outcome = SkillDistillationResult(distillation_run_id=f"distill_{uuid4().hex}",
                    source_run_ids=tuple(run.run_id for run in values), status="skipped", assessment=assessment)
                await self.finish(outcome, config)
                return outcome
            async with self.semaphore(config):
                outcome = await execute_distillation(self.owner, trigger, config, cancel)
                await self.finish(outcome, config)
                return outcome
        return await self.start(execute(), cancel)

    async def wait(self, timeout: float | None = None) -> tuple[SkillDistillationResult, ...]:
        pending = set(self.tasks)
        if pending:
            _, remaining = await asyncio.wait(pending, timeout=timeout)
            if remaining:
                raise TimeoutError("Skill distillation tasks are still running.")
        results = tuple(self.completed)
        self.completed.clear()
        return results

    def close(self) -> None:
        for task, cancel in tuple(self.tasks.items()):
            cancel.set()
            task.cancel()
        self.tasks.clear()
        self.completed.clear()

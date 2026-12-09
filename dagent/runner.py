"""Runner-owned runtime facade for the public SDK."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import aclosing, contextmanager, nullcontext, suppress
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any, Literal, cast

from dagent.schemas.images import ImageInputPolicy, ImageModelPolicy
from dagent.capabilities.images import (
    image_policy_context, configured_image_policy, current_image_policy,
    effective_image_model_policy, frozen_image_model_policy_context,
)
from dagent.capabilities.image_store import ImageStore, image_store_context, image_resource_context

from dagent.agent import AutoAgent, CapabilityRef, DagAgent, ToolAgent, validate_agent_name
from dagent.capabilities import CapabilityToolAdapter, CapabilityToolset, create_default_capability_catalog
from dagent.capabilities.boundaries import infer_capability_boundary
from dagent.capabilities.cancellation import run_cancellation_context, current_run_cancellation_event
from dagent.capabilities.catalog import CapabilityHandler
from dagent.capabilities.decorator import CapabilityBinding
from dagent.capabilities.mcp import MCPCapabilityProvider, MCPServerManager
from dagent.capabilities.mcp.config import (
    MCPStdioStderr,
    validate_mcp_stdio_stderr,
)
from dagent.capabilities.providers import (
    AgentCapabilityProvider,
    AgentNodeSessionStore,
)
from dagent.capabilities.python_tools import (
    load_python_tool_sources,
)
from dagent.capabilities.sandbox import (
    SandboxExecutionError,
    SandboxSession,
    sandbox_status,
)
from dagent.capabilities.sandbox_context import (
    run_execution_context,
    sandbox_session_context,
)
from dagent.capabilities.skills import (
    SkillStore, SkillStoreProtocol, MutableSkillStoreProtocol, SkillStoreError, SkillStorageLimits,
    SkillWriteValidator, SkillEntry, SkillsCapabilityProvider, visible_skills,
    _FallbackSkillStoreView, builtin_skill_dir,
)
from dagent.capabilities.toolsets import BUILTIN_CAPABILITY_IDS
from dagent.capabilities.workspace import workspace_context
from dagent.capabilities.tools.runtime_paths import RuntimePaths, runtime_storage_context
from dagent.dag_builder import Dag
from dagent.config import (
    DEFAULT_RUNS_DIR,
    UserPythonToolConfig,
    load_config,
    resolve_config_path,
    resolve_config_relative_path,
    resolve_run_workspace_root,
)
from dagent.harness_runtime import (
    CapabilityScope,
    CapabilityExecutor,
    DAGAgent as RuntimeDAGAgent,
    DAGAgentLoop,
    DAGExecutor,
    HarnessRuntime,
    ToolAgent as RuntimeToolAgent,
    ToolAgentLoop,
    ValidatorAgent,
)
from dagent.harness_runtime.artifacts import ArtifactUpload, conversation_workspace
from dagent.harness_runtime.execution_usage import (
    ExecutionUsageTracker,
    execution_usage_scope,
)
from dagent.harness_runtime.conversation_changes import (
    ConversationChangePublisher, conversation_change_scope,
    current_changes, publish_messages,
)
from dagent.schemas.streaming import StreamPersistenceOptions
from dagent.harness_runtime.stream_delivery import StreamDelivery, PersistenceDeliveryError
from dagent.harness_runtime.context import ContextAssembler
from dagent.harness_runtime.dag_design import design_dag as design_dag_candidate
from dagent.harness_runtime.planner_skill import load_dag_generation_skill
from dagent.harness_runtime.skill_distillation import (
    SkillDistillationConfig, SkillDistillationResult, _SkillDistillationController,
)
from dagent.schemas.skill_distillation import SkillDistillationPolicy
from dagent.harness_runtime.steering import (
    RunSteeringControl,
    run_steering_context,
)
from dagent.harness_runtime.tool_agent import (
    LoopEventHandler,
    TokenHandler,
    ToolResultStorageFailure,
    ToolContextFailure,
)
from dagent.profiles import AgentProfile, ProfileStore, load_builtin_profile
from dagent.providers import ChatProvider, OpenAICompatibleProvider
from dagent.result import (
    CapabilityCallCompletedData,
    CapabilityCallFailedData,
    CapabilityCallStartedData,
    ContextCompactionFinishedData,
    ContextCompactionStartedData,
    ResultStorageWarningData,
    DagUpdatedData,
    ResponseFinishedData,
    ResponseDiscardedData,
    ResponseStartedData,
    ReviewRequiredData,
    RunExecutionError,
    RunFailedData,
    RunFinishedData,
    RunResult,
    RunStartedData,
    RunStreamEvent,
    SteerAppliedData,
    SteerDiscardedData,
    SteerQueuedData,
    TextDeltaData,
    TraceUpdatedData,
    ValidationPassedData,
    ValidationRetryData,
    ValidationStartedData,
)
from dagent.review import ReviewDecision, ReviewLevel
from dagent.steering import RunNotActiveError, RunNotSteerableError, SteerReceipt
from dagent.schemas import (
    Boundary,
    CapabilityDefinition,
    CapabilityInvocation,
    CapabilityResult,
    ConversationState,
    ContextPolicy,
    ContextUsage,
    DAG,
    DAGDesignResult,
    DAGDesignSelection,
    DAGSpec,
    ExecutionUsage,
    MCPServerRegistrationResult,
    MCPServerSnapshot,
    MCPToolSnapshot,
    PendingReview,
    PlannerFrontend,
    PlannerSkillSnapshot,
    PythonToolRegistrationResult,
    PythonToolSourceRegistrationStatus,
    RunnerCatalogView,
    RunExecution,
    ResolvedRunPlan,
    RunCapabilityScope,
    RunCheckpoint,
    RunState,
    RunTrace,
    ResultStoragePolicy,
    SandboxConfig,
    ValidationIssue,
    ValidationResult,
    iter_dag_invocations,
)
from dagent.schemas.run_id import validate_run_id
from dagent.schemas.common import (
    RiskLevel,
    validate_extra_system_prompt,
    validate_runtime_directory,
)
from dagent.state.prompt_builder import PromptSkill
from dagent.harness_runtime.user_interactions import InteractionControl, interaction_scope
from dagent.user_interactions import (
    UserInteractionOptions, UserInteractionFatalError, UserInteractionResponseRejected,
    UserInteractionUnsupported,
)
from dagent.schemas.user_interactions import (
    UserInteractionAnswer, UserInteractionAbandonment, UserInteractionResponse,
)

RunTarget = AutoAgent | ToolAgent | DagAgent | Dag | DAGSpec
_DEFAULT_RUNNER_WORKSPACE = Path.home() / ".dagent"
_DEFAULT_RUNTIME_DIRECTORY = ".runtime"
_UNSET_MODEL_LIMIT = object()
_INHERIT_RETAINED_RUNS = object()


@dataclass(frozen=True)
class _ResolvedRuntime:
    runtime: HarnessRuntime
    capability_ids: tuple[str, ...]
    skill_ids: tuple[str, ...]


_INHERIT_IMAGE_POLICY = object()
_INHERIT_SKILLS = object()


class Runner:
    """Owns runtime state, capability catalog, and execution dispatch."""

    def __init__(
        self,
        *,
        workspace: str | Path = _DEFAULT_RUNNER_WORKSPACE,
        runtime_directory: str | Path = _DEFAULT_RUNTIME_DIRECTORY,
        provider: ChatProvider | None = None,
        capabilities: Iterable[CapabilityBinding] = (),
        validator: str | AgentProfile | ValidatorAgent | None = None,
        skill_roots: list[str | Path] | None = None,
        managed_skill_root: str | Path | None = None,
        skill_store: SkillStoreProtocol | None = None,
        skill_shadow_managed: bool = False,
        skill_limits: SkillStorageLimits | None = None,
        skill_write_validator: SkillWriteValidator | None = None,
        skill_authoring: bool = False,
        skill_authoring_risk: RiskLevel = "high",
        skill_prompt_selector: Callable[[Sequence[SkillEntry]], Sequence[PromptSkill]] | None = None,
        skill_distillation: SkillDistillationConfig | None = None,
        mcp_servers: dict[str, dict[str, Any]] | None = None,
        profile_root: str | Path | None = None,
        sandbox: SandboxConfig | None = None,
        planner_frontend: PlannerFrontend = "typed_spec",
        mcp_stdio_stderr: MCPStdioStderr = "discard",
        result_storage_policy: ResultStoragePolicy | None = None,
        image_input_policy: ImageInputPolicy | None = None,
        extra_system_prompt: str | None = None,
        context_observability: bool = False,
        max_retained_runs: int | None = None,
    ) -> None:
        if max_retained_runs is not None and (type(max_retained_runs) is not int or max_retained_runs < 0):
            raise ValueError("max_retained_runs must be a nonnegative integer or None.")
        self.max_retained_runs = max_retained_runs
        self._used_run_ids: set[str] = set()
        self._retained_run_ids: OrderedDict[str, None] = OrderedDict()
        self._agent_session_stores: dict[str, AgentNodeSessionStore] = {}
        self.workspace = Path(workspace)
        self.runtime_directory = validate_runtime_directory(runtime_directory)
        self.profile_root = Path(profile_root) if profile_root is not None else None
        self.sandbox = sandbox or SandboxConfig()
        self._mcp_stdio_stderr = validate_mcp_stdio_stderr(mcp_stdio_stderr)
        self.result_storage_policy = result_storage_policy or ResultStoragePolicy()
        self.image_input_policy = image_input_policy
        self._image_stores: dict[str, ImageStore] = {}
        self.context_observability = context_observability
        self.extra_system_prompt = extra_system_prompt
        if planner_frontend not in {"typed_spec", "sdk_builder"}:
            raise ValueError(
                "planner_frontend must be 'typed_spec' or 'sdk_builder'."
            )
        planner_skill = (
            load_dag_generation_skill()
            if planner_frontend == "sdk_builder"
            else None
        )
        self._closed = False
        if skill_store is not None and (skill_roots is not None or managed_skill_root is not None
                or skill_shadow_managed or skill_limits is not None or skill_write_validator is not None):
            raise ValueError("skill_store cannot be combined with local skill store configuration.")
        if skill_store is not None and not isinstance(skill_store, SkillStoreProtocol):
            raise TypeError("skill_store must implement SkillStoreProtocol.")
        self._skill_store = skill_store if skill_store is not None else SkillStore(
            skill_roots, managed_root=managed_skill_root, shadow_managed=skill_shadow_managed,
            limits=skill_limits, write_validator=skill_write_validator)
        self._explicit_skill_target = managed_skill_root is not None or isinstance(skill_store, MutableSkillStoreProtocol)
        self.skill_authoring = skill_authoring
        self.skill_authoring_risk = skill_authoring_risk
        self.skill_prompt_selector = skill_prompt_selector
        read_store = self._skill_store
        if skill_authoring:
            read_store = _FallbackSkillStoreView(read_store, SkillStore([builtin_skill_dir("skill-creator")]))
        self._skill_provider = SkillsCapabilityProvider(store=self._skill_store, read_store=read_store,
            enable_authoring=skill_authoring, authoring_risk=skill_authoring_risk)
        self.skill_distillation = skill_distillation
        self._registered_agent_configs: dict[str, ToolAgent] = {}
        self._registered_agent_runtime_configs: dict[str, dict[str, Any]] = {}
        self._run_checkpoints: dict[str, RunCheckpoint] = {}
        self._persistent_deliveries: dict[str, StreamDelivery] = {}
        self._active_run_tasks: dict[str, asyncio.Task[RunResult] | asyncio.Task[None]] = {}
        self._active_run_cancellation_events: dict[str, threading.Event] = {}
        self._active_run_steering_controls: dict[str, RunSteeringControl] = {}
        self._interaction_controls: dict[str, InteractionControl] = {}
        self._consumed_review_ids: set[str] = set()
        self._mcp_server_capability_ids: dict[str, tuple[str, ...]] = {}
        self._mcp_server_managers: dict[str, Any] = {}
        initial_capabilities = list(capabilities)
        self._local_tool_binding_ids: set[str] = set()
        self._runtime = _create_runtime(
            workspace=self.workspace,
            runtime_directory=self.runtime_directory,
            provider=provider,
            capabilities=initial_capabilities,
            validator=validator,
            skills_provider=self._skill_provider,
            skill_prompt_selector=self.skill_prompt_selector,
            profile_root=self.profile_root,
            planner_frontend=planner_frontend,
            planner_skill=planner_skill,
            result_storage_policy=self.result_storage_policy,
            extra_system_prompt=self.extra_system_prompt,
            context_observability=self.context_observability,
        )
        self._distillation = _SkillDistillationController(self, skill_distillation)
        self._local_tool_binding_ids.update(
            _capability_parts(capability)[0].id
            for capability in initial_capabilities
        )
        try:
            for name, config in dict(mcp_servers or {}).items():
                self._add_mcp_server(name, config)
        except Exception:
            self.close()
            raise

    @classmethod
    def from_config(
        cls,
        path: str | Path | None = None,
        *,
        workspace: str | Path = _DEFAULT_RUNNER_WORKSPACE,
        runtime_directory: str | Path = _DEFAULT_RUNTIME_DIRECTORY,
        capabilities: Iterable[CapabilityBinding] = (),
        validator: str | AgentProfile | ValidatorAgent | None = None,
        skill_roots: list[str | Path] | None = None,
        managed_skill_root: str | Path | None = None,
        skill_store: SkillStoreProtocol | None = None,
        skill_shadow_managed: bool = False,
        skill_limits: SkillStorageLimits | None = None,
        skill_write_validator: SkillWriteValidator | None = None,
        skill_authoring: bool = False,
        skill_authoring_risk: RiskLevel = "high",
        skill_prompt_selector: Callable[[Sequence[SkillEntry]], Sequence[PromptSkill]] | None = None,
        skill_distillation: SkillDistillationConfig | None = None,
        mcp_servers: dict[str, dict[str, Any]] | None = None,
        profile_root: str | Path | None = None,
        sandbox: SandboxConfig | None = None,
        planner_frontend: PlannerFrontend | None = None,
        mcp_stdio_stderr: MCPStdioStderr = "discard",
        result_storage_policy: ResultStoragePolicy | None = None,
        image_input_policy: ImageInputPolicy | None = None,
        extra_system_prompt: str | None = None,
        context_observability: bool = False,
        max_retained_runs: int | None = None,
    ) -> "Runner":
        config_path = resolve_config_path(path)
        config = load_config(config_path)
        resolved_mcp_servers = dict(config.mcp_servers)
        if mcp_servers is not None:
            resolved_mcp_servers.update(mcp_servers)
        resolved_validator = validator
        if resolved_validator is None and config.enable_result_validation:
            resolved_validator = "validator_agent"
        resolved_profile_root = (
            Path(profile_root)
            if profile_root is not None
            else resolve_config_relative_path(config.profiles.directory, config_path)
        )
        return cls(
            workspace=workspace,
            runtime_directory=runtime_directory,
            provider=OpenAICompatibleProvider(config.provider),
            capabilities=capabilities,
            validator=resolved_validator,
            skill_roots=skill_roots,
            managed_skill_root=managed_skill_root, skill_store=skill_store,
            skill_shadow_managed=skill_shadow_managed, skill_limits=skill_limits,
            skill_write_validator=skill_write_validator, skill_authoring=skill_authoring,
            skill_authoring_risk=skill_authoring_risk, skill_prompt_selector=skill_prompt_selector,
            skill_distillation=skill_distillation,
            mcp_servers=resolved_mcp_servers,
            profile_root=resolved_profile_root,
            sandbox=sandbox or config.sandbox,
            planner_frontend=planner_frontend or config.planner_frontend,
            mcp_stdio_stderr=mcp_stdio_stderr,
            result_storage_policy=result_storage_policy,
            image_input_policy=image_input_policy,
            extra_system_prompt=extra_system_prompt,
            context_observability=context_observability,
            max_retained_runs=max_retained_runs,
        )

    @property
    def runtime(self) -> HarnessRuntime:
        return self._runtime

    @property
    def capabilities(self) -> list[CapabilityDefinition]:
        return self._runtime.capability_catalog.list(enabled_only=True)

    @property
    def extra_system_prompt(self) -> str | None:
        return self._extra_system_prompt

    @extra_system_prompt.setter
    def extra_system_prompt(self, value: str | None) -> None:
        validated = validate_extra_system_prompt(value)
        self._extra_system_prompt = validated
        runtime = getattr(self, "_runtime", None)
        if runtime is not None:
            runtime.tool_agent.extra_system_prompt = validated
            runtime.dag_agent.extra_system_prompt = validated
            runtime.dag_agent.loop.dag_executor.extra_system_prompt = validated

    def close(self) -> None:
        if self._closed:
            return
        self._distillation.close()
        for control in tuple(self._interaction_controls.values()):
            control.close("runner_closed")
        self._interaction_controls.clear()
        for delivery in self._persistent_deliveries.values():
            delivery.close()
        self._persistent_deliveries.clear()
        for event in self._active_run_cancellation_events.values():
            event.set()
        for task in self._active_run_tasks.values():
            task.cancel()
        self._active_run_tasks.clear()
        self._active_run_cancellation_events.clear()
        for control in self._active_run_steering_controls.values():
            control.close("runner_closed")
        self._active_run_steering_controls.clear()
        self._runtime.capability_catalog.shutdown()
        self._run_checkpoints.clear()
        self._retained_run_ids.clear()
        self._used_run_ids.clear()
        self._agent_session_stores.clear()
        self._consumed_review_ids.clear()
        self._mcp_server_capability_ids.clear()
        self._mcp_server_managers.clear()
        self._closed = True

    def derive(
        self,
        *,
        workspace: str | Path | None = None,
        runtime_directory: str | Path | None = None,
        provider: ChatProvider | None = None,
        capabilities: Iterable[CapabilityBinding] = (),
        validator: str | AgentProfile | ValidatorAgent | None = None,
        enable_validation: bool | None = None,
        max_validation_retries: int | None = None,
        skill_roots: list[str | Path] | None = None,
        managed_skill_root: str | Path | None | object = _INHERIT_SKILLS,
        skill_store: SkillStoreProtocol | None | object = _INHERIT_SKILLS,
        skill_shadow_managed: bool | object = _INHERIT_SKILLS,
        skill_limits: SkillStorageLimits | None | object = _INHERIT_SKILLS,
        skill_write_validator: SkillWriteValidator | None | object = _INHERIT_SKILLS,
        skill_authoring: bool | object = _INHERIT_SKILLS,
        skill_authoring_risk: RiskLevel | object = _INHERIT_SKILLS,
        skill_prompt_selector: Callable[[Sequence[SkillEntry]], Sequence[PromptSkill]] | None | object = _INHERIT_SKILLS,
        skill_distillation: SkillDistillationConfig | None | object = _INHERIT_SKILLS,
        mcp_servers: dict[str, dict[str, Any]] | None = None,
        profile_root: str | Path | None = None,
        sandbox: SandboxConfig | None = None,
        planner_frontend: PlannerFrontend | None = None,
        mcp_stdio_stderr: MCPStdioStderr | None = None,
        result_storage_policy: ResultStoragePolicy | None = None,
        image_input_policy: ImageInputPolicy | None = None,
        agents: Iterable[ToolAgent] = (),
        inherit_local_tools: bool = False,
        exclude_local_tool_ids: Iterable[str] = (),
        max_retained_runs: int | None | object = _INHERIT_RETAINED_RUNS,
    ) -> "Runner":
        """Create an independent runner with explicit runtime overlays."""

        self._ensure_open()
        overlay_capabilities = list(capabilities)
        if inherit_local_tools:
            overlay_capabilities = [
                *self._local_tool_bindings(exclude_ids=exclude_local_tool_ids),
                *overlay_capabilities,
            ]
        resolved_provider = provider or self._runtime.provider
        resolved_profile_root = (
            Path(profile_root)
            if profile_root is not None
            else self.profile_root
        )
        local_override = skill_roots is not None or managed_skill_root is not _INHERIT_SKILLS
        selected_store = self._skill_store if skill_store is _INHERIT_SKILLS else skill_store
        if local_override and skill_store is _INHERIT_SKILLS:
            selected_store = None
        if selected_store is None or isinstance(selected_store, SkillStore):
            local = selected_store if isinstance(selected_store, SkillStore) else (
                self._skill_store if isinstance(self._skill_store, SkillStore) else None)
            skill_options = dict(
                skill_roots=list(local.roots) if local else None,
                managed_skill_root=local.managed_root if local else None,
                skill_shadow_managed=local.shadow_managed if local else False,
                skill_limits=local.limits if local and local._explicit_limits else None,
                skill_write_validator=local.write_validator if local else None,
            )
        else:
            skill_options = {"skill_store": selected_store}
        if skill_roots is not None:
            skill_options["skill_roots"] = list(skill_roots)
        for key, value in (("managed_skill_root", managed_skill_root), ("skill_shadow_managed", skill_shadow_managed),
                           ("skill_limits", skill_limits), ("skill_write_validator", skill_write_validator)):
            if value is not _INHERIT_SKILLS:
                skill_options[key] = value
        resolved_validator = validator
        if resolved_validator is None and self._runtime.enable_validation:
            resolved_validator = (
                self._runtime.validator
                if resolved_provider is self._runtime.provider
                else "validator_agent"
            )
        derived = Runner(
            workspace=self._runtime.capability_catalog.workspace_root if workspace is None else workspace,
            runtime_directory=(
                self.runtime_directory
                if runtime_directory is None
                else runtime_directory
            ),
            provider=resolved_provider,
            capabilities=overlay_capabilities,
            validator=resolved_validator,
            **skill_options,
            skill_authoring=self.skill_authoring if skill_authoring is _INHERIT_SKILLS else skill_authoring,
            skill_authoring_risk=self.skill_authoring_risk if skill_authoring_risk is _INHERIT_SKILLS else skill_authoring_risk,
            skill_prompt_selector=self.skill_prompt_selector if skill_prompt_selector is _INHERIT_SKILLS else skill_prompt_selector,
            skill_distillation=self.skill_distillation if skill_distillation is _INHERIT_SKILLS else skill_distillation,
            mcp_servers=mcp_servers,
            profile_root=resolved_profile_root,
            sandbox=sandbox if sandbox is not None else self.sandbox.model_copy(deep=True),
            planner_frontend=(
                planner_frontend
                if planner_frontend is not None
                else self._runtime.dag_agent.loop.planner_frontend
            ),
            mcp_stdio_stderr=(
                mcp_stdio_stderr
                if mcp_stdio_stderr is not None
                else self._mcp_stdio_stderr
            ),
            result_storage_policy=(
                result_storage_policy or self.result_storage_policy
            ),
            image_input_policy=image_input_policy or self.image_input_policy,
            extra_system_prompt=self.extra_system_prompt,
            context_observability=self.context_observability,
            max_retained_runs=(self.max_retained_runs if max_retained_runs is _INHERIT_RETAINED_RUNS
                               else cast(int | None, max_retained_runs)),
        )
        if skill_store is _INHERIT_SKILLS and managed_skill_root is _INHERIT_SKILLS:
            derived._explicit_skill_target = self._explicit_skill_target
        try:
            derived.runtime.max_validation_retries = (
                self._runtime.max_validation_retries
                if max_validation_retries is None
                else max_validation_retries
            )
            if enable_validation is not None:
                derived.enable_validation = enable_validation
            elif not self._runtime.enable_validation:
                derived.enable_validation = False
            for agent in agents:
                derived.add_agent(agent)
        except Exception:
            derived.close()
            raise
        return derived

    def add_tool(self, capability: CapabilityBinding) -> CapabilityDefinition:
        """Register a single ``@dagent.tool`` binding."""

        self._ensure_open()
        definition = _register_capability(self._runtime, capability)
        self._local_tool_binding_ids.add(definition.id)
        self._refresh_registered_agent_runtime_configs()
        return definition

    def add_tools(self, capabilities: Iterable[CapabilityBinding]) -> list[CapabilityDefinition]:
        """Register ``@dagent.tool`` bindings as one atomic batch."""

        self._ensure_open()
        definitions = self._add_tools(capabilities, refresh=True)
        self._local_tool_binding_ids.update(definition.id for definition in definitions)
        return definitions

    def reload_tools(
        self,
        groups: Mapping[str, Iterable[CapabilityBinding]],
        *,
        replace_ids: Iterable[str],
    ) -> tuple[dict[str, list[CapabilityDefinition]], dict[str, str]]:
        """Rebuild caller-managed Python tool groups without treating removals as user deletion."""

        replace_id_set = self._validate_reload_tool_replace_ids(replace_ids)
        for capability_id in replace_id_set:
            self._runtime.capability_catalog.delete(capability_id)
            self._local_tool_binding_ids.discard(capability_id)
        registered: dict[str, list[CapabilityDefinition]] = {}
        errors: dict[str, str] = {}
        for group_id, capabilities in groups.items():
            try:
                definitions = self._add_tools(capabilities, refresh=False)
                registered[group_id] = definitions
                self._local_tool_binding_ids.update(definition.id for definition in definitions)
            except Exception as exc:
                errors[group_id] = str(exc)
        self._runtime.refresh_toolsets()
        errors.update(self._refresh_registered_agent_runtime_configs(collect_errors=True))
        return registered, errors

    def _validate_reload_tool_replace_ids(self, replace_ids: Iterable[str]) -> set[str]:
        self._ensure_open()
        catalog = self._runtime.capability_catalog
        replace_id_set = set(replace_ids)
        for capability_id in replace_id_set:
            definition = catalog.get(capability_id)
            if definition is None:
                continue
            if definition.kind != "tool":
                raise ValueError("reload_tools can only replace tool capabilities.")
            if capability_id in BUILTIN_CAPABILITY_IDS:
                raise ValueError(f"reload_tools cannot replace built-in capability '{capability_id}'.")
        return replace_id_set

    def reload_python_tool_sources(
        self,
        configs: Iterable[UserPythonToolConfig],
        *,
        user_config_dir: str | Path,
        managed_root: str | Path | None = None,
        replace_ids: Iterable[str],
    ) -> PythonToolRegistrationResult:
        """Load configured Python tool sources and rebuild their registered groups."""

        replace_id_set = self._validate_reload_tool_replace_ids(replace_ids)
        load_result = load_python_tool_sources(
            configs,
            user_config_dir=Path(user_config_dir),
            managed_root=None if managed_root is None else Path(managed_root),
        )
        groups = {
            status.config.id: status.bindings
            for status in load_result.statuses
            if status.error is None and status.config.enabled
        }
        registered, registration_errors = self.reload_tools(groups, replace_ids=replace_id_set)
        source_registration_errors = {
            source_id: error
            for source_id, error in registration_errors.items()
            if source_id in groups
        }
        capability_ids_by_source = {
            status.config.id: list(status.capability_ids)
            for status in load_result.statuses
        }
        for source_id in source_registration_errors:
            capability_ids_by_source[source_id] = []
        errors = {
            **load_result.errors,
            **registration_errors,
        }
        return PythonToolRegistrationResult(
            statuses=[
                PythonToolSourceRegistrationStatus(
                    source_id=status.config.id,
                    enabled=status.config.enabled,
                    capability_ids=capability_ids_by_source.get(status.config.id, []),
                    error=errors.get(status.config.id),
                )
                for status in load_result.statuses
            ],
            registered=registered,
            errors=errors,
            capability_ids_by_source=capability_ids_by_source,
        )

    def _add_tools(
        self,
        capabilities: Iterable[CapabilityBinding],
        *,
        refresh: bool,
    ) -> list[CapabilityDefinition]:
        bindings = list(capabilities)
        catalog = self._runtime.capability_catalog
        _validate_capability_binding_batch(catalog, bindings)
        registered_ids: list[str] = []
        definitions: list[CapabilityDefinition] = []
        try:
            for capability in bindings:
                registered = _register_capability_parts(catalog, capability)
                definition = capability.definition
                if registered:
                    registered_ids.append(definition.id)
                definitions.append(catalog.get(definition.id) or definition)
        except Exception:
            for capability_id in reversed(registered_ids):
                catalog.delete(capability_id)
            if refresh:
                self._runtime.refresh_toolsets()
                self._refresh_registered_agent_runtime_configs()
            raise
        if refresh:
            self._runtime.refresh_toolsets()
            self._refresh_registered_agent_runtime_configs()
        return definitions

    def validate_tools_registerable(
        self,
        capabilities: Iterable[CapabilityBinding],
        *,
        ignore_ids: Iterable[str] = (),
    ) -> None:
        """Validate a batch of tool bindings without mutating runtime state."""

        self._ensure_open()
        _validate_capability_binding_batch(
            self._runtime.capability_catalog,
            list(capabilities),
            ignore_ids=ignore_ids,
        )

    def add_agent(self, agent: ToolAgent) -> CapabilityDefinition:
        """Register a leaf ``ToolAgent`` as an ``agent.*`` capability."""

        self._ensure_open()
        return self._register_agent_capability(agent)

    def add_agents(self, agents: Iterable[ToolAgent]) -> list[CapabilityDefinition]:
        return [self.add_agent(agent) for agent in agents]

    def validate_agent_registration(self, agent: ToolAgent, *, replacing: bool = False) -> None:
        """Validate that a leaf ``ToolAgent`` can be registered without mutating runtime state."""

        self._ensure_open()
        self._validate_agent_registration(agent, replacing=replacing)

    def register_capability(
        self,
        definition: CapabilityDefinition,
        handler: CapabilityHandler,
        *,
        supports_context: bool = False,
    ) -> CapabilityDefinition:
        """Register a raw capability definition with an executable handler."""

        self._ensure_open()
        registered = self._runtime.register_capability(
            definition, handler, supports_context=supports_context
        )
        self._refresh_registered_agent_runtime_configs()
        return registered

    def validate_capability_registerable(self, definition: CapabilityDefinition) -> None:
        """Validate a raw capability definition without mutating runtime state."""

        self._ensure_open()
        self._runtime.capability_catalog.validate_registerable(definition)

    def validate_capability_refs(
        self,
        refs: Iterable[CapabilityRef] | None,
        *,
        allowed_kinds: Iterable[str] | None = None,
        allow_agents: bool = False,
        enabled_only: bool = True,
    ) -> ValidationResult:
        """Validate capability references without registering tools or agents."""

        self._ensure_open()
        issues: list[ValidationIssue] = []
        allowed_kind_set = None if allowed_kinds is None else set(allowed_kinds)
        refs_to_check = self._default_visible_capability_ids() if refs is None else refs
        for ref in refs_to_check:
            if isinstance(ref, CapabilityBinding):
                definition, handler, supports_context = _capability_parts(ref)
                capability_id = definition.id
                entry = self._runtime.capability_catalog.get_entry(capability_id)
                if entry is not None and not _entry_matches_binding(
                    entry,
                    definition,
                    handler,
                    supports_context,
                ):
                    issues.append(ValidationIssue(
                        message=(
                            f"Capability binding '{capability_id}' conflicts "
                            "with a registered capability."
                        ),
                        capability_id=capability_id,
                        code="binding_conflict",
                    ))
                    continue
                definition = None if entry is None else entry.definition
            elif isinstance(ref, str):
                capability_id = ref
                definition = self._runtime.capability_catalog.get(capability_id)
            else:
                issues.append(ValidationIssue(
                    message="Capability refs must be capability id strings or @dagent.tool bindings.",
                    code="invalid_ref_type",
                ))
                continue
            if definition is None:
                issues.append(ValidationIssue(
                    message=f"Capability '{capability_id}' is not registered.",
                    capability_id=capability_id,
                    code="unknown_capability",
                ))
                continue
            if enabled_only and not definition.enabled:
                issues.append(ValidationIssue(
                    message=f"Capability '{capability_id}' is disabled.",
                    capability_id=capability_id,
                    code="disabled_capability",
                ))
                continue
            if definition.kind == "agent" and not allow_agents:
                issues.append(ValidationIssue(
                    message=f"Capability '{capability_id}' is an agent capability.",
                    capability_id=capability_id,
                    code="agent_not_allowed",
                ))
                continue
            if allowed_kind_set is not None and definition.kind not in allowed_kind_set:
                issues.append(ValidationIssue(
                    message=f"Capability '{capability_id}' kind '{definition.kind}' is not allowed.",
                    capability_id=capability_id,
                    code="unsupported_kind",
                ))
        return ValidationResult(passed=not issues, issues=issues)

    def replace_capability(
        self,
        definition: CapabilityDefinition,
        handler: CapabilityHandler,
        *,
        supports_context: bool = False,
    ) -> CapabilityDefinition:
        """Replace an already-registered capability definition and handler."""

        self._ensure_open()
        replaced = self._runtime.replace_capability(
            definition, handler, supports_context=supports_context
        )
        self._local_tool_binding_ids.discard(definition.id)
        self._refresh_registered_agent_runtime_configs()
        return replaced

    def remove_capability(self, capability_id: str) -> None:
        """Remove a registered capability by id."""

        self._ensure_open()
        definition = self._runtime.capability_catalog.get(capability_id)
        if definition is not None and definition.kind != "agent":
            self._ensure_no_registered_agent_dependencies((capability_id,), f"remove capability '{capability_id}'")
        self._runtime.capability_catalog.delete(capability_id)
        self._local_tool_binding_ids.discard(capability_id)
        if definition is not None and definition.kind == "agent":
            name = capability_id.removeprefix("agent.")
            self._registered_agent_configs.pop(name, None)
            self._registered_agent_runtime_configs.pop(name, None)
            self._agent_session_stores.pop(name, None)
            self._runtime.refresh_toolsets()
            return
        self._runtime.refresh_toolsets()
        self._refresh_registered_agent_runtime_configs()

    def list_capabilities(
        self,
        *,
        kind: str | None = None,
        enabled_only: bool = False,
    ) -> list[CapabilityDefinition]:
        """List registered capability definitions."""

        return self._runtime.capability_catalog.list(kind=kind, enabled_only=enabled_only)  # type: ignore[arg-type]

    def _local_tool_bindings(self, *, exclude_ids: Iterable[str] = ()) -> list[CapabilityBinding]:
        catalog = self._runtime.capability_catalog
        excluded = set(exclude_ids)
        bindings: list[CapabilityBinding] = []
        for capability_id in sorted(self._local_tool_binding_ids - excluded):
            entry = catalog.get_entry(capability_id)
            if entry is None or entry.definition.kind not in {"tool", "skill"}:
                continue
            bindings.append(CapabilityBinding(
                definition=entry.definition,
                handler=entry.handler,
                supports_context=entry.supports_context,
            ))
        return bindings

    def catalog_view(
        self,
        *,
        kind: str | None = None,
        enabled_only: bool = False,
    ) -> RunnerCatalogView:
        """Return a read-only view of registered runtime capabilities."""

        return RunnerCatalogView(
            workspace_root=str(self._runtime.capability_catalog.workspace_root),
            capabilities=self.list_capabilities(kind=kind, enabled_only=enabled_only),
            mcp_servers=(
                self.list_mcp_server_snapshots(enabled_only=enabled_only)
                if kind in {None, "mcp"}
                else []
            ),
        )

    def get_capability(self, capability_id: str) -> CapabilityDefinition | None:
        """Return a registered capability definition, or ``None``."""

        return self._runtime.capability_catalog.get(capability_id)

    def set_capability_enabled(self, capability_id: str, enabled: bool) -> CapabilityDefinition:
        """Enable or disable a registered capability."""

        self._ensure_open()
        definition = self._runtime.capability_catalog.get(capability_id)
        if definition is not None and not enabled and definition.kind != "agent":
            self._ensure_no_registered_agent_dependencies((capability_id,), f"disable capability '{capability_id}'")
        updated = self._runtime.capability_catalog.set_enabled(capability_id, enabled)
        self._runtime.refresh_toolsets()
        return updated

    async def test_capability(
        self,
        capability_id: str,
        arguments: dict[str, Any] | None = None,
        *,
        boundary: Boundary | None = None,
        execution: RunExecution = "local",
    ) -> CapabilityResult:
        """Execute a single capability once for inspection/testing."""

        definition = self._runtime.capability_catalog.get(capability_id)
        if definition is None:
            raise KeyError(f"Capability '{capability_id}' is not registered.")
        resolved_arguments = dict(arguments or {})
        resolved_boundary = (
            boundary
            if boundary is not None
            else infer_capability_boundary(definition, resolved_arguments)
        )
        invocation = CapabilityInvocation(
            capability_id=capability_id,
            kind=definition.kind,
            arguments=resolved_arguments,
            boundary=resolved_boundary,
        )
        with conversation_change_scope(None), self._run_scope(execution):
            return await self._runtime.capability_executor.execute(invocation)

    @contextmanager
    def _interaction_scope(
        self, options: UserInteractionOptions | None, on_event: LoopEventHandler | None,
    ) -> Iterator[None]:
        if options is not None and not isinstance(options, UserInteractionOptions):
            raise TypeError("interactions must be UserInteractionOptions or None.")
        task = asyncio.current_task()
        cancellation_event = current_run_cancellation_event() or threading.Event()
        owns_registration = False

        def register(run_id: str) -> None:
            nonlocal owns_registration
            self._interaction_controls[run_id] = control
            if run_id not in self._active_run_tasks:
                self._active_run_tasks[run_id] = task
                self._active_run_cancellation_events[run_id] = cancellation_event
                owns_registration = True

        control = None if options is None else InteractionControl(options, on_event, register)
        try:
            with interaction_scope(control):
                if options is not None:
                    with run_cancellation_context(cancellation_event):
                        yield
                else:
                    yield
        finally:
            if control is not None:
                control.close()
                run_id = control.run_id
                if run_id is not None and self._interaction_controls.get(run_id) is control:
                    self._interaction_controls.pop(run_id, None)
                if owns_registration:
                    self._unregister_stream(run_id, task=task)

    @contextmanager
    def _steering_scope(
        self,
        on_event: LoopEventHandler | None,
        *,
        on_bound: Callable[[str], None] | None = None,
    ) -> Iterator[LoopEventHandler | None]:
        control: RunSteeringControl

        def emit(event: dict[str, Any]) -> None:
            if on_event is not None:
                on_event(event)

        def register(bound_control: RunSteeringControl, run_id: str) -> None:
            existing = self._active_run_steering_controls.get(run_id)
            if existing is not None and existing is not bound_control:
                raise RuntimeError(f"Run '{run_id}' is already active.")
            if on_bound is not None:
                on_bound(run_id)
            self._active_run_steering_controls[run_id] = bound_control

        control = RunSteeringControl(emit, register)
        close_reason = None
        with run_steering_context(control):
            try:
                yield emit if on_event is not None else None
            except asyncio.CancelledError:
                close_reason = "run_cancelled"
                raise
            except BaseException:
                close_reason = "run_failed"
                raise
            finally:
                control.close(close_reason)
                run_id = control.run_id
                if (
                    run_id is not None
                    and self._active_run_steering_controls.get(run_id) is control
                ):
                    self._active_run_steering_controls.pop(run_id, None)

    @contextmanager
    def _run_scope(
        self,
        execution: RunExecution,
        *,
        skill_names: tuple[str, ...] | None = None,
        runtime_directory: str | None = None,
        runtime_workspaces: tuple[Path, ...] = (),
        image_input_policy: ImageInputPolicy | None | object = _INHERIT_IMAGE_POLICY,
        image_model_policy: ImageModelPolicy | None | object = _INHERIT_IMAGE_POLICY,
    ) -> Iterator[None]:
        directory = self._runtime.runtime_directory if runtime_directory is None else runtime_directory
        effective_image_policy = (self.image_input_policy if image_input_policy is _INHERIT_IMAGE_POLICY
                                  else cast(ImageInputPolicy | None, image_input_policy)) or ImageInputPolicy()
        key = effective_image_policy.model_dump_json()
        store = self._image_stores.setdefault(key, ImageStore(effective_image_policy))
        from dagent.harness_runtime.conversation_changes import note_resource
        with (
            image_store_context(store), image_resource_context(note_resource),
            (nullcontext() if image_model_policy is _INHERIT_IMAGE_POLICY
             else frozen_image_model_policy_context(cast(ImageModelPolicy | None, image_model_policy))),
            runtime_storage_context(directory),
            image_policy_context(self.image_input_policy if image_input_policy is _INHERIT_IMAGE_POLICY
                                 else cast(ImageInputPolicy | None, image_input_policy)),
            self._execution_scope(
                execution, skill_names=skill_names, runtime_directory=directory,
                runtime_workspaces=runtime_workspaces,
            ),
        ):
            yield

    @contextmanager
    def _execution_scope(
        self,
        execution: RunExecution,
        *,
        skill_names: tuple[str, ...] | None = None,
        runtime_directory: str,
        runtime_workspaces: tuple[Path, ...] = (),
    ) -> Iterator[None]:
        """Enter run-scoped execution context; for sandbox, manage the container."""
        if execution != "sandbox":
            with run_execution_context(execution):
                yield
            return
        if self.sandbox.backend != "docker":
            raise SandboxExecutionError(
                f"Unsupported sandbox backend: {self.sandbox.backend!r}."
            )
        workspace = self._runtime.capability_catalog.workspace_root
        session = SandboxSession(
            self.sandbox.docker,
            workspace_root=workspace,
            skill_dirs=self._sandbox_skill_dirs(skill_names),
            runtime_directory=runtime_directory,
            runtime_workspaces=runtime_workspaces,
        )
        try:
            with (
                run_execution_context("sandbox"),
                workspace_context(workspace),
                sandbox_session_context(session),
            ):
                # Start eagerly so an unavailable daemon fails at scope entry
                # with a clear error (rather than mid-run on the first tool),
                # without the redundant ping a separate precheck would add.
                session.start()
                yield
        finally:
            session.close()

    def _resolve_run_workspace_root(self, workspace_root: str | Path) -> Path:
        return resolve_run_workspace_root(self._runtime.capability_catalog.workspace_root, workspace_root)

    def resolve_runtime_path(
        self, path: str | Path, *, workspace_path: str | Path,
        runtime_directory: str | Path | None = None,
    ) -> Path:
        """Resolve a result resource's logical path for host-side file access."""
        directory = (
            self.runtime_directory if runtime_directory is None
            else validate_runtime_directory(runtime_directory)
        )
        return RuntimePaths.current(workspace_path, directory).resolve(path)

    def _sandbox_skill_dirs(self, skill_names: tuple[str, ...] | None) -> tuple[Path, ...]:
        if not skill_names:
            return ()
        entries = visible_skills(self._skill_provider.store.list(), tuple(skill_names))
        return tuple(dict.fromkeys(Path(entry.skill_dir).resolve() for entry in entries if Path(entry.skill_dir).is_dir()))

    def sandbox_status(self) -> dict[str, Any]:
        """Report docker sandbox availability and configuration."""
        return sandbox_status(self.sandbox)

    @property
    def enable_validation(self) -> bool:
        return self._runtime.enable_validation

    @enable_validation.setter
    def enable_validation(self, value: bool) -> None:
        enabled = bool(value)
        if enabled and self._runtime.validator is None:
            self._runtime.validator = ValidatorAgent(
                provider=self._runtime.provider,
                profile=_resolve_profile("validator_agent", profile_root=self.profile_root),
            )
        self._runtime.enable_validation = enabled

    def run_trace(self, run_id: str) -> RunTrace | None:
        """Return the cumulative run trace for a completed/awaiting run."""

        state = self._runtime.runs.get(run_id)
        return state.trace if state is not None else None

    def run_state(self, run_id: str) -> RunState | None:
        """Return a saved run state by id."""

        state = self._runtime.runs.get(run_id)
        return None if state is None else state.model_copy(deep=True)

    def run_checkpoint(self, run_id: str) -> RunCheckpoint | None:
        """Return the latest checkpoint, including terminal resume failures."""

        checkpoint = self._run_checkpoints.get(run_id)
        return None if checkpoint is None else checkpoint.model_copy(deep=True)

    @property
    def skill_store(self) -> SkillStoreProtocol:
        """The unwrapped configured skill store, filesystem-backed by default."""

        return self._skill_store

    async def distill_skills(
        self, runs: RunResult | Sequence[RunResult], *, feedback: str | None = None,
        extra_evidence: str | None = None, config: SkillDistillationConfig | None = None,
        policy: SkillDistillationPolicy | None = None, force: bool = False,
        provider: ChatProvider | None = None, save_root: str | Path | None = None,
        store: MutableSkillStoreProtocol | None = None,
    ) -> SkillDistillationResult:
        """Distill one or more source runs using an independently recorded execution."""
        self._ensure_open()
        return await self._distillation.distill(runs, feedback=feedback, extra_evidence=extra_evidence,
            config=config, policy=policy, force=force, provider=provider, save_root=save_root, store=store)

    async def wait_for_distillations(self, *, timeout: float | None = None) -> tuple[SkillDistillationResult, ...]:
        """Wait for currently scheduled distillations and drain completed results."""
        self._ensure_open()
        return await self._distillation.wait(timeout)

    def add_skill_root(self, root: str | Path) -> Path:
        """Add a directory to scan for skills, visible to skill.list/skill.view."""

        self._ensure_open()
        if not isinstance(self._skill_store, SkillStore):
            raise SkillStoreError("add_skill_root requires a local SkillStore.")
        candidate = Path(root)
        existing = {Path(existing_root).resolve() for existing_root in self._skill_store.roots}
        if candidate.resolve() not in existing:
            self._skill_store.roots.append(candidate)
        self._sync_skill_root_metadata()
        return candidate

    def add_skill_roots(self, roots: Iterable[str | Path]) -> list[Path]:
        return [self.add_skill_root(root) for root in roots]

    def add_mcp_server(
        self,
        name: str,
        config: dict[str, Any],
        *,
        snapshot: MCPServerSnapshot | None = None,
        lazy_connect: bool = False,
    ) -> list[CapabilityDefinition]:
        """Register an MCP server and expose its tools as ``mcp.*`` capabilities.

        Registration is all-or-nothing: if any discovered tool fails to register
        or the server fails to connect, every capability registered by this call
        is rolled back and the server's manager is shut down before raising.
        """

        return self._add_mcp_server(
            name,
            config,
            snapshot=snapshot,
            lazy_connect=lazy_connect,
        )

    def remove_mcp_server(self, name: str) -> None:
        """Remove a dynamically registered MCP server and its capabilities."""

        self._ensure_open()
        self.ensure_mcp_server_removable(name)
        self._remove_mcp_server_registration(name)
        self._runtime.refresh_toolsets()
        self._refresh_registered_agent_runtime_configs()

    def ensure_mcp_server_removable(self, name: str) -> None:
        """Raise if a registered subagent explicitly depends on an MCP server."""

        self._ensure_open()
        self._ensure_no_registered_agent_dependencies(
            self._mcp_server_capability_ids.get(name, ()),
            f"remove MCP server '{name}'",
        )

    def replace_mcp_server(
        self,
        name: str,
        config: dict[str, Any],
    ) -> list[CapabilityDefinition]:
        """Replace a dynamically registered MCP server configuration."""

        self._ensure_open()
        catalog = self._runtime.capability_catalog
        old_ids = self._mcp_server_capability_ids.get(name, ())
        old_entries = {
            capability_id: catalog.get_entry(capability_id)
            for capability_id in old_ids
        }
        old_manager = self._mcp_server_managers.get(name)
        self._remove_mcp_server_registration(name, shutdown=False)
        try:
            definitions = self._add_mcp_server(name, config, refresh=False)
            new_ids = self._mcp_server_capability_ids.get(name, ())
            missing_ids = set(old_ids) - set(new_ids)
            self._ensure_no_registered_agent_dependencies(
                missing_ids,
                f"replace MCP server '{name}'",
            )
            self._runtime.refresh_toolsets()
            self._refresh_registered_agent_runtime_configs()
        except Exception:
            self._remove_mcp_server_registration(name)
            self._restore_mcp_server_registration(name, old_entries, old_manager)
            self._runtime.refresh_toolsets()
            self._refresh_registered_agent_runtime_configs()
            raise
        if old_manager is not None and hasattr(old_manager, "shutdown"):
            try:
                old_manager.shutdown()
            except Exception:
                pass
        return definitions

    def reload_mcp_servers(
        self,
        servers: Mapping[str, dict[str, Any]],
        *,
        replace_names: Iterable[str],
        snapshots: Mapping[str, MCPServerSnapshot] | None = None,
        lazy_connect: bool = False,
    ) -> tuple[set[str], dict[str, str]]:
        """Rebuild a group of MCP servers without treating it as user deletion."""

        self._ensure_open()
        snapshot_map = dict(snapshots or {})
        for name in list(replace_names):
            self._remove_mcp_server_registration(name)
        registered: set[str] = set()
        errors: dict[str, str] = {}
        for name, config in servers.items():
            try:
                self._add_mcp_server(
                    name,
                    config,
                    refresh=False,
                    snapshot=snapshot_map.get(name),
                    lazy_connect=lazy_connect,
                )
                registered.add(name)
            except Exception as exc:
                errors[name] = str(exc)
        self._runtime.refresh_toolsets()
        errors.update(self._refresh_registered_agent_runtime_configs(collect_errors=True))
        return registered, errors

    def reload_mcp_servers_with_snapshots(
        self,
        servers: Mapping[str, dict[str, Any]],
        *,
        replace_names: Iterable[str],
        snapshots: Mapping[str, MCPServerSnapshot] | None = None,
        lazy_connect: bool = False,
    ) -> MCPServerRegistrationResult:
        """Rebuild MCP servers and return registration snapshots for successes."""

        registered, errors = self.reload_mcp_servers(
            servers,
            replace_names=replace_names,
            snapshots=snapshots,
            lazy_connect=lazy_connect,
        )
        snapshots = [
            snapshot
            for name in sorted(registered)
            if (snapshot := self.mcp_server_snapshot(name)) is not None
        ]
        return MCPServerRegistrationResult(
            registered_names=sorted(registered),
            snapshots=snapshots,
            errors=errors,
        )

    def mcp_server_snapshot(self, name: str, *, enabled_only: bool = False) -> MCPServerSnapshot | None:
        """Return a read-only snapshot of one registered MCP server."""

        capability_ids = self._mcp_server_capability_ids.get(name)
        if capability_ids is None:
            return None
        tools: list[MCPToolSnapshot] = []
        for capability_id in capability_ids:
            definition = self._runtime.capability_catalog.get(capability_id)
            if definition is None:
                continue
            if enabled_only and not definition.enabled:
                continue
            tools.append(
                MCPToolSnapshot(
                    capability_id=definition.id,
                    server=str(definition.config.get("server") or ""),
                    tool=str(definition.config.get("tool") or ""),
                    definition=definition,
                )
            )
        return MCPServerSnapshot(
            name=name,
            capability_ids=[tool.capability_id for tool in tools],
            tools=tools,
        )

    def list_mcp_server_snapshots(self, *, enabled_only: bool = False) -> list[MCPServerSnapshot]:
        """Return read-only snapshots for registered MCP servers."""

        return [
            snapshot
            for name in sorted(self._mcp_server_capability_ids)
            if (snapshot := self.mcp_server_snapshot(name, enabled_only=enabled_only)) is not None
            and (snapshot.tools or not enabled_only)
        ]

    def _add_mcp_server(
        self,
        name: str,
        config: dict[str, Any],
        *,
        manager: Any | None = None,
        snapshot: MCPServerSnapshot | None = None,
        lazy_connect: bool = False,
        refresh: bool = True,
    ) -> list[CapabilityDefinition]:
        self._ensure_open()
        if name in self._mcp_server_capability_ids or name in self._mcp_server_managers:
            raise ValueError(f"MCP server '{name}' is already registered.")
        if manager is None:
            available = MCPServerManager.available
        else:
            available = getattr(manager, "available", True)
        if not available:
            raise RuntimeError(
                "MCP SDK is not installed. Install dagent[mcp] to register MCP servers."
            )
        if manager is None:
            manager = MCPServerManager(
                {name: config},
                mcp_stdio_stderr=self._mcp_stdio_stderr,
            )
        catalog = self._runtime.capability_catalog
        before = set(catalog.ids())
        provider_kwargs: dict[str, Any] = {"manager": manager}
        if snapshot is not None or lazy_connect:
            provider_kwargs["snapshots"] = {name: snapshot} if snapshot is not None else None
            provider_kwargs["lazy_connect"] = lazy_connect
        provider = MCPCapabilityProvider({name: config}, **provider_kwargs)
        try:
            provider.register_into(catalog)
            new_ids = sorted(set(catalog.ids()) - before)
            errors = list(provider.registration_errors)
            connect_error = getattr(provider.manager, "last_errors", {}).get(name)
            if connect_error:
                errors.append(f"MCP server '{name}' failed to connect: {connect_error}")
            if errors:
                raise RuntimeError("; ".join(errors))
        except Exception:
            new_ids = sorted(set(catalog.ids()) - before)
            self._rollback_mcp_registration(catalog, new_ids, getattr(provider, "manager", manager))
            raise
        self._mcp_server_capability_ids[name] = tuple(new_ids)
        provider_manager = getattr(provider, "manager", manager)
        if provider_manager is not None:
            self._mcp_server_managers[name] = provider_manager
        if refresh:
            self._runtime.refresh_toolsets()
            self._refresh_registered_agent_runtime_configs()
        return [definition for definition in (catalog.get(new_id) for new_id in new_ids) if definition is not None]

    def _remove_mcp_server_registration(self, name: str, *, shutdown: bool = True) -> None:
        catalog = self._runtime.capability_catalog
        for capability_id in self._mcp_server_capability_ids.pop(name, ()):
            catalog.delete(capability_id)
        manager = self._mcp_server_managers.pop(name, None)
        if manager is not None and hasattr(manager, "shutdown"):
            catalog.remove_shutdown_hook(manager.shutdown)
            if shutdown:
                try:
                    manager.shutdown()
                except Exception:
                    pass

    def _restore_mcp_server_registration(
        self,
        name: str,
        entries: dict[str, Any],
        manager: Any | None,
    ) -> None:
        catalog = self._runtime.capability_catalog
        restored_ids = catalog.restore_entries(entries)
        if restored_ids:
            self._mcp_server_capability_ids[name] = tuple(restored_ids)
        if manager is not None:
            self._mcp_server_managers[name] = manager
            if hasattr(manager, "shutdown"):
                catalog.add_shutdown_hook(manager.shutdown)

    def _rollback_mcp_registration(self, catalog: Any, capability_ids: list[str], manager: Any) -> None:
        for capability_id in capability_ids:
            catalog.delete(capability_id)
        if manager is not None and hasattr(manager, "shutdown"):
            catalog.remove_shutdown_hook(manager.shutdown)
            try:
                manager.shutdown()
            except Exception:
                pass

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("Runner is closed.")

    def _ensure_new_run_id_available(
        self,
        run_id: str | None,
    ) -> None:
        if run_id is None:
            return
        if run_id in self._used_run_ids or run_id in self._runtime.session.runs:
            raise ValueError(f"run_id '{run_id}' already exists.")

    @contextmanager
    def _run_retention_scope(self, *, is_resume: bool = False) -> Iterator[Callable[[str], None]]:
        run_id: str | None = None
        finished = False

        def started(value: str) -> None:
            nonlocal run_id
            if not is_resume:
                self._ensure_new_run_id_available(value)
            # Unlimited retention keeps every saved state, which already blocks
            # reuse; a run that ended before saving one stays retryable.
            if self.max_retained_runs is not None:
                self._used_run_ids.add(value)
            self._retained_run_ids.pop(value, None)
            run_id = value

        try:
            yield started
            finished = True
        finally:
            if run_id is not None:
                self._finish_retained_run(run_id, failed=not finished)

    def _finish_retained_run(self, run_id: str, *, failed: bool) -> None:
        # Only root run/resume exits call this, after delivery/storage/context
        # failures have saved their final state. Intermediate saves do not count.
        if self.max_retained_runs is None:
            return
        state = self._runtime.session.runs.get(run_id)
        if not failed and state is not None and state.status == "awaiting_review":
            return
        self._retained_run_ids[run_id] = None
        while len(self._retained_run_ids) > self.max_retained_runs:
            expired, _ = self._retained_run_ids.popitem(last=False)
            self._runtime.session.runs.pop(expired, None)
            self._runtime.session.discard_reviews_for_run(expired)
            self._run_checkpoints.pop(expired, None)
            for store in self._agent_session_stores.values():
                store.discard_task(expired)

    def _sync_skill_root_metadata(self) -> None:
        roots = [str(root) for root in self._skill_store.roots]
        catalog = self._runtime.capability_catalog
        for capability_id in ("skill.list", "skill.view"):
            entry = catalog.get_entry(capability_id)
            if entry is None:
                continue
            updated = entry.definition.model_copy(update={"config": {**entry.definition.config, "roots": roots}})
            catalog.replace(updated, entry.handler, supports_context=entry.supports_context)

    async def design_dag(
        self,
        instruction: str,
        *,
        agent: DagAgent | None = None,
        current: DAGSpec | None = None,
        selection: DAGDesignSelection | None = None,
        conversation: ConversationState | None = None,
        on_event: Callable[[RunStreamEvent], None] | None = None,
    ) -> DAGDesignResult:
        """Produce, revise, or explain a DAG design without executing it."""

        with conversation_change_scope(None):
            self._ensure_open()
            resolved_agent = agent or DagAgent(planner_profile="dag_design")
            if not isinstance(resolved_agent, DagAgent):
                raise TypeError("agent must be a DagAgent or None.")
            resolved = self._runtime_for_dag_agent(resolved_agent)
            capability_scope = CapabilityScope(
                capability_ids=resolved.capability_ids,
                skills=resolved.skill_ids,
            )
            capabilities = resolved.runtime.dag_agent.loop.available_capabilities(
                capability_scope.capability_ids
            )
            sequence = 0

            def emit_design_event(event: dict[str, Any]) -> None:
                nonlocal sequence
                if on_event is None:
                    return
                if event.get("type") == "response_token" and event.get("channel") == "content":
                    return
                stream_event = _stream_event_from_runtime(event)
                sequence += 1
                on_event(replace(stream_event, sequence=sequence, run_id=None))

            return await design_dag_candidate(
                resolved.runtime.dag_agent,
                instruction,
                capabilities=capabilities,
                capability_scope=capability_scope,
                current=current,
                selection=selection,
                conversation=conversation,
                on_event=emit_design_event if on_event is not None else None,
            )

    async def run(
        self,
        target: RunTarget,
        *,
        input: str | None = None,
        conversation: ConversationState | None = None,
        graph_input: Any = None,
        review: ReviewLevel | None = None,
        dynamic_adjust: bool | None = None,
        execution: RunExecution = "local",
        workspace_root: str | Path = DEFAULT_RUNS_DIR,
        workspace_path: str | Path | None = None,
        run_id: str | None = None,
        input_uploads: list[ArtifactUpload] | None = None,
        artifact_uploads: dict[str, list[ArtifactUpload]] | None = None,
        on_token: TokenHandler | None = None,
        on_event: LoopEventHandler | None = None,
        interactions: UserInteractionOptions | None = None,
    ) -> RunResult:
        # Persistence is chosen per call. A run started from inside another
        # Run's tool is an ordinary run, never part of that Run's delivery.
        with conversation_change_scope(None):
            return await self._isolated_interactive_call(partial(self._run,
                target, input=input, conversation=conversation, graph_input=graph_input,
                review=review, dynamic_adjust=dynamic_adjust, execution=execution,
                workspace_root=workspace_root, workspace_path=workspace_path, run_id=run_id,
                input_uploads=input_uploads, artifact_uploads=artifact_uploads,
                on_token=on_token, on_event=on_event, interactions=interactions,
            ), interactions)

    async def _isolated_interactive_call(self, call: Callable[[], Awaitable[Any]],
                                         options: UserInteractionOptions | None) -> Any:
        if options is None:
            return await call()

        async def execute() -> Any:
            with run_cancellation_context(threading.Event()):
                return await call()

        task = asyncio.create_task(execute())
        try:
            return await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def _run(
        self,
        target: RunTarget,
        *,
        input: str | None,
        conversation: ConversationState | None,
        graph_input: Any,
        review: ReviewLevel | None,
        dynamic_adjust: bool | None,
        execution: RunExecution,
        workspace_root: str | Path,
        workspace_path: str | Path | None,
        run_id: str | None,
        input_uploads: list[ArtifactUpload] | None,
        artifact_uploads: dict[str, list[ArtifactUpload]] | None,
        on_token: TokenHandler | None,
        on_event: LoopEventHandler | None,
        persistent: bool = False,
        interactions: UserInteractionOptions | None = None,
    ) -> RunResult:
        """Run with explicit execution semantics inside the caller's delivery scope."""
        self._ensure_open()
        if interactions is not None and (execution != "local" or isinstance(target, (Dag, DAGSpec, DagAgent))):
            raise UserInteractionUnsupported("User interactions support local root ToolLoop only.")
        if run_id is not None:
            validate_run_id(run_id)
        self._ensure_new_run_id_available(run_id)
        resolved_workspace_path = (
            None
            if workspace_path is None
            else Path(workspace_path).expanduser().resolve()
        )
        resolved_execution = _resolve_run_execution(execution, None)
        if resolved_execution == "sandbox" and resolved_workspace_path is not None:
            _ensure_sandbox_workspace_path_is_mounted(
                resolved_workspace_path,
                self._runtime.capability_catalog.workspace_root,
            )
        if resolved_execution == "sandbox" and isinstance(target, (Dag, DAGSpec, DagAgent)):
            # Preflight before entering the sandbox scope so we don't start a
            # container only to reject the run. AutoAgent resolves its mode at
            # runtime, so the _execute_loop guard remains the backstop for it.
            raise SandboxExecutionError(
                "Sandbox execution is not yet supported for DAG-based runs "
                f"({type(target).__name__}); use a tool agent or execution='local'."
            )
        skill_names = (
            _agent_skills(target)
            if isinstance(target, (AutoAgent, ToolAgent, DagAgent))
            else None
        )
        runtime_workspaces: tuple[Path, ...] = ()
        if resolved_execution == "sandbox" and Path(self.runtime_directory).is_absolute():
            # Mount the run namespace before the container starts. The runtime
            # still creates the run workspace and enforces its usual checks.
            # Without an explicit path it is the conversation's workspace, so
            # the conversation identity is fixed here.
            conversation = conversation or ConversationState()
            runtime_workspaces = (
                resolved_workspace_path or conversation_workspace(
                    self._resolve_run_workspace_root(workspace_root), conversation.id, create=False),
            )
        usage_tracker = ExecutionUsageTracker()
        with self._run_retention_scope() as retain:
            changes = current_changes()
            publisher = None if changes is None else changes.publisher
            if publisher is not None:
                publisher.usage_tracker = usage_tracker
            if publisher is not None and publisher.conversation is not None:
                # The run works on the publisher's own copy, so the host's
                # objects are never shared and unchanged messages are the same
                # objects in the live state and the published baseline.
                conversation = publisher.conversation
            with (
                self._run_scope(
                    resolved_execution,
                    skill_names=skill_names,
                    runtime_workspaces=runtime_workspaces,
                ),
                execution_usage_scope(usage_tracker),
                self._steering_scope(on_event, on_bound=retain) as steering_on_event,
                self._interaction_scope(interactions, steering_on_event),
            ):
                try:
                    result = await self._run_dispatch(
                        target,
                        input=input,
                        conversation=conversation,
                        graph_input=graph_input,
                        review=review,
                        dynamic_adjust=dynamic_adjust,
                        usage_tracker=usage_tracker,
                        workspace_root=workspace_root,
                        workspace_path=resolved_workspace_path,
                        run_id=run_id,
                        input_uploads=input_uploads,
                        artifact_uploads=artifact_uploads,
                        on_token=on_token,
                        on_event=steering_on_event,
                        persistent=persistent,
                    )
                    if not persistent:
                        self._distillation.automatic(result)
                    return result
                except ToolResultStorageFailure as exc:
                    raise self._storage_failure_error(
                        exc,
                        usage=usage_tracker.snapshot(),
                        execution=resolved_execution,
                        user_request=input if isinstance(input, str) else "",
                        review_level=review or exc.outcome.state.review_level,
                        persistent=persistent,
                    ) from exc.cause
                except ToolContextFailure as exc:
                    raise self._context_failure_error(
                        exc, usage=usage_tracker.snapshot(), execution=resolved_execution,
                        user_request=input if isinstance(input, str) else "",
                        review_level=review or exc.outcome.state.review_level,
                        persistent=persistent,
                    ) from exc

    async def _run_dispatch(
        self,
        target: RunTarget,
        *,
        input: str | None = None,
        conversation: ConversationState | None = None,
        graph_input: Any = None,
        review: ReviewLevel | None = None,
        dynamic_adjust: bool | None = None,
        usage_tracker: ExecutionUsageTracker,
        workspace_root: str | Path = DEFAULT_RUNS_DIR,
        workspace_path: str | Path | None = None,
        run_id: str | None = None,
        input_uploads: list[ArtifactUpload] | None = None,
        artifact_uploads: dict[str, list[ArtifactUpload]] | None = None,
        on_token: TokenHandler | None = None,
        on_event: LoopEventHandler | None = None,
        persistent: bool = False,
    ) -> RunResult:
        if isinstance(target, AutoAgent):
            if graph_input is not None:
                raise TypeError("graph_input is not accepted for AutoAgent targets.")
            run_input = (None if input is None and conversation is not None and persistent
                         else _require_input(input, "AutoAgent"))
            resolved = self._runtime_for_auto_agent(target)
            review_level = review or target.review
            resolved_dynamic_adjust = (
                target.dynamic_adjust if dynamic_adjust is None else dynamic_adjust
            )
            result = await resolved.runtime.handle_input(
                run_input,
                conversation=conversation,
                mode="tool" if run_input is None else "auto",
                review_level=review_level,
                dynamic_adjust=resolved_dynamic_adjust,
                workspace_root=self._resolve_run_workspace_root(workspace_root),
                workspace_path=workspace_path,
                run_id=run_id,
                input_uploads=input_uploads,
                capability_scope=CapabilityScope(
                    capability_ids=resolved.capability_ids,
                    skills=resolved.skill_ids,
                ),
                on_token=on_token,
                on_event=on_event,
                persistent=persistent,
            )
            return self._finalize_run_result(
                result,
                runtime=resolved.runtime,
                capability_ids=resolved.capability_ids,
                skill_ids=resolved.skill_ids,
                review_level=review_level,
                dynamic_adjust=resolved_dynamic_adjust,
                usage=usage_tracker.snapshot(),
                persistent=persistent,
            )

        if isinstance(target, ToolAgent):
            if graph_input is not None:
                raise TypeError("graph_input is not accepted for ToolAgent targets.")
            run_input = (None if input is None and conversation is not None and persistent
                         else _require_input(input, "ToolAgent"))
            resolved = self._runtime_for_tool_agent(target)
            review_level = review or target.review
            result = await resolved.runtime.handle_input(
                run_input,
                conversation=conversation,
                mode="tool",
                review_level=review_level,
                workspace_root=self._resolve_run_workspace_root(workspace_root),
                workspace_path=workspace_path,
                run_id=run_id,
                input_uploads=input_uploads,
                capability_scope=CapabilityScope(
                    capability_ids=resolved.capability_ids,
                    skills=resolved.skill_ids,
                ),
                on_token=on_token,
                on_event=on_event,
                persistent=persistent,
            )
            return self._finalize_run_result(
                result,
                runtime=resolved.runtime,
                capability_ids=resolved.capability_ids,
                skill_ids=resolved.skill_ids,
                review_level=review_level,
                dynamic_adjust=True,
                usage=usage_tracker.snapshot(),
                persistent=persistent,
            )

        if isinstance(target, DagAgent):
            if graph_input is not None:
                raise TypeError("graph_input is not accepted for DagAgent targets.")
            run_input = _require_input(input, "DagAgent")
            resolved = self._runtime_for_dag_agent(target)
            review_level = review or target.review
            resolved_dynamic_adjust = (
                target.dynamic_adjust if dynamic_adjust is None else dynamic_adjust
            )
            result = await resolved.runtime.handle_input(
                run_input,
                conversation=conversation,
                mode="dag",
                review_level=review_level,
                dynamic_adjust=resolved_dynamic_adjust,
                workspace_root=self._resolve_run_workspace_root(workspace_root),
                workspace_path=workspace_path,
                run_id=run_id,
                input_uploads=input_uploads,
                capability_scope=CapabilityScope(
                    capability_ids=resolved.capability_ids,
                    skills=resolved.skill_ids,
                ),
                on_token=on_token,
                on_event=on_event,
            )
            return self._finalize_run_result(
                result,
                runtime=resolved.runtime,
                capability_ids=resolved.capability_ids,
                skill_ids=resolved.skill_ids,
                review_level=review_level,
                dynamic_adjust=resolved_dynamic_adjust,
                usage=usage_tracker.snapshot(),
            )

        if isinstance(target, Dag):
            if input is not None:
                raise TypeError("input is not accepted for Dag targets.")
            if conversation is not None:
                raise TypeError("conversation is not accepted for Dag targets.")
            self._ensure_dag_capabilities(target)
            spec = self._resolve_spec_capability_metadata(target.to_dag_spec())
            review_level = review or "fast"
            capability_ids = self._static_capability_ids(spec)
            result = await self._runtime.run_dag_spec(
                spec,
                graph_input=graph_input,
                workspace_root=self._resolve_run_workspace_root(workspace_root),
                workspace_path=workspace_path,
                run_id=run_id,
                review_level=review_level,
                capability_scope=CapabilityScope(
                    capability_ids=capability_ids,
                    skills=self._resolve_skill_ids(None),
                ),
                artifact_uploads=artifact_uploads,
                on_token=on_token,
                on_event=on_event,
            )
            return self._finalize_static_result(
                result,
                spec=spec,
                review_level=review_level,
                usage=usage_tracker.snapshot(),
            )

        if isinstance(target, DAGSpec):
            if input is not None:
                raise TypeError("input is not accepted for DAGSpec targets.")
            if conversation is not None:
                raise TypeError("conversation is not accepted for DAGSpec targets.")
            spec = self._resolve_spec_capability_metadata(target)
            review_level = review or "fast"
            capability_ids = self._static_capability_ids(spec)
            result = await self._runtime.run_dag_spec(
                spec,
                graph_input=graph_input,
                workspace_root=self._resolve_run_workspace_root(workspace_root),
                workspace_path=workspace_path,
                run_id=run_id,
                review_level=review_level,
                capability_scope=CapabilityScope(
                    capability_ids=capability_ids,
                    skills=self._resolve_skill_ids(None),
                ),
                artifact_uploads=artifact_uploads,
                on_token=on_token,
                on_event=on_event,
            )
            return self._finalize_static_result(
                result,
                spec=spec,
                review_level=review_level,
                usage=usage_tracker.snapshot(),
            )

        raise TypeError("Runner.run expects an AutoAgent, ToolAgent, DagAgent, Dag, or DAGSpec target.")

    def _finalize_static_result(
        self,
        result: RunResult,
        *,
        spec: DAGSpec,
        review_level: ReviewLevel,
        usage: ExecutionUsage,
    ) -> RunResult:
        capability_ids = self._static_capability_ids(spec)
        skill_ids = self._resolve_skill_ids(None)
        return self._finalize_run_result(
            result,
            runtime=self._runtime,
            capability_ids=capability_ids,
            skill_ids=skill_ids,
            review_level=review_level,
            dynamic_adjust=True,
            usage=usage,
        )

    def _storage_failure_error(
        self,
        failure: ToolResultStorageFailure,
        *,
        usage: ExecutionUsage,
        execution: RunExecution,
        user_request: str,
        review_level: ReviewLevel,
        persistent: bool = False,
    ) -> RunExecutionError:
        outcome = failure.outcome
        state = outcome.state.model_copy(update={
            "execution": execution,
            "user_request": user_request,
            "review_level": review_level,
            "pending_review": None,
            "pending_tool_batch": None,
        })
        state = self._runtime.session.save_run_state(state, copy_state=not persistent)
        self._run_checkpoints.pop(state.run_id, None)
        return RunExecutionError(
            str(failure.cause),
            result=RunResult(state=state, new_items=outcome.new_items, usage=usage),
        )

    def _context_failure_error(
        self, failure: ToolContextFailure, *, usage: ExecutionUsage,
        execution: RunExecution, user_request: str, review_level: ReviewLevel,
        persistent: bool = False,
    ) -> Exception:
        outcome = failure.outcome
        state = outcome.state.model_copy(update={
            "execution": execution, "user_request": user_request,
            "review_level": review_level, "pending_review": None,
            "pending_tool_batch": None,
        })
        runtime = getattr(failure, "runtime", self._runtime)
        if isinstance(failure.cause, UserInteractionFatalError):
            from dagent.schemas.run_trace import RunTraceError

            state._terminal_error = RunTraceError(code=type(failure.cause).__name__, message=str(failure.cause))
            state._checkpoint_eligible = False
            state = runtime.session.save_run_state(state, copy_state=not persistent)
            self._run_checkpoints.pop(state.run_id, None)
            failure.cause.result = RunResult(state=state, new_items=outcome.new_items, usage=usage)
            return failure.cause
        assembler = (runtime.dag_agent.context_assembler if state.kind == "dynamic_dag"
                     else runtime.tool_agent.context_assembler)
        snapshot_window = assembler.context_window_tokens
        if assembler.max_output_tokens is not None and assembler.max_output_tokens >= snapshot_window:
            snapshot_window = assembler.last_valid_generation_context_window_tokens
        if snapshot_window is None:
            # Initially invalid configuration has no valid resolved plan. Keep
            # the complete failed state even though no checkpoint can be built.
            state = self._runtime.session.save_run_state(state, copy_state=not persistent)
            result = RunResult(state=state, new_items=outcome.new_items, usage=usage)
        else:
            result = self._finalize_run_result(
                RunResult(state=state, new_items=outcome.new_items, usage=usage), runtime=runtime,
                capability_ids=state.capability_scope.capability_ids or (),
                skill_ids=state.capability_scope.skills or (), review_level=review_level,
                dynamic_adjust=state.dynamic_adjust, usage=usage, context_window_snapshot=snapshot_window,
                persistent=persistent,
            )
        # Preserve ContextWindowExceeded and provider diagnostics. New strategy
        # exceptions gain a failed result without changing their public type.
        failure.cause.result = result
        return failure.cause

    def _finalize_run_result(
        self,
        result: RunResult,
        *,
        runtime: HarnessRuntime,
        capability_ids: tuple[str, ...],
        skill_ids: tuple[str, ...],
        review_level: ReviewLevel,
        dynamic_adjust: bool,
        usage: ExecutionUsage,
        context_window_snapshot: int | None = None,
        persistent: bool = False,
    ) -> RunResult:
        capability_ids = tuple(sorted(capability_ids))
        skill_ids = tuple(sorted(skill_ids))
        visual_run = result.state.has_images
        state = result.state.model_copy(update={
            "schema_version": 7 if visual_run else 6,
            "review_level": review_level,
            "dynamic_adjust": dynamic_adjust,
            "planner_frontend": runtime.dag_agent.loop.planner_frontend,
            "capability_scope": RunCapabilityScope(
                capability_ids=capability_ids,
                skills=skill_ids,
            ),
        })
        state = self._runtime.session.save_run_state(state, copy_state=not persistent)
        if persistent and state.status != "awaiting_review":
            self._run_checkpoints.pop(state.run_id, None)
            return replace(result, state=state, usage=usage, new_items=())
        validator_profile = (
            runtime.validator.agent.profile.model_copy(deep=True)
            if runtime.validator is not None
            else None
        )
        context_assembler = (
            runtime.dag_agent.context_assembler
            if state.kind == "dynamic_dag"
            else runtime.tool_agent.context_assembler
        )
        plan = ResolvedRunPlan(
            schema_version=10 if visual_run else 9,
            runtime_kind=state.kind,
            tool_profile=runtime.tool_agent.profile.model_copy(deep=True),
            planner_profile=runtime.dag_agent.profile.model_copy(deep=True),
            max_steps=(
                None
                if state.kind == "static_dag"
                else (
                    runtime.tool_agent.max_steps
                    if state.kind == "tool"
                    else runtime.dag_agent.loop.max_steps
                )
            ),
            review_level=review_level,
            dynamic_adjust=dynamic_adjust,
            capability_ids=capability_ids,
            capability_fingerprints=self._capability_fingerprints(
                capability_ids
            ),
            skill_ids=skill_ids,
            agent_ids=tuple(
                capability_id
                for capability_id in capability_ids
                if capability_id.startswith("agent.")
            ),
            validation_enabled=runtime.enable_validation,
            validator_profile=validator_profile,
            max_validation_retries=runtime.max_validation_retries,
            planner_frontend=runtime.dag_agent.loop.planner_frontend,
            planner_skill=runtime.dag_agent.loop.planner_skill,
            context_policy=runtime.tool_agent.context_policy,
            result_storage_policy=runtime.tool_agent.result_storage_policy,
            image_input_policy=current_image_policy() if visual_run else configured_image_policy(),
            image_model_policy=effective_image_model_policy(context_assembler.image_model_policy) if visual_run else None,
            runtime_directory=runtime.runtime_directory,
            context_window_tokens=context_window_snapshot or context_assembler.context_window_tokens,
            max_output_tokens=context_assembler.max_output_tokens,
            extra_system_prompt=runtime.tool_agent.extra_system_prompt,
            response_retries=runtime.tool_agent.response_retries,
            max_tool_concurrency=runtime.tool_agent.max_tool_concurrency,
            parallel_safe_capability_ids=(
                self._parallel_safe_capability_ids(capability_ids)
                if runtime.tool_agent.max_tool_concurrency > 1 or any(
                    agent.max_tool_concurrency > 1 and f"agent.{name}" in capability_ids
                    for name, agent in self._registered_agent_configs.items()
                ) else None
            ),
        )
        finalized = replace(
            result,
            state=state,
            plan=plan,
            usage=usage,
        )
        checkpoint = finalized.checkpoint
        if checkpoint is None:
            if finalized.status == "failed":
                self._run_checkpoints.pop(state.run_id, None)
                return finalized
            raise RuntimeError("SDK run result did not produce a checkpoint.")
        if not persistent:
            self._run_checkpoints[state.run_id] = checkpoint.model_copy(deep=True)
        return finalized

    def _resolve_skill_ids(self, names: tuple[str, ...] | None) -> tuple[str, ...]:
        return tuple(sorted(
            entry.qualified_name
            for entry in visible_skills(self._skill_provider.store.list(), names)
        ))

    def _parallel_safe_capability_ids(self, capability_ids: Iterable[str]) -> tuple[str, ...]:
        # A parent's public scope exposes agent.<name>, not the child's tools.
        # Freeze child scheduling declarations without exposing those tools to
        # the parent model or changing the released capability fingerprint map.
        scope = set(capability_ids)
        for capability_id in tuple(scope):
            if not capability_id.startswith("agent."):
                continue
            config = self._registered_agent_runtime_configs.get(capability_id.removeprefix("agent."))
            if config is not None:
                scope.update(config["capability_ids"])
        return tuple(sorted(
            capability_id for capability_id in scope
            if (definition := self._runtime.capability_catalog.get(capability_id)) is not None
            and definition.parallel_safe
        ))

    def _capability_fingerprints(
        self,
        capability_ids: Iterable[str],
    ) -> dict[str, str]:
        fingerprints: dict[str, str] = {}
        for capability_id in capability_ids:
            definition = self._runtime.capability_catalog.get(capability_id)
            if definition is None:
                raise KeyError(
                    f"Capability '{capability_id}' is not registered."
                )
            # Keep released fingerprints stable; opt-in scheduling declarations
            # are frozen separately in ResolvedRunPlan.
            payload = definition.model_dump(mode="json", exclude={"parallel_safe"})
            canonical = json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            fingerprints[capability_id] = hashlib.sha256(canonical).hexdigest()
        return fingerprints

    async def stream(
        self,
        target: RunTarget,
        *,
        input: str | None = None,
        conversation: ConversationState | None = None,
        graph_input: Any = None,
        review: ReviewLevel | None = None,
        dynamic_adjust: bool | None = None,
        execution: RunExecution = "local",
        workspace_root: str | Path = DEFAULT_RUNS_DIR,
        workspace_path: str | Path | None = None,
        run_id: str | None = None,
        input_uploads: list[ArtifactUpload] | None = None,
        artifact_uploads: dict[str, list[ArtifactUpload]] | None = None,
        persistence: StreamPersistenceOptions | None = None,
        interactions: UserInteractionOptions | None = None,
    ) -> AsyncIterator[RunStreamEvent]:
        """Run a target and yield typed stream events."""

        if persistence is not None and not isinstance(persistence, StreamPersistenceOptions):
            raise TypeError("persistence must be StreamPersistenceOptions or None.")
        if persistence is not None and not isinstance(target, (ToolAgent, AutoAgent)):
            raise ValueError("Persistent delivery supports ToolLoop only.")
        if run_id is not None:
            validate_run_id(run_id)
        self._ensure_new_run_id_available(run_id)

        async def run_target(on_event: LoopEventHandler) -> RunResult:
            # Ordinary streams use the public entrypoint; a persistent delivery
            # has installed its own scope for exactly this call.
            run = (self.run if persistence is None and interactions is None else
                   partial(self._run, persistent=persistence is not None, interactions=interactions))
            return await run(
                target,
                input=input,
                conversation=conversation,
                graph_input=graph_input,
                review=review,
                dynamic_adjust=dynamic_adjust,
                execution=execution,
                workspace_root=workspace_root,
                workspace_path=workspace_path,
                run_id=run_id,
                input_uploads=input_uploads,
                artifact_uploads=artifact_uploads,
                on_token=None,
                on_event=on_event,
            )

        async with aclosing(self._stream_run(run_target, persistence=persistence, conversation=conversation)) as events:
            async for event in events:
                yield event

    def _active_delivery(self, run_id: str) -> StreamDelivery | None:
        delivery = self._persistent_deliveries.get(run_id)
        return (delivery if delivery is not None
                and delivery.producer_task is self._active_run_tasks.get(run_id) else None)

    def _unregister_stream(
        self,
        run_id: str | None,
        *,
        delivery: StreamDelivery | None = None,
        task: asyncio.Task[RunResult] | asyncio.Task[None] | None = None,
    ) -> None:
        """Remove only the caller's registrations; a resumed run may own them."""
        if run_id is None:
            return
        if delivery is not None and self._persistent_deliveries.get(run_id) is delivery:
            self._persistent_deliveries.pop(run_id, None)
        if task is not None and self._active_run_tasks.get(run_id) is task:
            self._active_run_tasks.pop(run_id, None)
            self._active_run_cancellation_events.pop(run_id, None)

    async def cancel(self, run_id: str) -> bool:
        """Cancel active work; persistent terminal delivery is already finished work."""

        self._ensure_open()
        validate_run_id(run_id)
        task = self._active_run_tasks.get(run_id)
        event = self._active_run_cancellation_events.get(run_id)
        if task is None or event is None or task.done():
            return False
        delivery = self._active_delivery(run_id)
        if delivery is not None and delivery.terminal_started:
            return False
        event.set()
        task.cancel()
        if delivery is not None:
            return True
        with suppress(asyncio.CancelledError):
            await task
        return True

    async def steer(self, run_id: str, input: str) -> SteerReceipt:
        """Queue text guidance for an active root tool-agent loop."""

        self._ensure_open()
        validate_run_id(run_id)
        if not isinstance(input, str):
            raise TypeError("input must be a string.")
        if not input.strip():
            raise ValueError("input cannot be empty.")
        control = self._active_run_steering_controls.get(run_id)
        if control is None:
            checkpoint = self._run_checkpoints.get(run_id)
            if checkpoint is not None and checkpoint.state.status == "awaiting_review":
                raise RunNotSteerableError(
                    f"Run '{run_id}' is awaiting review; use review feedback when resuming it."
                )
            raise RunNotActiveError(f"Run '{run_id}' is not active.")
        return control.enqueue(input)

    def _interaction_for_response(self, run_id: str) -> InteractionControl:
        control = self._interaction_controls.get(run_id)
        if self._closed or control is None:
            raise UserInteractionResponseRejected("No pending interaction for this run.", code="not_pending")
        return control

    async def respond_to_interaction(self, response: UserInteractionResponse) -> None:
        """Accept one typed response; this does not acknowledge result persistence."""
        if not isinstance(response, (UserInteractionAnswer, UserInteractionAbandonment)):
            raise UserInteractionResponseRejected("A typed interaction response is required.", code="invalid_value")
        self._interaction_for_response(response.run_id).respond(response)

    async def abort_interaction(self, *, run_id: str, invocation_id: str,
                                interaction_id: str, reason: Literal["timeout", "unavailable"],
                                message: str = "") -> None:
        """Stop a matching wait with a fatal timeout or unavailable error."""
        self._interaction_for_response(run_id).abort(run_id, invocation_id, interaction_id, reason, message)

    async def resume_stream(
        self,
        decision: ReviewDecision,
        *,
        checkpoint: RunCheckpoint,
        execution: RunExecution = "local",
        persistence: StreamPersistenceOptions | None = None,
        interactions: UserInteractionOptions | None = None,
    ) -> AsyncIterator[RunStreamEvent]:
        """Resume a pending review and yield typed stream events."""

        if persistence is not None and not isinstance(persistence, StreamPersistenceOptions):
            raise TypeError("persistence must be StreamPersistenceOptions or None.")
        if persistence is not None:
            checkpoint = checkpoint.model_copy(update={
                "state": checkpoint.state.model_copy(update={"trace": None}),
            })
            self.validate_checkpoint(checkpoint)

        async def run_target(on_event: LoopEventHandler) -> RunResult:
            resume = (self.resume if persistence is None and interactions is None else
                      partial(self._resume, persistent=persistence is not None, interactions=interactions))
            result = await resume(
                decision,
                checkpoint=checkpoint,
                execution=execution,
                on_token=None,
                on_event=on_event,
            )
            if result is None:
                raise LookupError("Review session not found.")
            return result

        async with aclosing(self._stream_run(run_target, persistence=persistence, conversation=checkpoint.state.conversation)) as events:
            async for event in events:
                yield event

    async def acknowledge_changes(self, run_id: str, batch_id: str) -> bool:
        delivery = self._persistent_deliveries.get(run_id)
        return delivery is not None and delivery.acknowledge(run_id, batch_id)

    async def reject_changes(self, run_id: str, batch_id: str, *, message: str) -> bool:
        delivery = self._persistent_deliveries.get(run_id)
        return delivery is not None and delivery.reject(run_id, batch_id, message)

    def validate_checkpoint(self, checkpoint: RunCheckpoint) -> None:
        """Validate a root ToolLoop checkpoint without consuming its review."""
        self._ensure_open()
        restored = RunCheckpoint.model_validate(checkpoint.model_dump(mode="python"))
        if restored.state.kind != "tool":
            raise ValueError("This operation requires a root ToolLoop checkpoint.")
        self._validate_checkpoint_runtime(restored)

    def _release_persistent_review(self, run_id: str) -> None:
        # The host may still hold this Run's checkpoint, so its id stays used.
        self._used_run_ids.add(run_id)
        self._runtime.session.runs.pop(run_id, None)
        self._runtime.session.discard_reviews_for_run(run_id)
        self._run_checkpoints.pop(run_id, None)
        self._retained_run_ids.pop(run_id, None)
        for store in self._agent_session_stores.values():
            store.discard_task(run_id)

    async def _persistent_stream(
        self,
        run_target: Callable[[LoopEventHandler], Awaitable[RunResult]],
        options: StreamPersistenceOptions,
        conversation: ConversationState | None,
    ) -> AsyncIterator[RunStreamEvent]:
        from dagent.schemas.run_trace import RunTraceError

        delivery = StreamDelivery(options)
        publisher = ConversationChangePublisher(delivery, conversation)
        cancellation_event = threading.Event()
        failure_event: RunStreamEvent | None = None
        sequence = 0

        def emit(event: dict[str, Any]) -> None:
            typed = _stream_event_from_runtime(event)
            if typed.type == "run.started":
                existing = self._persistent_deliveries.get(typed.run_id)
                active = self._active_run_tasks.get(typed.run_id)
                if existing is not None and existing is not delivery and active is not None and not active.done():
                    raise ValueError(f"Run '{typed.run_id}' already has an active delivery.")
                delivery.run_id = typed.run_id
                self._persistent_deliveries[typed.run_id] = delivery
                self._active_run_tasks[typed.run_id] = task
                self._active_run_cancellation_events[typed.run_id] = cancellation_event
            delivery.emit(typed)

        async def guarded() -> None:
            nonlocal failure_event
            try:
                with conversation_change_scope(publisher), run_cancellation_context(cancellation_event):
                    try:
                        result = await run_target(emit)
                    except asyncio.CancelledError:
                        if (not delivery.closed and publisher.run_id
                                and self._persistent_deliveries.get(delivery.run_id) is delivery):
                            await publisher.finish(status="cancelled")
                        return
                    except PersistenceDeliveryError:
                        raise
                    except Exception as exc:
                        result = getattr(exc, "result", None)
                        if publisher.run_id and self._persistent_deliveries.get(delivery.run_id) is delivery:
                            await publisher.finish(result, status="failed", error=RunTraceError(
                                code=(result.error.code if result is not None and result.error else type(exc).__name__),
                                message=str(exc),
                            ))
                            return
                        raise
                    try:
                        await publisher.finish(result)
                        self._distillation.automatic(result)
                    finally:
                        if (result.status == "awaiting_review"
                                and self._persistent_deliveries.get(delivery.run_id) is delivery):
                            self._release_persistent_review(result.run_id)
            except Exception as exc:
                failure_event = RunStreamEvent(type="run.failed", run_id=delivery.run_id, data=RunFailedData(
                    message=str(exc), error_type=exc.code if isinstance(exc, PersistenceDeliveryError) else type(exc).__name__,
                    delivery_id=delivery.delivery_id, failed_batch_id=delivery.failed_batch_id,
                    acknowledged_sequence=delivery.acknowledged_sequence,
                    acknowledged_revision=delivery.acknowledged_revision,
                ))
                if self._persistent_deliveries.get(delivery.run_id) is delivery:
                    self._release_persistent_review(delivery.run_id)
            finally:
                if self._closed and delivery.run_id is not None:
                    self._release_persistent_review(delivery.run_id)
                delivery.finish()
                self._unregister_stream(delivery.run_id, delivery=delivery)

        task = asyncio.create_task(guarded())
        delivery.producer_task = task
        try:
            while (event := await delivery.receive()) is not None:
                sequence += 1
                yield replace(event, sequence=sequence, run_id=event.run_id or delivery.run_id)
            try:
                await task
            except asyncio.CancelledError:
                reader = asyncio.current_task()
                if not self._closed or (reader is not None and reader.cancelling()):
                    raise
            if failure_event is not None and not self._closed:
                sequence += 1
                yield replace(failure_event, sequence=sequence)
        finally:
            delivery.close()
            if not task.done():
                cancellation_event.set()
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self._unregister_stream(delivery.run_id, delivery=delivery, task=task)

    async def _stream_run(
        self,
        run_target: Callable[[LoopEventHandler], Awaitable[RunResult]],
        *, persistence: StreamPersistenceOptions | None = None,
        conversation: ConversationState | None = None,
    ) -> AsyncIterator[RunStreamEvent]:
        if persistence is not None:
            async with aclosing(self._persistent_stream(run_target, persistence, conversation)) as events:
                async for event in events:
                    yield event
            return
        stream_done = object()
        queue: asyncio.Queue[RunStreamEvent | object] = asyncio.Queue()
        sequence = 0
        run_id: str | None = None
        cancellation_event = threading.Event()

        def with_sequence(event: RunStreamEvent) -> RunStreamEvent:
            nonlocal sequence
            sequence += 1
            return replace(event, sequence=sequence, run_id=event.run_id or run_id)

        def emit_event(event: dict[str, Any]) -> None:
            nonlocal run_id
            stream_event = _stream_event_from_runtime(event)
            if stream_event.type == "run.started" and stream_event.run_id is not None:
                run_id = stream_event.run_id
                self._active_run_tasks[run_id] = task
                self._active_run_cancellation_events[run_id] = cancellation_event
            queue.put_nowait(with_sequence(stream_event))

        async def guarded() -> RunResult:
            try:
                with run_cancellation_context(cancellation_event):
                    return await run_target(emit_event)
            finally:
                queue.put_nowait(stream_done)

        task = asyncio.create_task(guarded())
        try:
            while True:
                item = await queue.get()
                if item is stream_done:
                    break
                yield item

            result = await task
            if result.pending_review is not None:
                yield with_sequence(
                    _review_stream_event(result.pending_review, run_id=result.run_id)
                )
            yield with_sequence(
                RunStreamEvent(
                    type="run.finished",
                    data=RunFinishedData(result=result),
                    run_id=result.run_id,
                )
            )
        except Exception as exc:
            yield with_sequence(
                RunStreamEvent(
                    type="run.failed",
                    data=RunFailedData(
                        message=str(exc),
                        error_type=(
                            type(exc.__cause__).__name__
                            if isinstance(exc, RunExecutionError) and exc.__cause__ is not None
                            else type(exc).__name__
                        ),
                        result=(getattr(exc, "result", None)
                                if isinstance(getattr(exc, "result", None), RunResult) else None),
                    ),
                    run_id=run_id,
                )
            )
            return
        finally:
            if not task.done():
                cancellation_event.set()
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            self._unregister_stream(run_id, task=task)

    async def resume(
        self,
        decision: ReviewDecision,
        *,
        checkpoint: RunCheckpoint,
        execution: RunExecution = "local",
        on_token: TokenHandler | None = None,
        on_event: LoopEventHandler | None = None,
        interactions: UserInteractionOptions | None = None,
    ) -> RunResult | None:
        with conversation_change_scope(None):
            return await self._isolated_interactive_call(partial(self._resume,
                decision, checkpoint=checkpoint, execution=execution,
                on_token=on_token, on_event=on_event, interactions=interactions,
            ), interactions)

    async def _resume(
        self,
        decision: ReviewDecision,
        *,
        checkpoint: RunCheckpoint,
        execution: RunExecution,
        on_token: TokenHandler | None,
        on_event: LoopEventHandler | None,
        persistent: bool = False,
        interactions: UserInteractionOptions | None = None,
    ) -> RunResult | None:
        """Resume with explicit execution semantics inside the caller's delivery scope."""
        if interactions is not None and (
            execution != "local" or checkpoint.state.execution != "local" or checkpoint.state.kind != "tool"
        ):
            raise UserInteractionUnsupported("User interactions support local root ToolLoop only.")
        active = self._active_run_tasks.get(checkpoint.state.run_id)
        if active is not None and not active.done():
            delivery = self._active_delivery(checkpoint.state.run_id)
            if delivery is None or not delivery.terminal_acknowledged:
                raise ValueError(f"Run '{checkpoint.state.run_id}' still has an active execution or delivery.")
            # The host confirmed the terminal batch; the old producer only
            # finishes synchronous cleanup, so wait for it instead of failing.
            await asyncio.wait({active})
        with self._run_retention_scope(is_resume=True) as retain:
            with (self._steering_scope(on_event) as steering_on_event,
                  self._interaction_scope(interactions, steering_on_event)):
                result = await self._resume_checkpoint(
                    decision,
                    checkpoint,
                    execution=execution,
                    on_token=on_token,
                    on_event=steering_on_event,
                    on_started=retain,
                    persistent=persistent,
                )
                if not persistent and result is not None:
                    self._distillation.automatic(result)
                return result

    async def _resume_checkpoint(
        self,
        decision: ReviewDecision,
        checkpoint: RunCheckpoint,
        *,
        execution: RunExecution,
        on_token: TokenHandler | None,
        on_event: LoopEventHandler | None,
        on_started: Callable[[str], None] | None = None,
        persistent: bool = False,
    ) -> RunResult | None:
        changes = current_changes()
        checkpoint = RunCheckpoint.model_validate(
            checkpoint.model_dump(mode="python", exclude={"state": {"trace"}} if persistent else None)
        )
        self._validate_checkpoint_runtime(checkpoint)
        decision = _decision_for_resume_state(decision, checkpoint.state)
        if decision.review_id in self._consumed_review_ids:
            raise ValueError(
                f"Checkpoint review '{decision.review_id}' has already been consumed."
            )
        review_level = decision.review_level or checkpoint.plan.review_level
        plan_payload = checkpoint.plan.model_dump(
            mode="python",
            exclude={"fingerprint"},
        )
        plan_payload["review_level"] = review_level
        plan = ResolvedRunPlan.model_validate(plan_payload)
        resume_state = checkpoint.state.model_copy(
            update={"review_level": review_level}
        )
        restored = RunCheckpoint(
            schema_version=plan.schema_version,
            state=resume_state,
            plan=plan,
            usage=checkpoint.usage,
        )
        runtime = self._runtime_for_resolved_plan(plan)
        usage_tracker = ExecutionUsageTracker(restored.usage)
        if changes is not None:
            changes.publisher.usage_tracker = usage_tracker
        resolved_execution = _resolve_run_execution(execution, resume_state)
        self._consumed_review_ids.add(decision.review_id)
        if on_started is not None:
            on_started(resume_state.run_id)
        try:
            with (
                self._run_scope(
                    resolved_execution,
                    skill_names=plan.skill_ids,
                    runtime_directory=plan.runtime_directory,
                    image_input_policy=plan.image_input_policy,
                    image_model_policy=plan.image_model_policy if plan.schema_version == 10 else _INHERIT_IMAGE_POLICY,
                    runtime_workspaces=(Path(resume_state.workspace_path),) if resume_state.workspace_path else (),
                ),
                execution_usage_scope(usage_tracker),
            ):
                result = await runtime.resume_review(
                    decision.review_id,
                    run_state=resume_state,
                    dag=decision.dag,
                    approved=decision.approved,
                    capability_decisions=decision.capability_decisions,
                    review_level=decision.review_level,
                    feedback=decision.feedback,
                    on_token=on_token,
                    on_event=on_event,
                    persistent=persistent,
                )
                if result is None:
                    raise RuntimeError(
                        f"Checkpoint review '{decision.review_id}' could not be restored."
                    )
                return self._finalize_run_result(
                    result,
                    runtime=runtime,
                    capability_ids=plan.capability_ids,
                    skill_ids=plan.skill_ids,
                    review_level=review_level,
                    dynamic_adjust=plan.dynamic_adjust,
                    usage=usage_tracker.snapshot(),
                    persistent=persistent,
                )
        except ToolResultStorageFailure as exc:
            runtime.session.discard_review(decision.review_id)
            raise self._storage_failure_error(
                exc,
                usage=usage_tracker.snapshot(),
                execution=resolved_execution,
                user_request=resume_state.user_request,
                review_level=review_level,
                persistent=persistent,
            ) from exc.cause
        except ToolContextFailure as exc:
            runtime.session.discard_review(decision.review_id)
            exc.runtime = runtime
            raise self._context_failure_error(
                exc, usage=usage_tracker.snapshot(), execution=resolved_execution,
                user_request=resume_state.user_request, review_level=review_level,
                persistent=persistent,
            ) from exc
        except PersistenceDeliveryError:
            runtime.session.discard_review(decision.review_id)
            raise
        except BaseException:
            usage = usage_tracker.snapshot()
            failed_update: dict[str, Any] = {
                "status": "failed",
                "pending_review": None,
                "pending_tool_batch": None,
                "static_agent_continuation": None,
            }
            if (
                resume_state.pending_review is not None
                and resume_state.pending_review.kind == "capability_review"
                and runtime.tool_agent.conversation.items
            ):
                failed_update["conversation"] = runtime.tool_agent.conversation
                failed_update["model_thread"] = runtime.tool_agent.conversation
                failed_update["trace"] = runtime.tool_agent.trace
            failed_state = resume_state.model_copy(update=failed_update)
            failed_state = self._runtime.session.save_run_state(failed_state, copy_state=not persistent)
            if persistent:
                self._run_checkpoints.pop(failed_state.run_id, None)
                raise
            failed_checkpoint = RunCheckpoint(
                schema_version=plan.schema_version,
                state=failed_state,
                plan=plan,
                usage=usage,
            )
            self._run_checkpoints[failed_state.run_id] = failed_checkpoint.model_copy(
                deep=True
            )
            raise

    def _validate_checkpoint_runtime(self, checkpoint: RunCheckpoint) -> None:
        catalog = self._runtime.capability_catalog
        parallel_ids = checkpoint.plan.parallel_safe_capability_ids
        if parallel_ids is not None and parallel_ids != self._parallel_safe_capability_ids(checkpoint.plan.capability_ids):
            raise ValueError("Checkpoint parallel-safe capability declarations changed.")
        for capability_id in checkpoint.plan.capability_ids:
            definition = catalog.get(capability_id)
            if definition is None:
                raise ValueError(
                    f"Checkpoint capability is not registered: {capability_id}"
                )
            if not definition.enabled:
                raise ValueError(
                    f"Checkpoint capability is disabled: {capability_id}"
                )
            if capability_id in checkpoint.plan.agent_ids and definition.kind != "agent":
                raise ValueError(
                    f"Checkpoint agent capability has incompatible kind: {capability_id}"
                )
            current_fingerprint = self._capability_fingerprints(
                (capability_id,)
            )[capability_id]
            if (
                checkpoint.plan.capability_fingerprints[capability_id]
                != current_fingerprint
            ):
                raise ValueError(
                    "Checkpoint capability definition changed: "
                    f"{capability_id}"
                )
        available_skills = {
            entry.qualified_name for entry in self._skill_provider.store.list()
        }
        missing_skills = sorted(set(checkpoint.plan.skill_ids) - available_skills)
        if missing_skills:
            raise ValueError(
                "Checkpoint skills are not available: " + ", ".join(missing_skills)
            )

    def _runtime_for_resolved_plan(self, plan: ResolvedRunPlan) -> HarnessRuntime:
        validator = (
            ValidatorAgent(
                provider=self._runtime.provider,
                profile=plan.validator_profile.model_copy(deep=True),
            )
            if plan.validator_profile is not None
            else None
        )
        runtime = _assemble_runtime(
            provider=self._runtime.provider,
            capability_executor=self._runtime.capability_executor,
            catalog=self._runtime.capability_catalog,
            tool_adapter=_tool_adapter(
                self._runtime.capability_catalog,
                plan.capability_ids,
            ),
            tool_profile=plan.tool_profile,
            max_steps=plan.effective_max_steps(),
            response_retries=plan.response_retries,
            max_tool_concurrency=plan.max_tool_concurrency,
            dag_profile=plan.planner_profile,
            validator=validator,
            enable_validation=plan.validation_enabled,
            max_validation_retries=plan.max_validation_retries,
            profile_root=None,
            planner_frontend=plan.planner_frontend,
            planner_skill=plan.planner_skill,
            context_policy=plan.context_policy,
            result_storage_policy=plan.result_storage_policy,
            runtime_directory=plan.runtime_directory,
            context_window_tokens=plan.context_window_tokens,
            max_output_tokens=plan.max_output_tokens,
            extra_system_prompt=plan.extra_system_prompt,
            context_observability=self.context_observability,
            skill_prompt_resolver=self._runtime.tool_agent.skill_prompt_resolver,
        )
        runtime.session = self._runtime.session
        runtime.runs = self._runtime.runs
        return runtime

    def _runtime_for_auto_agent(self, agent: AutoAgent) -> _ResolvedRuntime:
        capability_ids, skill_ids = self._resolve_agent_scope(agent)
        runtime = _runtime_from_existing(
            self._runtime,
            tool_profile=agent.profile,
            max_steps=agent.max_steps,
            response_retries=agent.response_retries,
            max_tool_concurrency=agent.max_tool_concurrency,
            dag_profile=agent.planner_profile,
            visible_capability_ids=capability_ids,
            profile_root=self.profile_root,
            context_policy=agent.context,
            extra_system_prompt=self.extra_system_prompt,
            context_observability=self.context_observability,
        )
        return _ResolvedRuntime(runtime, capability_ids, skill_ids)

    def _runtime_for_tool_agent(self, agent: ToolAgent) -> _ResolvedRuntime:
        capability_ids, skill_ids = self._resolve_agent_scope(agent)
        runtime = _runtime_from_existing(
            self._runtime,
            tool_profile=agent.profile,
            max_steps=agent.max_steps,
            response_retries=agent.response_retries,
            max_tool_concurrency=agent.max_tool_concurrency,
            dag_profile="dag_agent",
            visible_capability_ids=capability_ids,
            profile_root=self.profile_root,
            context_policy=agent.context,
            extra_system_prompt=self.extra_system_prompt,
            context_observability=self.context_observability,
        )
        return _ResolvedRuntime(runtime, capability_ids, skill_ids)

    def _runtime_for_dag_agent(self, agent: DagAgent) -> _ResolvedRuntime:
        capability_ids, skill_ids = self._resolve_agent_scope(agent)
        runtime = _runtime_from_existing(
            self._runtime,
            tool_profile="conversation",
            max_steps=agent.max_steps,
            dag_profile=agent.planner_profile,
            visible_capability_ids=capability_ids,
            profile_root=self.profile_root,
            context_policy=agent.context,
            extra_system_prompt=self.extra_system_prompt,
            context_observability=self.context_observability,
        )
        return _ResolvedRuntime(runtime, capability_ids, skill_ids)

    def _resolve_agent_scope(
        self,
        agent: AutoAgent | ToolAgent | DagAgent,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        requested_skills = _agent_skills(agent)
        skill_ids = self._resolve_skill_ids(requested_skills)
        capability_ids = self._resolve_agent_capability_refs(
            agent.capabilities,
            agents=agent.agents,
        )
        enabled_ids = tuple(
            capability_id
            for capability_id in capability_ids
            if (
                (definition := self._runtime.capability_catalog.get(capability_id))
                is not None
                and definition.enabled
            )
        )
        return enabled_ids, skill_ids

    def _resolve_agent_capability_refs(
        self,
        refs: Iterable[CapabilityRef] | None,
        *,
        agents: Iterable[ToolAgent | str] | str | None = None,
        register_bindings: bool = True,
    ) -> tuple[str, ...]:
        capability_ids = self._resolve_capability_refs(refs, register_bindings=register_bindings)
        agent_ids = self._resolve_agent_refs(agents)
        return tuple(dict.fromkeys((*capability_ids, *agent_ids)))

    def _resolve_capability_refs(
        self,
        refs: Iterable[CapabilityRef] | None,
        *,
        register_bindings: bool = True,
    ) -> tuple[str, ...]:
        if refs is None:
            return self._default_visible_capability_ids()
        capability_ids: list[str] = []
        for ref in refs:
            if isinstance(ref, CapabilityBinding):
                definition = self.add_tool(ref) if register_bindings else ref.definition
                if self._runtime.capability_catalog.get(definition.id) is None:
                    raise KeyError(f"Capability '{definition.id}' is not registered.")
                capability_ids.append(definition.id)
            elif isinstance(ref, str):
                if self._runtime.capability_catalog.get(ref) is None:
                    raise KeyError(f"Capability '{ref}' is not registered.")
                capability_ids.append(ref)
            else:
                raise TypeError("capabilities must contain CapabilityBinding or capability id strings.")
        return tuple(dict.fromkeys(capability_ids))

    def _default_visible_capability_ids(self) -> tuple[str, ...]:
        capability_ids: list[str] = []
        for capability_id in sorted(self._runtime.capability_catalog.ids()):
            definition = self._runtime.capability_catalog.get(capability_id)
            if definition is not None and definition.kind == "agent":
                continue
            capability_ids.append(capability_id)
        return tuple(capability_ids)

    def _ensure_dag_capabilities(self, dag: Dag) -> None:
        for capability in dag.capabilities:
            self.add_tool(capability)
        for agent in dag.agents:
            self.add_agent(agent)

    def _static_capability_ids(self, spec: DAGSpec) -> tuple[str, ...]:
        capability_ids = {
            invocation.capability_id
            for invocation in iter_dag_invocations(spec.nodes)
        }
        for capability_id in tuple(capability_ids):
            if not capability_id.startswith("agent."):
                continue
            config = self._registered_agent_runtime_configs.get(
                capability_id.removeprefix("agent.")
            )
            if config is not None:
                capability_ids.update(config.get("capability_ids", ()))
        return tuple(sorted(capability_ids))

    def _refresh_registered_agent_runtime_configs(self, *, collect_errors: bool = False) -> dict[str, str]:
        errors: dict[str, str] = {}
        for name, agent in list(self._registered_agent_configs.items()):
            try:
                self._refresh_registered_agent_runtime_config(name, agent)
            except KeyError as exc:
                if not collect_errors:
                    raise
                errors[f"agent.{name}"] = str(exc.args[0]) if exc.args else str(exc)
        return errors

    def _refresh_registered_agent_runtime_config(self, name: str, agent: ToolAgent) -> None:
        config = self._registered_agent_runtime_configs.get(name)
        if config is None:
            return
        capability_ids = self._resolve_agent_capability_refs(
            agent.capabilities,
            register_bindings=False,
        )
        self._ensure_no_agent_capabilities(
            capability_ids,
            f"Registered subagent 'agent.{name}' cannot expose subagents",
        )
        config["skills"] = _agent_skills(agent)
        config["context_policy"] = agent.context
        config["result_storage_policy"] = self.result_storage_policy
        config["capability_ids"] = capability_ids
        config["tool_adapter"] = _tool_adapter(self._runtime.capability_catalog, capability_ids)

    def _validate_agent_registration(self, agent: ToolAgent, *, replacing: bool) -> None:
        name = validate_agent_name(agent.name)
        if agent.review != "fast":
            raise ValueError("Registered subagents must use review=\"fast\".")
        capability_id = f"agent.{name}"
        existing = self._registered_agent_configs.get(name)
        if existing is not None and not replacing and existing != agent:
            raise ValueError(f"Agent capability '{capability_id}' is already registered with different config.")
        self._runtime.capability_catalog.validate_registerable(
            CapabilityDefinition(id=capability_id, kind="agent"),
            ignore_ids=(capability_id,) if existing is not None else (),
        )
        self._registered_agent_runtime_config(agent, register_bindings=False)

    def _register_agent_capability(self, agent: ToolAgent) -> CapabilityDefinition:
        name = validate_agent_name(agent.name)
        if agent.review != "fast":
            raise ValueError("Registered subagents must use review=\"fast\".")
        existing = self._registered_agent_configs.get(name)
        capability_id = f"agent.{name}"
        if existing is not None:
            if existing != agent:
                raise ValueError(f"Agent capability '{capability_id}' is already registered with different config.")
            self._refresh_registered_agent_runtime_config(name, agent)
            definition = self._runtime.capability_catalog.get(capability_id)
            if definition is None:
                raise RuntimeError(f"Agent capability '{capability_id}' is missing from the catalog.")
            return definition

        config = self._registered_agent_runtime_config(agent)
        session_store = AgentNodeSessionStore()
        AgentCapabilityProvider(
            {name: config},
            session_store=session_store,
            runtime_directory=self.runtime_directory,
            skill_prompt_resolver=self._runtime.tool_agent.skill_prompt_resolver,
        ).register_into(self._runtime.capability_catalog)
        self._agent_session_stores[name] = session_store
        self._registered_agent_configs[name] = agent
        self._registered_agent_runtime_configs[name] = config
        self._runtime.refresh_toolsets()
        definition = self._runtime.capability_catalog.get(capability_id)
        if definition is None:
            raise RuntimeError(f"Agent capability '{capability_id}' was not registered.")
        return definition

    def _registered_agent_runtime_config(
        self,
        agent: ToolAgent,
        *,
        register_bindings: bool = True,
    ) -> dict[str, Any]:
        name = validate_agent_name(agent.name)
        if _has_agent_refs(agent.agents):
            raise ValueError(f"Registered subagent 'agent.{name}' cannot expose subagents.")
        capability_ids = self._resolve_agent_capability_refs(
            agent.capabilities,
            register_bindings=register_bindings,
        )
        self._ensure_no_agent_capabilities(
            capability_ids,
            f"Registered subagent 'agent.{name}' cannot expose subagents",
        )
        return {
            "provider": self._runtime.provider,
            "context_observability": self.context_observability,
            "profile": _resolve_profile(agent.profile, profile_root=self.profile_root),
            "description": agent.description,
            "max_steps": agent.max_steps,
            "response_retries": agent.response_retries,
            "max_tool_concurrency": agent.max_tool_concurrency,
            "context_policy": agent.context,
            "result_storage_policy": self.result_storage_policy,
            "skills": _agent_skills(agent),
            "capability_executor": self._runtime.capability_executor,
            "capability_ids": capability_ids,
            "tool_adapter": _tool_adapter(self._runtime.capability_catalog, capability_ids),
        }

    def _resolve_agent_refs(self, agents: Iterable[ToolAgent | str] | str | None) -> tuple[str, ...]:
        if agents is None:
            return ()
        if isinstance(agents, str):
            if agents != "registered":
                raise ValueError("agents must be 'registered' or an iterable of ToolAgent objects or agent ids.")
            return self._registered_agent_capability_ids()

        capability_ids: list[str] = []
        for ref in agents:
            if isinstance(ref, ToolAgent):
                capability_ids.append(self.add_agent(ref).id)
            elif isinstance(ref, str):
                capability_id = _agent_capability_id(ref)
                definition = self._runtime.capability_catalog.get(capability_id)
                if definition is None:
                    raise KeyError(f"Agent capability '{capability_id}' is not registered.")
                if definition.kind != "agent":
                    raise ValueError(f"Capability '{capability_id}' is not an agent capability.")
                capability_ids.append(capability_id)
            else:
                raise TypeError("agents must contain ToolAgent objects or agent capability id strings.")
        return tuple(dict.fromkeys(capability_ids))

    def _registered_agent_capability_ids(self) -> tuple[str, ...]:
        return tuple(f"agent.{name}" for name in sorted(self._registered_agent_configs))

    def _ensure_no_agent_capabilities(self, capability_ids: Iterable[str], message: str) -> None:
        nested = []
        for capability_id in capability_ids:
            definition = self._runtime.capability_catalog.get(capability_id)
            if definition is not None and definition.kind == "agent":
                nested.append(capability_id)
        if nested:
            raise ValueError(f"{message}: {', '.join(sorted(nested))}.")

    def _ensure_no_registered_agent_dependencies(self, capability_ids: Iterable[str], action: str) -> None:
        target_ids = set(capability_ids)
        if not target_ids:
            return
        dependents = [
            f"agent.{name}"
            for name, agent in sorted(self._registered_agent_configs.items())
            if target_ids.intersection(_explicit_agent_capability_ids(agent.capabilities))
        ]
        if dependents:
            joined_ids = ", ".join(sorted(target_ids))
            joined_agents = ", ".join(dependents)
            raise ValueError(f"Cannot {action}; {joined_agents} depends on {joined_ids}.")

    def _resolve_spec_capability_metadata(self, spec: DAGSpec) -> DAGSpec:
        resolved = spec.model_copy(deep=True)
        for invocation in iter_dag_invocations(resolved.nodes):
            definition = self._runtime.capability_catalog.get(invocation.capability_id)
            if definition is None:
                continue
            invocation.kind = definition.kind
            invocation.risk = definition.policy.risk
        return resolved


def _assemble_runtime(
    *,
    provider: ChatProvider,
    capability_executor: CapabilityExecutor,
    catalog: Any,
    tool_adapter: CapabilityToolAdapter,
    tool_profile: str | AgentProfile,
    max_steps: int,
    dag_profile: str | AgentProfile,
    validator: ValidatorAgent | None,
    enable_validation: bool,
    max_validation_retries: int,
    profile_root: str | Path | None,
    runtime_directory: str,
    planner_frontend: PlannerFrontend = "typed_spec",
    planner_skill: PlannerSkillSnapshot | None = None,
    context_policy: ContextPolicy | None = None,
    result_storage_policy: ResultStoragePolicy | None = None,
    context_window_tokens: int | None = None,
    max_output_tokens: int | None | object = _UNSET_MODEL_LIMIT,
    extra_system_prompt: str | None = None,
    context_observability: bool = False,
    response_retries: int = 0,
    max_tool_concurrency: int = 1,
    skill_prompt_resolver: Callable[
        [tuple[str, ...] | None], tuple[PromptSkill, ...]
    ]
    | None = None,
) -> HarnessRuntime:
    resolved_context_policy = context_policy or ContextPolicy()
    resolved_result_storage_policy = result_storage_policy or ResultStoragePolicy()
    resolved_context_window = (
        getattr(
            provider,
            "configured_context_window_tokens",
            getattr(provider, "context_window_tokens", None),
        )
        if context_window_tokens is None
        else context_window_tokens
    )
    resolved_max_output_tokens: int | None
    if max_output_tokens is _UNSET_MODEL_LIMIT:
        resolved_max_output_tokens = getattr(provider, "max_output_tokens", None)
    else:
        resolved_max_output_tokens = cast(int | None, max_output_tokens)
    runtime_tool_agent = RuntimeToolAgent(
        loop=ToolAgentLoop(
            provider=provider,
            capability_executor=capability_executor,
            tool_adapter=tool_adapter,
            runtime_directory=runtime_directory,
        ),
        profile=_resolve_profile(tool_profile, profile_root=profile_root),
        max_steps=max_steps,
        response_retries=response_retries,
        max_tool_concurrency=max_tool_concurrency,
        extra_system_prompt=extra_system_prompt,
        context_observability=context_observability,
        skill_prompt_resolver=skill_prompt_resolver,
        context_policy=resolved_context_policy,
        result_storage_policy=resolved_result_storage_policy,
        context_assembler=ContextAssembler(
            context_window_tokens=resolved_context_window,
            server_max_model_len=getattr(provider, "server_max_model_len", None),
            model_context_window_tokens=getattr(
                provider, "model_context_window_tokens", None,
            ),
            max_output_tokens=resolved_max_output_tokens,
            request_token_counter=getattr(provider, "count_tokens", None),
            image_model_policy=getattr(provider, "image_policy", None),
            image_token_estimator=getattr(provider, "estimate_image_tokens", None),
            request_preparer=getattr(provider, "prepare_call", None),
            prepared_token_counter=getattr(provider, "count_prepared", None),
            request_reasoning_field=getattr(
                provider,
                "context_reasoning_field",
                None,
            ),
        ),
    )
    runtime_dag_agent = RuntimeDAGAgent(
        loop=DAGAgentLoop(
            provider=provider,
            dag_executor=DAGExecutor(
                capability_executor=capability_executor,
                capability_workspace_root=catalog.workspace_root,
                runtime_directory=runtime_directory,
                result_storage_policy=resolved_result_storage_policy,
                extra_system_prompt=extra_system_prompt,
            ),
            tool_adapter=tool_adapter,
            max_steps=max_steps,
            planner_frontend=planner_frontend,
            planner_skill=planner_skill,
        ),
        profile=_resolve_profile(dag_profile, profile_root=profile_root),
        extra_system_prompt=extra_system_prompt,
        context_policy=resolved_context_policy,
        result_storage_policy=resolved_result_storage_policy,
        context_assembler=ContextAssembler(
            context_window_tokens=resolved_context_window,
            server_max_model_len=getattr(provider, "server_max_model_len", None),
            model_context_window_tokens=getattr(
                provider, "model_context_window_tokens", None,
            ),
            max_output_tokens=resolved_max_output_tokens,
            request_preparer=getattr(provider, "prepare_call", None),
            prepared_token_counter=getattr(provider, "count_prepared", None),
            request_token_counter=getattr(provider, "count_tokens", None),
            image_model_policy=getattr(provider, "image_policy", None),
            image_token_estimator=getattr(provider, "estimate_image_tokens", None),
            request_reasoning_field=getattr(
                provider,
                "context_reasoning_field",
                None,
            ),
        ),
    )
    return HarnessRuntime(
        provider=provider,
        tool_agent=runtime_tool_agent,
        dag_agent=runtime_dag_agent,
        validator=validator,
        enable_validation=enable_validation,
        max_validation_retries=max_validation_retries,
        capability_catalog=catalog,
        capability_executor=capability_executor,
        runtime_directory=runtime_directory,
    )


def _create_runtime(
    *,
    workspace: str | Path,
    runtime_directory: str,
    provider: ChatProvider | None,
    capabilities: Iterable[CapabilityBinding],
    tool_profile: str | AgentProfile = "conversation",
    validator: str | AgentProfile | ValidatorAgent | None = None,
    max_steps: int = 888,
    dag_profile: str | AgentProfile = "dag_agent",
    skills_provider: SkillsCapabilityProvider | None = None,
    skill_prompt_selector: Callable[[Sequence[SkillEntry]], Sequence[PromptSkill]] | None = None,
    profile_root: str | Path | None = None,
    planner_frontend: PlannerFrontend = "typed_spec",
    planner_skill: PlannerSkillSnapshot | None = None,
    result_storage_policy: ResultStoragePolicy | None = None,
    extra_system_prompt: str | None = None,
    context_observability: bool = False,
) -> HarnessRuntime:
    workspace_path = Path(workspace)
    if provider is None:
        raise ValueError("No provider configured. Pass provider=... or use Runner.from_config(...).")
    resolved_skills_provider = skills_provider or SkillsCapabilityProvider()
    catalog = create_default_capability_catalog(
        workspace_root=workspace_path,
        skills_provider=resolved_skills_provider,
    )
    capability_executor = CapabilityExecutor(catalog)
    for capability in capabilities:
        _register_capability_parts(catalog, capability)

    resolved_validator = _resolve_validator(validator, provider, profile_root=profile_root)
    return _assemble_runtime(
        provider=provider,
        capability_executor=capability_executor,
        catalog=catalog,
        tool_adapter=_tool_adapter(catalog, tuple(sorted(catalog.ids()))),
        tool_profile=tool_profile,
        max_steps=max_steps,
        dag_profile=dag_profile,
        validator=resolved_validator,
        enable_validation=resolved_validator is not None,
        max_validation_retries=1,
        profile_root=profile_root,
        runtime_directory=runtime_directory,
        planner_frontend=planner_frontend,
        planner_skill=planner_skill,
        result_storage_policy=result_storage_policy,
        extra_system_prompt=extra_system_prompt,
        context_observability=context_observability,
        skill_prompt_resolver=_skill_prompt_resolver(
            resolved_skills_provider.store, skill_prompt_selector
        ),
    )


def _runtime_from_existing(
    base: HarnessRuntime,
    *,
    tool_profile: str | AgentProfile,
    max_steps: int,
    dag_profile: str | AgentProfile,
    visible_capability_ids: tuple[str, ...],
    profile_root: str | Path | None,
    context_policy: ContextPolicy,
    extra_system_prompt: str | None,
    context_observability: bool = False,
    response_retries: int = 0,
    max_tool_concurrency: int = 1,
) -> HarnessRuntime:
    runtime = _assemble_runtime(
        provider=base.provider,
        capability_executor=base.capability_executor,
        catalog=base.capability_catalog,
        tool_adapter=_tool_adapter(base.capability_catalog, visible_capability_ids),
        tool_profile=tool_profile,
        max_steps=max_steps,
        response_retries=response_retries,
        max_tool_concurrency=max_tool_concurrency,
        dag_profile=dag_profile,
        validator=base.validator,
        enable_validation=base.enable_validation,
        max_validation_retries=base.max_validation_retries,
        profile_root=profile_root,
        runtime_directory=base.runtime_directory,
        planner_frontend=base.dag_agent.loop.planner_frontend,
        planner_skill=base.dag_agent.loop.planner_skill,
        context_policy=context_policy,
        result_storage_policy=base.tool_agent.result_storage_policy,
        extra_system_prompt=extra_system_prompt,
        context_observability=context_observability,
        skill_prompt_resolver=base.tool_agent.skill_prompt_resolver,
    )
    runtime.session = base.session
    runtime.runs = base.runs
    return runtime


def _tool_adapter(catalog, capability_ids: tuple[str, ...]) -> CapabilityToolAdapter:
    return CapabilityToolAdapter(
        catalog,
        toolsets=[CapabilityToolset("builtin", tuple(capability_ids))],
    )


def _skill_prompt_resolver(
    store: SkillStoreProtocol,
    selector: Callable[[Sequence[SkillEntry]], Sequence[PromptSkill]] | None = None,
) -> Callable[[tuple[str, ...] | None], tuple[PromptSkill, ...]]:
    def resolve(names: tuple[str, ...] | None) -> tuple[PromptSkill, ...]:
        entries = sorted(visible_skills(store.list(), names), key=lambda entry: entry.qualified_name)
        if selector is not None:
            selected = tuple(selector(tuple(entries)))
            if not all(isinstance(skill, PromptSkill) for skill in selected):
                raise TypeError("skill_prompt_selector must return PromptSkill entries.")
            return selected
        skills = []
        for entry in entries:
            formats = entry.metadata.get("formats", ())
            if isinstance(formats, str):
                formats = (formats,)
            elif isinstance(formats, (list, tuple)):
                formats = tuple(value for value in formats if isinstance(value, str))
            else:
                formats = ()
            kind = entry.metadata.get("kind")
            skills.append(PromptSkill(entry.qualified_name, entry.description,
                kind=kind if isinstance(kind, str) else None, formats=formats,
                ask_before_use=entry.metadata.get("ask_before_use") is True))
        return tuple(skills)

    return resolve


def _require_input(
    input: str | None,
    target_name: str,
) -> str:
    if input is None:
        raise TypeError(f"input is required for {target_name} targets.")
    if not isinstance(input, str):
        raise TypeError("input must be a string.")
    return input


def _ensure_sandbox_workspace_path_is_mounted(workspace_path: Path, workspace_root: Path) -> None:
    root = Path(workspace_root).expanduser().resolve()
    try:
        workspace_path.relative_to(root)
    except ValueError as exc:
        raise SandboxExecutionError(
            f"workspace_path '{workspace_path}' is outside sandbox workspace root '{root}'."
        ) from exc


def _decision_for_resume_state(decision: ReviewDecision, state: RunState) -> ReviewDecision:
    pending_review = state.pending_review
    if state.status != "awaiting_review" or pending_review is None:
        raise ValueError("resume state must be awaiting review with a pending review.")
    if pending_review.review_id != decision.review_id:
        raise ValueError(
            f"resume state review_id '{pending_review.review_id}' does not match "
            f"decision review_id '{decision.review_id}'."
        )
    decision.validate_for(pending_review)
    if (
        decision.approved
        and decision.dag is None
        and pending_review.kind in {"initial_dag", "dag_replan"}
    ):
        if pending_review.proposed_dag is None:
            raise ValueError("Approved DAG review requires a submitted or pending proposed DAG.")
        return ReviewDecision(
            review_id=decision.review_id,
            approved=True,
            dag=pending_review.proposed_dag,
            review_level=decision.review_level,
            feedback=decision.feedback,
        )
    return decision


def _resolve_run_execution(execution: RunExecution, state: RunState | None) -> RunExecution:
    if state is None:
        return execution
    if execution != "local" and execution != state.execution:
        raise ValueError(
            f"Run state uses execution='{state.execution}', cannot override with '{execution}'."
        )
    return state.execution


def _agent_skills(agent: AutoAgent | ToolAgent | DagAgent) -> tuple[str, ...] | None:
    if agent.skills is None:
        return None
    return tuple(agent.skills)


def _has_agent_refs(agents: Iterable[ToolAgent | str] | str | None) -> bool:
    if agents is None:
        return False
    if isinstance(agents, str):
        return True
    return any(True for _ in agents)


def _explicit_agent_capability_ids(refs: Iterable[CapabilityRef] | None) -> tuple[str, ...]:
    if refs is None:
        return ()
    capability_ids: list[str] = []
    for ref in refs:
        if isinstance(ref, CapabilityBinding):
            capability_ids.append(ref.definition.id)
        elif isinstance(ref, str):
            capability_ids.append(ref)
    return tuple(dict.fromkeys(capability_ids))


def _agent_capability_id(ref: str) -> str:
    if not ref.startswith("agent."):
        raise ValueError("agent ids must use the 'agent.<name>' capability id form.")
    name = validate_agent_name(ref.removeprefix("agent."))
    return f"agent.{name}"


def _stream_event_from_runtime(event: dict[str, Any]) -> RunStreamEvent:
    """Map a runtime event payload onto the typed protocol."""
    data = dict(event)
    event_type = str(data.get("type") or "")

    if event_type in {"user_interaction_requested", "user_interaction_ended"}:
        return RunStreamEvent(
            type="user_interaction.requested" if event_type == "user_interaction_requested" else "user_interaction.ended",
            data=data["data"], run_id=data["run_id"],
        )

    if event_type == "run_started":
        return RunStreamEvent(
            type="run.started",
            data=RunStartedData(kind=str(data.get("kind") or "tool")),  # type: ignore[arg-type]
            run_id=_nullable_event_string(data.get("run_id")),
        )

    if event_type == "response_started":
        return RunStreamEvent(
            type="response.started",
            data=ResponseStartedData(**_response_event_context(data)),
        )

    if event_type == "response_token":
        channel = str(data.get("channel") or "")
        if channel not in {"reasoning", "content"}:
            raise ValueError(f"Runtime emitted unsupported response token channel: {channel!r}")
        return RunStreamEvent(
            type=f"response.{channel}.delta",  # type: ignore[arg-type]
            data=TextDeltaData(
                delta=str(data.get("delta", "")),
                **_response_event_context(data),
            ),
        )

    if event_type == "response_finished":
        return RunStreamEvent(
            type="response.finished",
            data=ResponseFinishedData(**_response_event_context(data)),
        )

    if event_type == "response_discarded":
        return RunStreamEvent(
            type="response.discarded",
            data=ResponseDiscardedData(error=data["error"], retry=data["retry"],
                                       **_response_event_context(data)),
        )

    if event_type == "tool_result_storage_warning":
        return RunStreamEvent(
            type="capability.result.storage_warning",
            data=ResultStorageWarningData(invocation_id=str(data.get("invocation_id", "")),
                                          warning=data["warning"]),
            run_id=_nullable_event_string(data.get("run_id")),
        )

    observation_types = {
        "context_compaction_progress": "context.compaction.progress",
        "context_compaction_ended": "context.compaction.ended",
        "model_call_observed": "model.call.observed",
    }
    if event_type in observation_types:
        return RunStreamEvent.model_validate({
            "type": observation_types[event_type],
            "run_id": _nullable_event_string(data.get("run_id")),
            # Scoped emitters also add attribution used by response/capability
            # events. Observation data keeps its existing strict public shape.
            "data": {key: value for key, value in data.items() if key not in {
                "type", "run_id", "parent_capability_id", "dag_id", "node_id",
            }},
        })

    if event_type == "context_compaction_started":
        return RunStreamEvent(
            type="context.compaction.started",
            data=ContextCompactionStartedData(
                item_count=int(data.get("item_count") or 0),
                compaction_id=data.get("compaction_id"),
                scope=str(data.get("scope") or "conversation"),
            ),
            run_id=_nullable_event_string(data.get("run_id")),
        )

    if event_type == "context_compacted":
        return RunStreamEvent(
            type="context.compaction.finished",
            data=ContextCompactionFinishedData(
                usage=ContextUsage.model_validate(data.get("usage") or {}),
                scope=str(data.get("scope") or "conversation"),
            ),
            run_id=_nullable_event_string(data.get("run_id")),
        )

    if event_type == "steer_queued":
        return RunStreamEvent(
            type="steer.queued",
            data=SteerQueuedData(
                steer_id=str(data.get("steer_id") or ""),
                content=str(data.get("content") or ""),
            ),
            run_id=_nullable_event_string(data.get("run_id")),
        )

    if event_type == "steer_applied":
        return RunStreamEvent(
            type="steer.applied",
            data=SteerAppliedData(
                steer_id=str(data.get("steer_id") or ""),
            ),
            run_id=_nullable_event_string(data.get("run_id")),
        )

    if event_type == "steer_discarded":
        return RunStreamEvent(
            type="steer.discarded",
            data=SteerDiscardedData(
                steer_id=str(data.get("steer_id") or ""),
                reason=str(data.get("reason") or "run_failed"),  # type: ignore[arg-type]
            ),
            run_id=_nullable_event_string(data.get("run_id")),
        )

    if event_type == "dag":
        dag = _coerce_dag(data.get("dag"))
        if dag is None:
            raise ValueError("Runtime emitted an empty DAG update.")
        return RunStreamEvent(type="dag.updated", data=DagUpdatedData(dag=dag))

    if event_type == "trace":
        trace = _coerce_trace(data.get("trace"))
        if trace is None:
            raise ValueError("Runtime emitted an empty trace update.")
        return RunStreamEvent(type="trace.updated", data=TraceUpdatedData(trace=trace))

    if event_type == "capability_call":
        return RunStreamEvent(
            type="capability.call.started",
            data=CapabilityCallStartedData(
                invocation_id=str(data.get("invocation_id", "")),
                capability_id=str(data.get("capability_id", "")),
                arguments=dict(data.get("arguments") or {}),
                **_capability_event_context(data),
            ),
        )

    if event_type == "capability_result":
        return RunStreamEvent(
            type="capability.call.completed",
            data=CapabilityCallCompletedData(
                invocation_id=str(data.get("invocation_id", "")),
                capability_id=str(data.get("capability_id", "")),
                content=str(data.get("content", "")),
                **_capability_event_context(data),
            ),
        )

    if event_type == "capability_error":
        return RunStreamEvent(
            type="capability.call.failed",
            data=CapabilityCallFailedData(
                invocation_id=str(data.get("invocation_id", "")),
                capability_id=str(data.get("capability_id", "")),
                content=str(data.get("content", "")),
                **_capability_event_context(data),
            ),
        )

    if event_type == "validating":
        return RunStreamEvent(
            type="validation.started",
            data=ValidationStartedData(message=str(data.get("message", ""))),
        )

    if event_type == "validation_passed":
        return RunStreamEvent(
            type="validation.passed",
            data=ValidationPassedData(
                summary=str(data.get("summary", "")),
                issues=_validation_issues(data.get("issues")),
            ),
        )

    if event_type == "retry":
        return RunStreamEvent(
            type="validation.retry",
            data=ValidationRetryData(
                summary=str(data.get("summary", "")),
                issues=_validation_issues(data.get("issues")),
                reason=str(data.get("reason", "")),
            ),
        )

    raise ValueError(f"Runtime emitted unsupported stream event type: {event_type!r}")


def _review_stream_event(
    review: PendingReview,
    *,
    run_id: str | None = None,
) -> RunStreamEvent:
    return RunStreamEvent(
        type="review.required",
        data=ReviewRequiredData(
            review_id=review.review_id,
            kind=review.kind,
            message=review.message,
        ),
        run_id=run_id,
    )


def _response_event_context(data: dict[str, Any]) -> dict[str, Any]:
    model_step = data.get("model_step")
    return {
        "response_id": str(data.get("response_id", "")),
        "message_id": _nullable_event_string(data.get("message_id")),
        "model_step": int(model_step) if model_step is not None else None,
        "run_id": _nullable_event_string(data.get("run_id")),
        "dag_id": _nullable_event_string(data.get("dag_id")),
        "node_id": _nullable_event_string(data.get("node_id")),
        "parent_capability_id": _nullable_event_string(data.get("parent_capability_id")),
    }


def _capability_event_context(data: dict[str, Any]) -> dict[str, str | None]:
    return {
        "run_id": _nullable_event_string(data.get("run_id")),
        "dag_id": _nullable_event_string(data.get("dag_id")),
        "node_id": _nullable_event_string(data.get("node_id")),
        "parent_capability_id": _nullable_event_string(data.get("parent_capability_id")),
    }


def _nullable_event_string(value: Any) -> str | None:
    return str(value) if value is not None else None


def _validation_issues(value: Any) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for item in value or []:
        if isinstance(item, ValidationIssue):
            issues.append(item)
            continue
        if isinstance(item, dict):
            issues.append(ValidationIssue.model_validate(item))
    return issues


def _coerce_dag(value: Any) -> DAG | None:
    if value is None or isinstance(value, DAG):
        return value
    if isinstance(value, dict):
        return DAG.model_validate(value)
    return None


def _coerce_trace(value: Any) -> RunTrace | None:
    if value is None or isinstance(value, RunTrace):
        return value
    if isinstance(value, dict):
        return RunTrace.model_validate(value)
    return None


def _register_capability(runtime: HarnessRuntime, capability: CapabilityBinding) -> CapabilityDefinition:
    definition, handler, supports_context = _capability_parts(capability)
    _register_capability_parts(
        runtime.capability_catalog,
        capability,
        expected_handler=handler,
        expected_supports_context=supports_context,
    )
    runtime.refresh_toolsets()
    return runtime.capability_catalog.get(definition.id) or definition


def _register_capability_parts(
    catalog,
    capability: CapabilityBinding,
    *,
    expected_handler: CapabilityHandler | None = None,
    expected_supports_context: bool | None = None,
) -> bool:
    definition, handler, supports_context = _capability_parts(capability)
    existing = catalog.get_entry(definition.id)
    expected_handler = expected_handler or handler
    expected_supports_context = (
        supports_context if expected_supports_context is None else expected_supports_context
    )
    if existing is not None:
        if _entry_matches_binding(existing, definition, expected_handler, expected_supports_context):
            return False
        raise ValueError(f"Capability '{definition.id}' is already registered with different config.")
    catalog.register(definition, handler, supports_context=supports_context)
    return True


def _validate_capability_binding_batch(
    catalog,
    capabilities: Iterable[CapabilityBinding],
    *,
    ignore_ids: Iterable[str] = (),
) -> None:
    ignored = set(ignore_ids)
    seen_ids: set[str] = set()
    seen_names: dict[str, str] = {}
    for capability in capabilities:
        definition, handler, supports_context = _capability_parts(capability)
        if definition.id in seen_ids:
            raise ValueError(f"Capability '{definition.id}' is already registered.")
        existing_seen_id = seen_names.get(definition.name)
        if existing_seen_id is not None:
            raise ValueError(
                f"Capability name '{definition.name}' is already registered by '{existing_seen_id}'."
            )
        seen_ids.add(definition.id)
        seen_names[definition.name] = definition.id
        existing = catalog.get_entry(definition.id)
        if definition.id not in ignored and _entry_matches_binding(
            existing,
            definition,
            handler,
            supports_context,
        ):
            continue
        if existing is not None and definition.id not in ignored:
            raise ValueError(f"Capability '{definition.id}' is already registered with different config.")
        catalog.validate_registerable(definition, ignore_ids=ignored)


def _entry_matches_binding(
    entry,
    definition: CapabilityDefinition,
    handler: CapabilityHandler,
    supports_context: bool,
) -> bool:
    return (
        entry is not None
        and entry.definition == definition
        and entry.handler is handler
        and entry.supports_context == supports_context
    )


def _capability_parts(capability: CapabilityBinding) -> tuple[CapabilityDefinition, CapabilityHandler, bool]:
    if not isinstance(capability, CapabilityBinding):
        raise TypeError("Expected a capability created with @dagent.tool.")
    return capability.definition, capability.handler, capability.supports_context


def _resolve_profile(
    profile: str | AgentProfile,
    *,
    profile_root: str | Path | None,
) -> AgentProfile:
    if isinstance(profile, AgentProfile):
        return profile
    if profile_root is not None:
        try:
            return ProfileStore(profile_root).load(profile)
        except FileNotFoundError:
            pass
    return load_builtin_profile(str(profile))


def _resolve_validator(
    validator: str | AgentProfile | ValidatorAgent | None,
    provider: ChatProvider,
    *,
    profile_root: str | Path | None,
) -> ValidatorAgent | None:
    if validator is None:
        return None
    if isinstance(validator, ValidatorAgent):
        return validator
    profile = (
        validator
        if isinstance(validator, AgentProfile)
        else _resolve_profile(validator, profile_root=profile_root)
    )
    return ValidatorAgent(provider=provider, profile=profile)

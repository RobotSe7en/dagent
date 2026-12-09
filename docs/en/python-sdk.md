# Python SDK Reference Map

For result display budgets, typed retention metadata and file/search pagination, see
[Tool Result Recovery](tool-result-recovery.md).

This page maps the current public Python SDK surface. It is intentionally a
reference map, not a full tutorial. Start with [Quick Start](quick-start.md) for
a first run, then use the feature guides linked below for details.

Install the package as `dagent-ai` and import it as `dagent`:

```bash
pip install dagent-ai
```

```python
import dagent
```

Image APIs: `ImageData`, `ImageReference`, `ImageInputPolicy`, `ImageInputError`,
`ArtifactUpload.model_input`, and the default `tool.read_image` capability; see
[Image Inputs](images.md).

In 0.11.6, image configuration adds `ImageNormalizationPolicy` and
`ImageRequestPolicy`; typed failures add `ImageDecodeError`, `ImageSnapshotError`,
`ImageRequestLimitExceeded` and `ImageCheckpointUpgradeRequired` at the package
root. `dagent.providers` exports `ImageModelPolicy`, `ImageTokenRule` and
`ImageTokenEstimate`. Evidence contracts live in `dagent.schemas.images`.
See [Image Processing and Budgets](image-processing-and-budgets.md).

## Common Starting Points

| Task | Start with |
| --- | --- |
| Overlap independent tool calls | [Parallel Tools](parallel-tools.md) |
| Configure runtime, provider, MCP, profiles, validation | [Runner and Configuration](runner-and-configuration.md) |
| Register Python tools or MCP tools | [Capabilities](capabilities.md) |
| Choose an agent type | [Agents](agents.md) |
| Register subagents for single-level delegation | [Agents](agents.md#subagent-delegation) |
| Build static workflows in code | [Static DAGs](static-dag.md) |
| Design or inspect a DAG without execution | [DAG Design](dag-design.md) |
| Use skills and managed skill installs | [Skills](skills.md) |
| Persist, stream, steer, review, or resume runs | [Results, Streaming, and Review](results-streaming-review.md) |
| Save conversation changes during execution | [Conversation Changes](conversation-changes.md) |
| Run examples | [Examples](../../examples/README.md) |

## Public Surface

Most applications start with `Runner`, `@dagent.tool`, `ToolAgent`,
`AutoAgent`, `DagAgent`, `Dag`, and `SkillStore`.

| Area | Public SDK |
| --- | --- |
| Runner and tools | `Runner`, `tool`, `CapabilityBinding`; `dagent.capabilities.python_tools` provides configured Python tool source loading helpers |
| Agents | `AutoAgent`, `ToolAgent`, `DagAgent` |
| Static DAGs | `Dag`, `Node`, `ConditionNode`, `Case`, `MapNode`, `LoopNode`, `item`, `InputRef`, `NodeOutputRef`, `ItemRef`, `CompareRef`, `LogicalRef`, `all_of`, `any_of`, `not_`, `ArtifactRef`, `ArtifactValueRef`, `FormatRef`, `validate_dag_spec`, `validate_dag_input`, `DAGInputValidationError` |
| DAG design | `Runner.design_dag` (including optional `RunStreamEvent` observation), `DAGDesignSelection`, `DAGDesignResult`, `DAGDesignProposal`, `DAGDesignNoChange`, `DAGDesignAnswer`, `DAGDesignFailure`, `DAGDiagnostic`, `DAGDiagnosticSeverity`, `inspect_dag_spec` |
| Profiles | `AgentProfile`, `ProfileStore`, `load_builtin_profile`, `list_builtin_profiles` |
| Skills | `SkillStore`, `SkillEntry`, `SkillView`, `SkillAmbiguousError`, `SkillNotFoundError`, `SkillPermissionError`, `SkillStoreError`, `default_skill_roots`, `default_managed_skill_root` |
| Conversations and context | `StreamPersistenceOptions`, `ConversationChangeBatch`, `ConversationState`, `UserMessage`, `AssistantMessage`, `ToolCallItem`, `ToolResultMessage`, `Attachment`, `InlineContent`, `ContentReference`, `ContextSummary`, `ContextPolicy`, `ContextUsage`, `ContextWindowExceeded`, `ReasoningEffort`, `ModelCallMetadata`, `ModelCallAttempt`, `ModelTokenUsage`, `ResultStoragePolicy` |
| Reviews and results | `RunResult` (`output_text` plus structured static `output_value`), `RunExecutionError`, `RunError`, `RunState`, `RunCheckpoint`, `ResolvedRunPlan`, `PlannerFrontend`, `RunStreamEvent`, `ReviewHandle`, `ReviewDecision`, `CapabilityReviewDecision`, `ReviewLevel` |
| Tool-run steering | `Runner.steer`, `SteerReceipt`, `SteerError`, `RunNotActiveError`, `RunNotSteerableError`, `SteerQueueFullError` |
| User interactions | `Runner.respond_to_interaction`, `Runner.abort_interaction`, `UserInteractionOptions`, `ToolContext`, `UserInteractionClient`, `ui_tools`, `UserInteractionOption`, `UserInteractionRequest`, `UserInteractionResponse`, `UserInteractionAnswer`, `UserInteractionAbandonment`, `UserInteractionEnded`, `UserInteractionError`, `UserInteractionCancelled`, `UserInteractionUnsupported`, `UserInteractionBusy`, `UserInteractionResponseRejected`, `UserInteractionFatalError`, `UserInteractionTimeout`, `UserInteractionUnavailable`, `UserInteractionDeliveryError`; see [User Interactions](user-interactions.md) |
| Runtime schemas | `ArtifactFileRef`, `ArtifactFileManifest`, `ArtifactUpload`, `Boundary`, `CapabilityDefinition`, `CapabilityInvocation`, `CapabilityPolicy`, `CapabilityResult`, `CapabilityScope`, `DAG`, `DAGRun`, `DAGSpec`, `ExecutionUsage`, `PendingReview`, `RiskLevel`, `RunExecution`, `RunTrace`, `DockerSandboxConfig`, `SandboxBackend`, `SandboxConfig` |
| Providers | `Provider`; `dagent.providers` also exports `ProviderCapabilities`, `ProtocolCapabilities`, `ProviderCapabilityWarning`, `ProviderCapabilityError`, `ProviderResponseError`, `ProviderRequestError`, `ProviderTokenCountError`, `ModelRequest`, `PreparedModelCall`, `ProviderReprepareRequired`, `ChatProvider`, `ChatResponse`, `ChatStreamEvent`, `StructuredOutputFormat`, `MockProvider`, `OpenAICompatibleProvider`, and `ToolCall` for capability inspection, custom providers, and tests |

Persistent ToolLoop streams add `Runner.acknowledge_changes` and `reject_changes`; review hosts use `Runner.validate_checkpoint`, `RunCheckpoint.review` and `pending_tool_invocations`. Upload contracts and checked filenames are public in `dagent.artifacts` (`ArtifactUpload`, `ArtifactPathError`, `UPLOAD_ROOT`, `validate_upload_filename`); resource access uses `Runner.resolve_runtime_path`. [Persistent stream V2](conversation-changes.md) requires no runtime-private imports.

In the **0.11.0** SDK, `ContentReference.sha256` is optional and is `None` for tool-output
overflow files, large values and artifacts; compaction archives keep a digest.
`FrozenResultDisplay.recovery` is `None` when no file holds the undisplayed text.
`Attachment.sha256` is `None` for new uploads. See [tool result
recovery](tool-result-recovery.md) and the [0.11.0 migration
notes](migration.md#0110).

Since 0.10.0, opt-in prompt-cache statistics extend the existing `ModelTokenUsage`
with nullable `cached_input_tokens`. See
[prompt cache usage](model-context-and-reasoning.md#prompt-cache-usage)
for capture configuration and record compatibility.

## Minimal Runner

```python
import dagent


provider = dagent.Provider(
    base_url="http://localhost:8000/v1",
    model="your-vllm-model",
    api_key="local",
)
runner = dagent.Runner(
    workspace="agent-workspace",
    runtime_directory=".runtime",
    provider=provider,
    extra_system_prompt=None,
)
```

dagent is an in-process SDK. Construct and close `Runner` in the process you
control. Process commands, health, credentials, persistence, scheduling, and
container lifecycle are host responsibilities; the SDK intentionally exposes
no worker or service loop.

Set `extra_system_prompt` to a non-blank string when every execution agent and
dynamic DAG planner on this runner needs the same additional literal
instruction. Review checkpoints freeze the run's initial value. See
[Runner and Configuration](runner-and-configuration.md) for ordering, scope,
validation, and exclusions.

An absolute `runtime_directory` stores SDK-private resources outside the run
workspace. Their references remain logical `.runtime/...` paths; hosts can call
`Runner.resolve_runtime_path(path, workspace_path=...)` to locate the physical
file. See [external runtime storage](runner-and-configuration.md#store-private-runtime-files-outside-the-workspace)
for the layout, tool access and continuation rules.

## Minimal Tool

```python
@dagent.tool
def search(q: str) -> str:
    return f"found:{q}"


runner.add_tool(search)
```

Python function tools use `tool.<name>` capability ids. MCP tools use
`mcp.<server>.<tool>` capability ids. The old `custom_tool.*` kind is not a
public compatibility alias.

## Minimal Agent Run

```python
agent = dagent.ToolAgent(profile="conversation", capabilities=["tool.search"])

result = await runner.run(
    agent,
    input="Search for dagent.",
)
print(result.output_text)
```

## Minimal Agent Delegation

```python
helper = dagent.ToolAgent(
    profile="conversation",
    name="helper",
    capabilities=["tool.search"],
    review="fast",
)
runner.add_agent(helper)

agent = dagent.DagAgent(
    capabilities=["tool.read_file"],
    agents=["agent.helper"],
)
```

Registered subagents are single-level delegates. Their own `agents` field must
be empty, and top-level runs expose them with `agents=[...]` or
`agents="registered"`.

## Minimal Static DAG Run

```python
dag = dagent.Dag("research", input=str)
node = dagent.Node("search", target=search, inputs={"q": dag.input})
dag.add_node(node)
dag.output = node.output

result = await runner.run(dag, graph_input="dagent")
print(result.output_text)
```

## Version-Aware Notes

Provider configuration types `ProviderConfig` and `ReasoningMapping` live in
`dagent.config`; they are not package-root exports. The optional
[`reasoning_mapping`](model-context-and-reasoning.md#custom-reasoning-fields-and-effort-names)
feature is available since 0.9.19 and supports Python dictionaries, typed models, and YAML.

- This project has released public SDK contracts. Treat documented behavior,
  capability ids, configuration semantics, and runnable examples as user-facing
  contracts.
- Future updates preserve backward compatibility with released public SDK
  contracts, including accepted inputs, defaults, configuration precedence, and
  result/event schemas. New features are opt-in; existing applications do not
  need source or configuration changes to keep working.
- Public breaking changes require explicit maintainer authorization and a
  versioned migration/deprecation plan, regression coverage, updated examples,
  and [Migration Notes](migration.md). Deprecation alone does not remove support.
- Keep this page synchronized with `dagent/__init__.py`.

Since 0.10.1, provider wrappers can request budget-checked re-preparation and
explicit effort omission. `Runner(context_observability=True)` enables request
observations and summary progress. These extensions live in `dagent.providers`;
see [provider wrappers and observations](model-context-and-reasoning.md#provider-wrappers-and-observations).

## Optional response recovery

`ToolAgent` and `AutoAgent` append the optional `response_retries=0` setting.
`ResolvedRunPlan` persists nonzero values for review recovery and fingerprints;
default values preserve released plan/checkpoint serialization and schema version.
`UserMessage.purpose` defaults to omission. `response.discarded` is a typed stream
event; event data classes live in `dagent.result`. See [Agents](agents.md) and
[Results and streaming](results-streaming-review.md).

## Optional run retention

`Runner`, `Runner.from_config` and `Runner.derive` accept `max_retained_runs`.
It controls only in-process retention and is absent from plans and fingerprints.
The default is `None`; `derive` distinguishes omission (inherit) from explicit
`None` (unlimited). See [Runner configuration](runner-and-configuration.md) for
query, review, cache ownership and memory semantics.

## Skill authoring and distillation exports

`SkillStoreProtocol`, `MutableSkillStoreProtocol`, `SkillStorageLimits`, `SkillBinaryAsset`, `SkillWriteContext`, `SkillWriteValidator`, `SkillValidationError`, `skill_authoring_tools`, `builtin_skill_dir`, `load_builtin_skill`, `PromptSkill`.

`Runner.distill_skills`, `Runner.wait_for_distillations`, `SkillDistillationConfig`, `SkillDistillationPolicy`, `SkillDistillationSignal`, `SkillDistillationAssessment`, `SkillDistillationTrigger`, `DistilledSkillRecord`, `SkillDistillationResult`, `evaluate_distillation_signals`.

[Guide](skill-distillation.md). New Runner configuration is optional and inherited by `derive`; custom stores are passed through unchanged.

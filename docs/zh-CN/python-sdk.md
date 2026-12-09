# Python SDK 参考地图

结果展示预算、类型化保留元信息及文件/搜索分页，见[工具结果恢复](tool-result-recovery.md)。

本页映射当前公开 Python SDK surface。它是参考地图，不是完整教程。第一次运行请从
[快速开始](quick-start.md)开始，然后阅读下方链接的功能指南。

安装包名是 `dagent-ai`，导入名是 `dagent`：

```bash
pip install dagent-ai
```

```python
import dagent
```

图片能力：`ImageData`、`ImageReference`、`ImageInputPolicy`、`ImageInputError`、
`ArtifactUpload.model_input` 和默认的 `tool.read_image` capability，参见[图片输入](images.md)。

0.11.6 新增根导出的 `ImageNormalizationPolicy`、`ImageRequestPolicy`，以及
`ImageDecodeError`、`ImageSnapshotError`、`ImageRequestLimitExceeded`、
`ImageCheckpointUpgradeRequired`。`dagent.providers` 导出 `ImageModelPolicy`、
`ImageTokenRule`、`ImageTokenEstimate`，证据类型位于 `dagent.schemas.images`。
详见[图片处理与预算](image-processing-and-budgets.md)。

## 常用入口

| 任务 | 从这里开始 |
| --- | --- |
| 并行执行独立工具调用 | [工具并行](parallel-tools.md) |
| 配置 runtime、provider、MCP、profiles、validation | [Runner 和配置](runner-and-configuration.md) |
| 注册 Python tools 或 MCP tools | [Capabilities](capabilities.md) |
| 选择 agent 类型 | [Agents](agents.md) |
| 注册用于单层委派的子 agent | [Agents](agents.md#子-agent-委派) |
| 在代码中构建静态 workflow | [静态 DAGs](static-dag.md) |
| 不执行地设计或检查 DAG | [DAG 设计](dag-design.md) |
| 使用 skills 和 managed skill installs | [Skills](skills.md) |
| 持久化、stream、steer、review 或 resume runs | [结果、流式输出和 Review](results-streaming-review.md) |
| 在执行过程中保存会话变化 | [会话变化](conversation-changes.md) |
| 运行示例 | [Examples](../../examples/README.md) |

## 公开 Surface

大多数应用会从 `Runner`、`@dagent.tool`、`ToolAgent`、`AutoAgent`、`DagAgent`、
`Dag` 和 `SkillStore` 开始。

| Area | Public SDK |
| --- | --- |
| Runner and tools | `Runner`, `tool`, `CapabilityBinding`；`dagent.capabilities.python_tools` 提供配置化 Python tool source loading helpers |
| Agents | `AutoAgent`, `ToolAgent`, `DagAgent` |
| Static DAGs | `Dag`, `Node`, `ConditionNode`, `Case`, `MapNode`, `LoopNode`, `item`, `InputRef`, `NodeOutputRef`, `ItemRef`, `CompareRef`, `LogicalRef`, `all_of`, `any_of`, `not_`, `ArtifactRef`, `ArtifactValueRef`, `FormatRef`, `validate_dag_spec`, `validate_dag_input`, `DAGInputValidationError` |
| DAG design | `Runner.design_dag`（包括可选的 `RunStreamEvent` 观察）、`DAGDesignSelection`, `DAGDesignResult`, `DAGDesignProposal`, `DAGDesignNoChange`, `DAGDesignAnswer`, `DAGDesignFailure`, `DAGDiagnostic`, `DAGDiagnosticSeverity`, `inspect_dag_spec` |
| Profiles | `AgentProfile`, `ProfileStore`, `load_builtin_profile`, `list_builtin_profiles` |
| Skills | `SkillStore`, `SkillEntry`, `SkillView`, `SkillAmbiguousError`, `SkillNotFoundError`, `SkillPermissionError`, `SkillStoreError`, `default_skill_roots`, `default_managed_skill_root` |
| Conversations and context | `StreamPersistenceOptions`, `ConversationChangeBatch`, `ConversationState`, `UserMessage`, `AssistantMessage`, `ToolCallItem`, `ToolResultMessage`, `Attachment`, `InlineContent`, `ContentReference`, `ContextSummary`, `ContextPolicy`, `ContextUsage`, `ContextWindowExceeded`, `ReasoningEffort`, `ModelCallMetadata`, `ModelCallAttempt`, `ModelTokenUsage`, `ResultStoragePolicy` |
| Reviews and results | `RunResult`（包含 `output_text` 和静态结构化 `output_value`）、`RunExecutionError`, `RunError`, `RunState`, `RunCheckpoint`, `ResolvedRunPlan`, `PlannerFrontend`, `RunStreamEvent`, `ReviewHandle`, `ReviewDecision`, `CapabilityReviewDecision`, `ReviewLevel` |
| Tool-run steering | `Runner.steer`, `SteerReceipt`, `SteerError`, `RunNotActiveError`, `RunNotSteerableError`, `SteerQueueFullError` |
| User interactions | `Runner.respond_to_interaction`, `Runner.abort_interaction`, `UserInteractionOptions`, `ToolContext`, `UserInteractionClient`, `ui_tools`, `UserInteractionOption`, `UserInteractionRequest`, `UserInteractionResponse`, `UserInteractionAnswer`, `UserInteractionAbandonment`, `UserInteractionEnded`, `UserInteractionError`, `UserInteractionCancelled`, `UserInteractionUnsupported`, `UserInteractionBusy`, `UserInteractionResponseRejected`, `UserInteractionFatalError`, `UserInteractionTimeout`, `UserInteractionUnavailable`, `UserInteractionDeliveryError`；见[用户交互](user-interactions.md) |
| Runtime schemas | `ArtifactFileRef`, `ArtifactFileManifest`, `ArtifactUpload`, `Boundary`, `CapabilityDefinition`, `CapabilityInvocation`, `CapabilityPolicy`, `CapabilityResult`, `CapabilityScope`, `DAG`, `DAGRun`, `DAGSpec`, `ExecutionUsage`, `PendingReview`, `RiskLevel`, `RunExecution`, `RunTrace`, `DockerSandboxConfig`, `SandboxBackend`, `SandboxConfig` |
| Providers | `Provider`；`dagent.providers` 也导出 `ProviderCapabilities`, `ProtocolCapabilities`, `ProviderCapabilityWarning`, `ProviderCapabilityError`, `ProviderResponseError`, `ProviderRequestError`, `ProviderTokenCountError`, `ModelRequest`, `PreparedModelCall`, `ProviderReprepareRequired`, `ChatProvider`, `ChatResponse`, `ChatStreamEvent`, `StructuredOutputFormat`, `MockProvider`, `OpenAICompatibleProvider`, `ToolCall`，用于能力查看、custom providers 和 tests |

ToolLoop 持久化流新增 `Runner.acknowledge_changes/reject_changes`；审核宿主使用 `Runner.validate_checkpoint`、`RunCheckpoint.review/pending_tool_invocations`。上传契约和文件名校验位于公开 `dagent.artifacts`（`ArtifactUpload`、`ArtifactPathError`、`UPLOAD_ROOT`、`validate_upload_filename`），资源访问使用 `Runner.resolve_runtime_path`。[持久化流 V2](conversation-changes.md) 无需导入运行时私有模块。

在 **0.11.0** SDK 中，`ContentReference.sha256` 改为可选：工具输出溢出文件、大值和产物均为 `None`，
压缩归档仍带摘要。没有文件保存未展示文本时，`FrozenResultDisplay.recovery` 为 `None`。
新上传附件的 `Attachment.sha256` 为 `None`。详见
[工具结果恢复](tool-result-recovery.md)和 [0.11.0 迁移说明](migration.md#0110)。

自 0.10.0 起，显式缓存统计为现有 `ModelTokenUsage` 增加可空的 `cached_input_tokens`。
采集配置及记录兼容性见
[提示缓存用量](model-context-and-reasoning.md#提示缓存用量)。

## 最小 Runner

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

达智是进程内 SDK。请在你控制的进程中构造并关闭 `Runner`。进程命令、健康检查、
凭证、持久化、调度和容器生命周期由 host 负责；SDK 不提供 worker 或 service loop。

如果这个 runner 上的所有执行 agent 和动态 DAG planner 都需要同一条额外字面指令，
可把 `extra_system_prompt` 设为非空字符串。Review checkpoint 会冻结当前 run 的初始值。
参数顺序、适用范围、校验和排除项见[Runner 和配置](runner-and-configuration.md)。

绝对路径 `runtime_directory` 会把 SDK 私有资源放到运行工作区外，结果引用仍使用逻辑路径
`.runtime/...`。宿主可以调用 `Runner.resolve_runtime_path(path, workspace_path=...)`
定位真实文件。布局、工具访问和续跑规则见[外置运行存储](runner-and-configuration.md#将-sdk-私有运行文件放到工作区外)。

## 最小 Tool

```python
@dagent.tool
def search(q: str) -> str:
    return f"found:{q}"


runner.add_tool(search)
```

Python function tools 使用 `tool.<name>` capability ids。MCP tools 使用
`mcp.<server>.<tool>` capability ids。旧的 `custom_tool.*` kind 不是公开兼容别名。

## 最小 Agent Run

```python
agent = dagent.ToolAgent(profile="conversation", capabilities=["tool.search"])

result = await runner.run(
    agent,
    input="Search for 达智.",
)
print(result.output_text)
```

## 最小 Agent 委派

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

已注册子 agent 是单层委派目标。子 agent 自己的 `agents` 字段必须为空；顶层 run
通过 `agents=[...]` 或 `agents="registered"` 暴露这些子 agent。

## 最小静态 DAG Run

```python
dag = dagent.Dag("research", input=str)
node = dagent.Node("search", target=search, inputs={"q": dag.input})
dag.add_node(node)
dag.output = node.output

result = await runner.run(dag, graph_input="达智")
print(result.output_text)
```

## 版本感知说明

Provider 配置类型 `ProviderConfig` 和 `ReasoningMapping` 位于 `dagent.config`，
不从包根导出。可选的
[`reasoning_mapping`](model-context-and-reasoning.md#自定义思考字段与强度名称)
功能自 0.9.19 起可用，支持 Python 字典、类型化模型及 YAML 配置。

- 本项目已经发布公开 SDK contracts。文档化行为、capability ids、配置语义和可运行示例
  都应视为面向用户的契约。
- 后续更新保持与已发布公开 SDK 契约的向后兼容，包括已接受的输入、默认值、配置优先级
  以及结果和事件 schema。新功能显式启用，已有应用无需修改源码或配置即可继续运行。
- 公开破坏性变更必须获得维护者的明确授权，并提供版本化的迁移和弃用计划、回归测试、
  更新后的示例及[迁移说明](migration.md)。仅声明弃用不代表终止支持。
- 本页应与 `dagent/__init__.py` 保持同步。

自 0.10.1 起，包装 provider 可以请求重新准备并校验预算，或显式省略思考强度。
`Runner(context_observability=True)` 开启请求观测与摘要进度。扩展契约位于
`dagent.providers`，见[Provider 扩展与观测](model-context-and-reasoning.md#provider-包装与观测)。

## 可选响应恢复

`ToolAgent`、`AutoAgent` 在配置末尾增加可选的 `response_retries=0`。
`ResolvedRunPlan` 保存非零值并纳入指纹，用于审批恢复；默认值保留已发布 plan、
checkpoint 的序列化形状和 schema version。`UserMessage.purpose` 默认省略。
`response.discarded` 是类型化流事件，事件数据类位于 `dagent.result`。
参见 [Agents](agents.md) 和[结果与流式](results-streaming-review.md)。

## 可选 run 保留上限

`Runner`、`Runner.from_config`、`Runner.derive` 支持 `max_retained_runs`。
它只控制进程内保留，不进入 plan 或指纹。默认 `None`；`derive` 区分省略（继承）
与显式 `None`（无限）。查询、审批、缓存归属和内存语义见
[Runner 配置](runner-and-configuration.md)。

## 技能编写与沉淀导出

`SkillStoreProtocol`, `MutableSkillStoreProtocol`, `SkillStorageLimits`, `SkillBinaryAsset`, `SkillWriteContext`, `SkillWriteValidator`, `SkillValidationError`, `skill_authoring_tools`, `builtin_skill_dir`, `load_builtin_skill`, `PromptSkill`.

`Runner.distill_skills`, `Runner.wait_for_distillations`, `SkillDistillationConfig`, `SkillDistillationPolicy`, `SkillDistillationSignal`, `SkillDistillationAssessment`, `SkillDistillationTrigger`, `DistilledSkillRecord`, `SkillDistillationResult`, `evaluate_distillation_signals`.

[使用指南](skill-distillation.md)。新增 Runner 配置均可选，`derive` 继承配置，自定义 Store 保持对象身份。

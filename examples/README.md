# Runnable Examples

These examples use the current public Python SDK. Run them from the repository
root with `uv run python -m examples.<module>`.

Most examples use `MockProvider`, so they do not require network access or model
credentials.

Image input examples ([English](../docs/en/images.md), [简体中文](../docs/zh-CN/images.md)):

- `image_processing.py`: configure runtime image sizing, reuse variants and inspect actual request evidence ([English](../docs/en/image-processing-and-budgets.md), [简体中文](../docs/zh-CN/image-processing-and-budgets.md)).
- `image_uploads.py`: explicitly mark uploaded images as visual inputs.
- `image_history.py`: continue twenty image turns, summarize older visual history and retain snapshot references.
- `image_reading.py`: inspect an existing workspace file with the default `tool.read_image` tool.
- `image_validation.py`: validate dynamic DAG image results and request a corrected answer.
- `image_mcp.py`: receive an image from a real local stdio MCP server (`--extra mcp`).
- `static_dag_images.py`: let an Agent node explicitly read its declared artifact.

Run with `uv run python -m examples.image_uploads` (replace the module name for
other examples); MCP uses `uv run --extra mcp python -m examples.image_mcp`.
These examples use deterministic model replies to demonstrate SDK wiring.

## Example Map

| Example | Demonstrates | Related docs |
| --- | --- | --- |
| `skill_templates_and_save.py` | Select a native template, view its image, and save an incremental skill update offline. | [Skill Authoring](../docs/en/skill-distillation.md), [技能编写](../docs/zh-CN/skill-distillation.md) |
| `skill_auto_distillation.py` | Finish a task, independently distill a skill, and reuse it in a new run. | [Background Distillation](../docs/en/skill-distillation.md), [后台沉淀](../docs/zh-CN/skill-distillation.md) |
| `parallel_tools.py` | Rolling parallel tools, progress callbacks, an exclusive barrier and model-order results without credentials. | [Parallel Tools](../docs/en/parallel-tools.md) |
| `user_interactions.py` | Four interaction tools, custom context waits, abandonment, and result persistence ACK using an offline host queue. | [User Interactions](../docs/en/user-interactions.md) |
| `editable_uploads.py` | Upload, edit, and read current file contents across runs using the same workspace. | [Runner and Configuration](../docs/en/runner-and-configuration.md#editing-uploaded-files) |
| `batch_tool_review.py` | Exact replace-all editing, mixed batch review, saved-queue resume and shell execution | [Capabilities](../docs/en/capabilities.md), [Review](../docs/en/results-streaming-review.md) |
| `deepseek_replay.py` | Opt-in, bounded official DeepSeek tool-replay acceptance using synthetic data. | [Model context and reasoning](../docs/en/model-context-and-reasoning.md#deepseek-chat-tool-replay) |
| `tool_result_recovery.py` | Fit large tool results into a small model window for a `read_file` agent, recover the overflow file, inspect display cursors, page through searches, and run shell commands offline. | [Tool result recovery](../docs/en/tool-result-recovery.md) |
| `external_runtime_directory.py` | Keep overflow files outside the model workspace, read them through logical paths, and continue in a new workspace without restoring them. | [Runner and Configuration](../docs/en/runner-and-configuration.md#store-private-runtime-files-outside-the-workspace) |
| `tool_agent.py` | Register a Python tool and run a profile-backed `ToolAgent`. | [Agents](../docs/en/agents.md), [Capabilities](../docs/en/capabilities.md) |
| `model_failure.py` | Inspect retained tool errors and an inert reasoning-only final response. | [Model contracts](../docs/en/model-context-and-reasoning.md), [Results](../docs/en/results-streaming-review.md) |
| `reasoning_mapping.py` | Map effort fields for Chat, Responses, and compaction; send structured formats without OpenAPI declarations using an offline endpoint. | [Reasoning mappings](../docs/en/model-context-and-reasoning.md#custom-reasoning-fields-and-effort-names), [Capability discovery](../docs/en/model-context-and-reasoning.md#capability-discovery-and-protocol-selection) |
| `reasoning_gateway.py` | Send effort and replay assistant reasoning through an open-schema gateway, with streaming and one tool execution, entirely offline. | [Capability discovery](../docs/en/model-context-and-reasoning.md#capability-discovery-and-protocol-selection) |
| `prepared_count_reprepare.py` | Handle a synthetic render rejection in a host wrapper; let the SDK prepare, count, and budget the replacement before sending it. | [Provider wrappers](../docs/en/model-context-and-reasoning.md#provider-wrappers-and-observations) |
| `cache_usage.py` | Inspect opt-in synthetic cache counts, explicit zero and unknown usage through Chat, Responses, and streaming without network access. | [Prompt cache usage](../docs/en/model-context-and-reasoning.md#prompt-cache-usage) |
| `context_management.py` | Observe request usage and fixed-heading Markdown checkpoints with source aliases through repeated offline cache-aware compaction, then restore source archives into another workspace. | [Long-running ToolAgent context](../docs/en/model-context-and-reasoning.md) |
| `vllm_context_soak.py` | Explicitly opt into a live vLLM cache probe and timed long-task acceptance run; write observed metrics and failure snapshots. | [Long-running ToolAgent context](../docs/en/model-context-and-reasoning.md) |
| `agent_delegation.py` | Register a leaf subagent and expose it to a top-level `ToolAgent`. | [Agents](../docs/en/agents.md) |
| `auto_agent.py` | Let the runtime choose direct tool use or dynamic DAG execution. | [Agents](../docs/en/agents.md) |
| `dynamic_dag_agent.py` | Run a `DagAgent` that plans, executes a tool node, and returns a final answer. | [Agents](../docs/en/agents.md), [Results, Streaming, and Review](../docs/en/results-streaming-review.md) |
| `dynamic_dag_builder_agent.py` | Use the restricted SDK Builder planner frontend without executing generated Python. | [Agents](../docs/en/agents.md), [Runner and Configuration](../docs/en/runner-and-configuration.md) |
| `dag_design.py` | Observe provider reasoning while creating and validating a typed DAG candidate without creating a run or executing tools. | [DAG Design](../docs/en/dag-design.md) |
| `static_dag.py` | Build and execute a static DAG with artifacts and a context-aware tool. | [Static DAGs](../docs/en/static-dag.md), [Capabilities](../docs/en/capabilities.md) |
| `static_dag_artifact_files.py` | Materialize input artifact uploads and fan their safe file metadata out with a `MapNode`. | [Static DAGs](../docs/en/static-dag.md) |
| `static_rag.py` | Feed retrieval output into an agent node through optional reference content. | [Static DAGs](../docs/en/static-dag.md) |
| `control_flow.py` | Use an exclusive condition node, map fan-out, an embedded subgraph, and a bounded loop in one static DAG. | [Static DAGs](../docs/en/static-dag.md) |
| `conversation_changes.py` | Read persistent ToolLoop events with an independent writer/ACK task, resume a trace-free review in a fresh Runner, replay a host journal and restore files into a moved workspace. | [Conversation Changes](../docs/en/conversation-changes.md) |
| `streaming.py` | Consume `Runner.stream(...)` typed events, final results, and failure audit snapshots. | [Results, Streaming, and Review](../docs/en/results-streaming-review.md) |
| `steering.py` | Queue guidance for an active root `ToolAgent` and observe typed steer events. | [Results, Streaming, and Review](../docs/en/results-streaming-review.md#steer-an-active-tool-agent-run) |
| `runtime_registration_and_skills.py` | Add tools and skill roots at runtime, then use `SkillStore` directly. | [Runner and Configuration](../docs/en/runner-and-configuration.md), [Skills](../docs/en/skills.md) |
| `local_test_mcp.py` | Run a local stdio MCP server for registration and tool-call diagnostics. | [Runner and Configuration](../docs/en/runner-and-configuration.md), [Capabilities](../docs/en/capabilities.md) |
| `quickstart.py` | Stream a model-backed quickstart agent against a real provider. | [Quick Start](../docs/en/quick-start.md), [Installation](../docs/en/installation.md) |

## Run Examples

```bash
uv run python -m examples.tool_agent
uv run python -m examples.model_failure
uv run python -m examples.reasoning_mapping
uv run python -m examples.reasoning_gateway
uv run python -m examples.prepared_count_reprepare
uv run python -m examples.cache_usage
uv run python -m examples.context_management
uv run python -m examples.editable_uploads
uv run python -m examples.agent_delegation
uv run python -m examples.auto_agent
uv run python -m examples.dynamic_dag_agent
uv run python -m examples.dynamic_dag_builder_agent
uv run python -m examples.dag_design
uv run python -m examples.static_dag
uv run python -m examples.static_dag_artifact_files
uv run python -m examples.static_rag
uv run python -m examples.control_flow
uv run python -m examples.streaming
uv run python -m examples.conversation_changes
uv run python -m examples.steering
uv run python -m examples.runtime_registration_and_skills
```

`examples.quickstart` uses a real provider configuration and requires a matching
API key environment variable:

```bash
uv run python -m examples.quickstart
```

`examples.vllm_context_soak` requires an explicitly supplied vLLM endpoint and
model. Read its `--help` before using `--live`; it sends real inference requests.
The default acceptance targets are 60 minutes, 200 tool executions and five
compaction commits. The server must expose real cache usage to pass the cache
probe; missing usage is reported as unobserved. It never clears a shared cache.

## MCP Note

MCP runtime registration is available through:

- `Runner.add_mcp_server(name, config)`
- `Runner.replace_mcp_server(name, config)`
- `Runner.remove_mcp_server(name)`

MCP requires the optional MCP extra. To test local stdio MCP registration from
the WebUI, add a server with command `uv` and args `--directory`, this
repository root, `run`, `python`, `-m`, `examples.local_test_mcp`. The test
server's `echo` tool intentionally waits 130 seconds before returning so MCP
tool timeout handling can be verified by setting `tool_timeout` below 130
seconds.

`model_failure.py` also demonstrates `invalid_tool_call` diagnostics and opt-in response retries with `response.discarded`; see [Agents](../docs/en/agents.md) and [Results and streaming](../docs/en/results-streaming-review.md).

`run_retention.py` demonstrates `max_retained_runs`, exported checkpoints, conversation continuation and `derive` inheritance; see [Runner configuration](../docs/en/runner-and-configuration.md).

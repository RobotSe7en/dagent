# 达智中文文档

本目录是达智的简体中文用户文档。项目根目录的
[`README.md`](../../README.md) 仍然是项目门面，包含项目介绍和核心架构；
这里的页面聚焦安装、SDK 使用、功能指南和已发布行为。

英文文档入口见 [docs/en/README.md](../en/README.md)。

- [图片输入](images.md)：显式上传、工作区读取、MCP 图片回传和视觉上下文（自 0.11.4 起）。
- [图片处理与预算](image-processing-and-budgets.md)：运行侧归一化、模型派生、尺寸估算与请求证据（0.11.6）。

## 从这里开始

- 第一次使用达智：阅读[快速开始](quick-start.md)。
- 配置环境：阅读[安装](installation.md)。
- 先理解模型：阅读[核心概念](concepts.md)。
- 查询公开 SDK 名称：阅读 [Python SDK 参考地图](python-sdk.md)。

## 功能指南

- [工具并行](parallel-tools.md)：显式启用滚动执行、独占工具、MCP 声明和有序结果（自 0.11.3 起）。

- [用户交互](user-interactions.md)：显式启用工具请求、宿主异步应答、截止时间和原调用继续。
- [会话变化](conversation-changes.md)：ToolLoop 持久化流 V2、显式 ACK、自主重建、无 trace 审核和文件。
- [工具结果恢复](tool-result-recovery.md)：展示预算、原文保存、分页和存储故障。

- [Runner 和配置](runner-and-configuration.md)：provider、`Runner(...)`、
  `Runner.from_config(...)`、validation、MCP 注册和运行时 capability 管理。
- [模型上下文与推理](model-context-and-reasoning.md)：私有 vLLM 的 Chat/Responses
  选择、reasoning 回放、token 计数和压缩。
- [Capabilities](capabilities.md)：Python 工具、MCP capability id、结构化结果、
  policy 和 boundary。
- [Agents](agents.md)：什么时候使用 `ToolAgent`、`AutoAgent` 或 `DagAgent`。
- [静态 DAG](static-dag.md)：类型化 graph input、节点输出引用、artifact、显式边、
  控制流、子图和循环。
- [DAG 设计](dag-design.md)：在不执行 capability、也不创建 run 的前提下创建、修改、
  检查或解释类型化 DAG 候选。
- [技能编写与后台沉淀](skill-distillation.md)：按需保存、独立后台任务与宿主队列委派。
- [Skills](skills.md)：skill roots、managed installs、`SkillStore`、关联文件和
  agent 级 skill 可见性。
- [结果、流式输出和 Review](results-streaming-review.md)：`RunResult`、
  `RunCheckpoint`、streaming events、共享 execution budgets、resume 和持久化。
- [API 后端持久化](api-backend-persistence.md)：项目、会话、run state 存储、
  review resume 和企业化存储路径。
- [0.8 Host 迁移](host-migration-0.8.md)：API/enterprise host 必须实施的持久化、
  请求 shape、审计和外置结果变更。

## 运维和升级

- [故障排查](troubleshooting.md)：常见安装、provider、MCP、capability、DAG
  validation 和 review 问题。
- [版本说明](release-notes.md)：新增能力、旧回调移除及验证。
- [迁移说明](migration.md)：已发布接口变化和升级说明。
- [动态 DAG 生成计划](dynamic-dag-generation-plan.md)：类型化 planner spec 和受限
  SDK builder 的分阶段开发路线；该页面不描述已发布行为。
- [示例](../../examples/README.md)：可运行脚本以及对应的文档页面。

## 文档原则

- 这里描述的公开 SDK 行为视为面向用户的契约。
- 除非页面另有说明，示例都应从仓库根目录运行。
- 功能页应链接回 SDK 参考地图，而不是复制过长的参考表。
- 公开行为变化时，应在同一次变更里更新相关文档和示例。

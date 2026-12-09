# dagent Documentation

This directory contains the English user-facing documentation for dagent. The
root [`README.md`](../../README.md) introduces the project and keeps the
architecture overview close to the project identity. The pages here focus on
installation, SDK usage, feature guides, and released behavior.

Simplified Chinese documentation is available at
[docs/zh-CN/README.md](../zh-CN/README.md).

- [Image Inputs](images.md): explicit uploads, workspace reads, MCP images and visual context (since 0.11.4).
- [Image Processing and Budgets](image-processing-and-budgets.md): runtime normalization, model derivatives and request evidence (0.11.6).

## Start Here

- New to dagent: read [Quick Start](quick-start.md).
- Setting up an environment: read [Installation](installation.md).
- Trying to understand the model first: read [Core Concepts](concepts.md).
- Looking up public SDK names: read [Python SDK Reference Map](python-sdk.md).

## Feature Guides

- [Parallel Tools](parallel-tools.md): opt-in rolling execution, exclusive tools, MCP declarations and ordered results (since 0.11.3).

- [User Interactions](user-interactions.md): opt-in tool requests, asynchronous host responses, deadlines, and original-call continuation.
- [Conversation Changes](conversation-changes.md): ToolLoop persistent stream V2,
  explicit ACK, host reconstruction, trace-free review and files.
- [Tool Result Recovery](tool-result-recovery.md): display budgets, saved output, pagination and storage failures.

- [Runner and Configuration](runner-and-configuration.md): providers,
  `Runner(...)`, `Runner.from_config(...)`, validation, MCP registration, and
  runtime capability management.
- [Model Context and Reasoning](model-context-and-reasoning.md): private vLLM
  Chat/Responses selection, reasoning replay, token counting, and compaction.
- [Capabilities](capabilities.md): Python tools, MCP capability ids, structured
  results, policies, and boundaries.
- [Agents](agents.md): when to use `ToolAgent`, `AutoAgent`, or `DagAgent`.
- [Static DAGs](static-dag.md): typed graph input, node output references,
  artifacts, explicit edges, control flow, subgraphs, and loops.
- [DAG Design](dag-design.md): create, revise, inspect, or explain typed DAG
  candidates without executing capabilities or creating runs.
- [Skill Authoring and Background Distillation](skill-distillation.md): opt-in saves, independent background tasks and host queue delegation.
- [Skills](skills.md): skill roots, managed installs, `SkillStore`, linked
  files, and agent-level skill visibility.
- [Results, Streaming, and Review](results-streaming-review.md): `RunResult`,
  `RunCheckpoint`, streaming events, shared execution budgets, resume, and
  persistence.
- [API Backend Persistence](api-backend-persistence.md): projects,
  conversations, stored run state, review resume, and enterprise storage paths.
- [Host migration for 0.8](host-migration-0.8.md): required persistence,
  request-shape, audit, and externalized-result changes for API/enterprise hosts.

## Operations

- [Troubleshooting](troubleshooting.md): common setup, provider, MCP,
  capability, DAG validation, and review issues.
- [Release Notes](release-notes.md): additions, authorized callback removal and verification.
- [Migration Notes](migration.md): released-surface changes and upgrade notes.
- [Dynamic DAG Generation Plan](dynamic-dag-generation-plan.md): staged
  development of a typed planner spec and restricted SDK builder; this page
  does not describe released behavior.
- [Examples](../../examples/README.md): runnable scripts mapped to the docs page
  they demonstrate.

## Documentation Principles

- Public SDK behavior described here is treated as user-facing contract.
- Examples should run from the repository root unless a page says otherwise.
- Feature pages should link back to the SDK map instead of duplicating long
  reference tables.
- When public behavior changes, update the relevant docs and examples in the
  same change.

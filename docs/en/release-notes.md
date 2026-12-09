# Release notes

## 0.11.8 — skill authoring and independent distillation

Install with `pip install --upgrade 'dagent-ai==0.11.8'`. Skill authoring and
automatic distillation remain disabled unless explicitly configured.

Adds opt-in skill directory saves, custom stores, search filters, binary office
assets, visual skill previews and option descriptions. A bundled creator skill
and distiller profile support knowledge, workflows and reusable templates.
Explicit/batch distillation and optional completion-triggered background tasks
share one executor, with separate IDs, conversations, usage, cancellation and
results. Hosts can delegate triggers to an external queue.

Fix pre-commit Markdown quota validation, preserve default ZIP package limits
and dot-prefixed discovery, and retain custom skill stores through derivation.
Source imports honor each run's frozen runtime directory. Distillation images
and externalized outputs survive draft cleanup in the Runner's runtime storage;
results include their resource location for host archival.

Upgrade impact: expanded skill.list/ui_select schemas invalidate affected pending
review checkpoints; finish them on the old SDK or restart them. Binary view
consumers should use content_kind. Other existing roots, text reads and default
authoring/distillation behavior are preserved. Background work is in-process;
short-lived scripts must await it. See [migration notes](migration.md#0118)
and the offline [template/save](../../examples/skill_templates_and_save.py) and
[background distillation](../../examples/skill_auto_distillation.py) examples.

Verification: the full Python suite with dev/MCP passed with 2,949 tests and
two opt-in live MiniMax tests skipped. All 147 focused skill, public SDK,
documentation, metadata and example checks passed. All 136 public 0.11.7 exports
remain available, with 19 additions; package and lockfile versions match.
Wheel/sdist builds, Twine metadata checks, bundled resources and both offline
examples from an isolated wheel installation passed. All 128 Web tests, the
production build, release-document links and `git diff --check` passed.
No live model inference was run.


## 0.11.7 — structured-output requests without capability gating

Install with `pip install --upgrade 'dagent-ai==0.11.7'`. Public signatures,
configuration shapes and persisted schemas are unchanged.

Send requested structured-output formats even when OpenAPI does not declare
them. `structured_output` remains in capability reports, but no longer blocks
generation or changes protocol selection. Other capability checks and existing
planner result validation remain in place.

Behavior change: `auto` no longer switches from Responses to Chat because a
structured-output declaration is missing. Set `protocol="chat_completions"` if
your endpoint requires Chat. Server errors are returned without cross-protocol
retries. See [migration notes](migration.md#0117) and the offline
[reasoning mapping example](../../examples/reasoning_mapping.py).

Verification: the full Python suite with dev/MCP passed with 2,896 tests and
two opt-in live MiniMax tests skipped. All 133 focused protocol, reasoning,
metadata, documentation and example checks passed. All 136 existing public
exports remain available; package and lockfile versions match. Wheel/sdist
builds, Twine metadata checks, the offline example from an isolated wheel
installation, release-document links and `git diff --check` passed. No live
model inference was run.

## 0.11.6 — runtime image preparation and estimated visual budgets

Add shared original admission/normalization and cached model-specific image
variants across uploads, Python/MCP tools, read_image, sandbox and DAG roles.
Workspace originals and old immutable history stay unchanged. Persist manifests
of actual request images, dimensions, lengths and digests, with frozen request
fingerprints and ACK-gated model-call observations.

Runtime fixes: legacy visual requests rejected by rendering still compact history
when the local estimate exceeds the input budget. Persistence ACK waits are
excluded from compaction deadlines, including model-call observations. Cancelling
while acknowledging a prepared call now records its cancelled terminal state.

`cache_aware`, `chunked` and `legacy` now prefer a trusted complete image count,
then model rules, then a versioned open-model envelope. Missing precision alone
no longer aborts generation or summaries. Estimates exclude Base64, preserve
safety margin/output reservation and never claim exact coverage.

Image contracts change: remove the fixed per-image estimate setting, enable
bounded runtime transformations, and version visual records to Conversation V6,
RunState V7, Plan/Checkpoint V10, batch V3 and archive V2. Ordinary V5 conversations
continue under the same ID after import; old visual review checkpoints must be
completed on 0.11.5 first. Text-only contracts and formats are unchanged.
See [migration](migration.md#0116) and [configuration](image-processing-and-budgets.md).
Consume the new immutable package as `dagent-ai==0.11.6` after publication and
redeploy the Runtime; this source change does not publish a package.

Verification and limits: offline native HTTP tests cover both protocols,
streaming modes, all context strategies, actual-byte evidence, counters, cache,
review and corruption. Full Python suite with dev/MCP: 2,867 passed, 2 live
MiniMax tests skipped. All seven image examples passed from an isolated wheel
installation; wheel/sdist builds and `git diff --check` passed. No live model
inference or universal token upper-bound guarantee is provided.


## 0.11.5 — default image reading

Install with `pip install --upgrade 'dagent-ai==0.11.5'`. This release includes
breaking changes to default tools and image-tool registration; follow the
[0.11.5 migration steps](migration.md#0115) when upgrading from 0.11.4.

Register `tool.read_image` with the default built-in tools for local and sandbox
execution. Agents using the default capability scope can read workspace images
without registration; explicit capability lists retain control over visibility.

Breaking changes: the default model tool list now includes image reading, and
`Runner.add_image_tools()` is removed without a compatibility alias or
deprecation period. Delete calls to that method. Use an explicit capability list
omitting `"tool.read_image"` when image reading should remain unavailable.
Existing checkpoints retain their saved scopes and fingerprints. See the
[migration notes](migration.md#0115) and updated
[workspace image example](../../examples/image_reading.py).

Image reading still requires a vision-capable model and endpoint. Uploads remain
metadata-only unless explicitly selected for visual input; image limits, file
boundaries and review rules continue to apply.

Verification: the full Python suite (dev and MCP) passed with 2,802 tests and
two skips. All 140 image, capability, SDK, documentation and metadata checks,
all 128 frontend tests and the frontend build passed. Version and lockfile
consistency, all 130 existing package-root exports, wheel/sdist builds and
Twine metadata checks passed. All six image examples passed with an isolated
wheel installation, including real MCP stdio image delivery and 20 image-history
turns. Release documentation links and `git diff --check` passed. The two
opt-in live MiniMax tests were skipped; no live vision-model inference was run.

## 0.11.4 — opt-in image inputs

Install with `pip install --upgrade 'dagent-ai==0.11.4'`. Existing 0.11.3
applications can [upgrade directly](migration.md#0114). There are no breaking
changes; image delivery requires explicit opt-in. Hosts enabling visual
persistence must preserve v5 conversation records and their snapshot resources.

Add per-upload visual selection, explicitly registered `tool.read_image`, typed
Python image results and per-server opt-in MCP image delivery. Support Chat
Completions, Responses, streaming, image snapshots, visual compaction and run
continuation. Add `ImageInputPolicy` and Pillow as a base dependency. Existing
uploads remain metadata-only by default; text records and default requests remain
compatible. Visual records use conversation v5 and require hosts to preserve
snapshot resources. No automatic resizing or API/WebUI integration; strict budgets
require counters explicitly covering images.

Fix dynamic DAG image results bypassing validation by promoting validator
conversations to v5. Reject reference fallback for unsummarized visual sources
and retain the original items on failure. Store archived image paths in a JSONL
index with a bounded model-visible notice, including for restored visual summaries.

Preserve discovered server windows when image token coverage is unknown. Include
visual tokens in legacy retention and summary budgets, batch visual summary
sources, and compact eligible history before enforcing aggregate image limits.
Use available exact image counters even when a conservative estimate exceeds
the window. Summarized images remain references rather than being reattached
to subsequent requests; ordinary request prefixes remain stable.

Verification: the full Python suite with dev and MCP extras passed with 2,796
tests and two opt-in live MiniMax tests skipped. Coverage includes real Docker
image transport, visual budget regressions and image request prefixes in both
protocols. All 220 focused image, SDK, architecture, documentation and metadata
checks passed; all 126 public 0.11.3 exports remain available. The 128 frontend
tests, frontend build, version/lockfile consistency, wheel/sdist builds and Twine
metadata checks passed. An isolated wheel install passed all six image examples,
including real MCP stdio image delivery and 20-turn image history. Documentation
links and `git diff --check` passed. Live vision-model inference was not exercised.
See [Image Inputs](images.md).

## 0.11.3 — opt-in parallel tools

Install with `pip install --upgrade 'dagent-ai==0.11.3'`. Existing 0.11.2
applications can [upgrade directly](migration.md#0113). There are no breaking
changes; existing applications retain sequential execution without configuration
changes.

Add `max_tool_concurrency=1` to ToolAgent and AutoAgent, explicit `parallel_safe`
tool declarations, and MCP server `_meta["dagent/parallelSafe"]` with optional
connection `max_concurrency=1`. Safe calls can overlap; exclusive tools remain
barriers. Completion events follow completion order, while conversation results
retain model order. Review, ACK gates, cancellation and old checkpoint fingerprints
remain supported. See [Parallel Tools](parallel-tools.md) and the offline example.

Resolve buffered steering after the final parallel call completes, including
explicit discard at the model step limit. Deliver threaded tool progress callbacks
on the execution event loop so ordinary and persistent streams remain responsive,
including with asyncio debug enabled; cancelled calls still drop late callbacks.

Verification: the full Python suite with dev and MCP extras passed with 2,678
tests and 3 skips (two opt-in live MiniMax tests and a Docker test requiring a
running daemon). All 225 focused parallel-tool, MCP, steering, stream-delivery,
persistence and user-interaction checks passed, including the real MCP stdio
rendezvous test. Release verification also passed 176 SDK, parallel-tool, MCP,
architecture, documentation and metadata checks; version/lockfile consistency;
all 126 public 0.11.2 exports; wheel/sdist builds; and Twine metadata checks.
An isolated wheel install passed the offline example and threaded progress
callback checks with the bundled profile. Documentation links and
`git diff --check` also passed.

Parallel execution requires independent tools with explicit safety declarations.
Custom interactive tools remain exclusive; Python threads and remote side effects
cannot be forcibly rolled back. See [Parallel Tools](parallel-tools.md) for limits.

## 0.11.2 — clearer user interaction tools

Install with `pip install --upgrade 'dagent-ai==0.11.2'`. Existing 0.11.1
applications can [upgrade directly](migration.md#0112).

- Describe the parameters and return values of all four `ui_tools()` bindings
  for models, including the IDs and labels in select options.
- Clarify that `tool.ui_editor` opens an interactive editor with the full initial
  content and returns the user's submission. See [User Interactions](user-interactions.md).

Release verification included 2,605 passing Python tests with the dev and MCP
extras and 128 passing frontend tests. The frontend build, wheel and sdist
metadata checks, and offline interaction example using the built wheel also passed.
Two live MiniMax tests and one Docker integration test were skipped.

## 0.11.1 — opt-in user interactions

Install with `pip install --upgrade 'dagent-ai==0.11.1'`. This release adds
explicitly enabled user interactions without breaking changes. Existing 0.11.0
applications need no migration; see the [0.11.1 migration notes](migration.md#0111)
to enable the new feature.

- Add per-execution `UserInteractionOptions`, public host response/abort methods,
  four registerable `tool.ui_*` tools, and `ToolContext.ui` for async Python tools.
- Continue the original local root ToolLoop invocation after a typed response;
  distinguish abandonment, False, and empty text. Reject steering while waiting.
- Isolate waits across runs and clean them on stop, close, failure, and deadlines.
  Timeouts and host unavailability fail the run instead of becoming tool results.
- Preserve result storage, overflow references and persistence ACK gates. Existing
  defaults, records and toolsets are unchanged; applications that do not enable
  interactions need no migration.
- Preserve existing `run`/`resume` overrides in ordinary streams and keep independent
  inner-run interaction failures from terminating the calling run.
- Initial support is local root ToolLoop only. DAGs, delegated agents and sandbox
  interaction are excluded; receivers and waits do not survive restart.
- Add an offline host example and regression coverage for values, identity,
  cancellation, review resume, steering, long results and persistence ordering.
  See [User Interactions](user-interactions.md).

Release verification: the full Python suite (dev and MCP) passed with 2,604 tests
and 3 skips. The offline user interaction, persistence and retention examples,
all 128 frontend tests, the frontend build, wheel/sdist builds, Twine metadata,
version consistency, lockfile and diff checks passed. The built wheel passed an
isolated import and interaction smoke check with its bundled profile; all 107
public 0.11.0 exports remain available. Two opt-in live MiniMax tests and one
Docker test without a running daemon were skipped; live provider and Docker
acceptance require their respective environments.

## 0.11.0 — ToolLoop persistent stream V2

Install with `pip install --upgrade 'dagent-ai==0.11.0'`. This release includes
breaking changes to persistence callbacks, default workspaces and file storage;
follow the [0.11.0 migration steps](migration.md#0110) before upgrading hosts
that depend on them. ConversationState V4, RunState V6 and RunCheckpoint V9
records remain readable.

- Add opt-in `StreamPersistenceOptions` to `stream`/`resume_stream`, one mixed
  event stream, explicit ACK/rejection and an unbounded ordered event queue.
- Extend existing `ConversationChangeBatch` with terminal fields and the existing
  review checkpoint. No `RunSummary` or second checkpoint model is introduced.
- Execute ToolLoop and delegated tool agents without constructing diagnostic trace.
  Persist response/tool errors, usage, uncertain execution and resource references.
- Add public checkpoint review, detached pending-tool invocation and read-only
  validation APIs, plus public upload helpers in `dagent.artifacts`.
- Allow host-rebuilt context continuation and opt-in `input=None` retry; deactivate
  unfinished tail tool groups without fabricating results or replaying effects.
- Release acknowledged review state; ordinary state retention remains explicit.
- Keep confirmed conversation revisions consistent when cancellation races ACK.
  Cancel returns `False` once terminal delivery starts; review state is also
  released if that delivery is closed or rejected.
- Runner calls made by a tool inside a persistent Run without `persistence` run as
  independent ordinary runs instead of joining or breaking that Run's delivery.
- Unlimited retention no longer records used run ids, so a run that ended before
  saving state can again be retried with the same `run_id`.
- Persistent events enqueue without waiting for the reader or merging deltas;
  only durable batches wait for host ACK. Remove the draft `max_buffer_events`,
  `max_buffer_bytes` and `stall_timeout_seconds` options, overflow handling and
  queue-drain waits. `ack_timeout_seconds` remains supported.
- A review can be resumed as soon as its terminal batch is acknowledged, without
  waiting for the previous stream to end.
- A response retry right after a user message resends the same request instead of
  adding a second consecutive user turn.
- Tie delivery ownership to its producer so an old stream cannot block cancellation
  of an ordinary resume. Expired ACKs return `False` and never confirm a terminal.
- Retain final failed text-only responses in persistent context and child-agent
  failure excerpts; discarded attempts and failed calls remain audit-only.
- Let steer replace a trailing internal retry hint. Isolate nested `design_dag`
  calls, and end persistent readers cleanly on Runner close while preserving
  explicit reader-task cancellation.
- Deduplicate acknowledged, digested resource references with a bounded per-delivery
  cache; unversioned/mutable resources and new deliveries still notify the host.
- Pass execution mode explicitly through ToolLoop internals and centralize stream
  registration cleanup, preserving public interfaces and serialized records.
- Add opt-in `ToolAgent.response_retries` / `AutoAgent.response_retries`, disabled
  by default, with provisional stream output and `response.discarded` events.
- Add optional `Runner(max_retained_runs=...)` to release ended root-run state
  and owned DAG child sessions; unlimited retention remains the default.
- Keep separate tool trace nodes when call ids repeat across model rounds, and
  reject duplicate ids within one reply with `invalid_tool_call` before execution,
  including replies from custom providers.
- Reduce repeated context preparation, definition copying and archive writes;
  send incremental tool-loop messages and preserve published message ownership.
- **Breaking: workspaces and files.** Conversation runs now share a workspace
  chosen by `ConversationState.id`; static DAGs keep per-run workspaces. The SDK
  no longer carries, restores or verifies files between workspaces, and removes
  `ConversationResourceError`. Hosts moving a conversation must copy its files.
- Tool-output files are best-effort and require a model that can read them.
  `ContentReference.sha256`, `Attachment.sha256` and frozen-display recovery are
  optional; new tool-output/artifact/upload references carry no digest. Missing
  compaction archives degrade context, and display-write failures report storage
  warnings. Hosts own file integrity checks and must accept the optional fields.
- Tools in ToolAgent and dynamic DAG runs receive copies of ordinary container
  arguments; return values rather than mutating arguments to pass data back.
- **Breaking, explicitly authorized:** remove `on_conversation_change` from all
  four execution APIs, its Handler/Failure/Error contracts and the failure-event
  callback field. Remove DAG callback-only hooks. Other default execution,
  result, provider and persisted V4/V6/V9 contracts are preserved; V1 batch reads
  remain supported. See [migration](migration.md#0110).

Verification covers actual Chat Completions/Responses request equivalence,
public result and continuation contracts, review
recovery, retry/compaction, failure boundaries, slow consumers and memory release.
Release verification: the full Python suite (dev and MCP) passed with 2,535
tests and 3 skips; both offline persistence and retention examples passed.
All 128 frontend tests, the frontend build, wheel/sdist builds, Twine metadata,
version consistency, lockfile and diff checks passed. Two opt-in live MiniMax
tests and one Docker test without a running daemon were skipped; live provider
and Docker acceptance require their respective environments.

Limits: authoritative final messages still accompany display deltas; review V9
checkpoints retain full state and duplicated fields; there is no chunking or hard
frame bound. Unlimited ordinary retention and replay-ID growth remain explicit.
See [the persistence guide](conversation-changes.md) for host integration details.

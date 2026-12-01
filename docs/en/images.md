# Give models images

**Available since 0.11.4.** Install normally; Pillow is a
base dependency. Choose a model and endpoint that accept visual inputs.
Starting with 0.11.5, `tool.read_image` is registered by default; see the
[migration notes](migration.md#0115).

## Upload images explicitly

Use the existing upload API and mark each image the model should see:

```python
from pathlib import Path
import dagent

runner = dagent.Runner(provider=provider, workspace="agent-workspace")
agent = dagent.ToolAgent(profile="conversation", capabilities=[])
result = await runner.run(
    agent,
    input="Compare these screenshots.",
    input_uploads=[
        dagent.ArtifactUpload("before.png", Path("before.png").read_bytes(), model_input="image"),
        dagent.ArtifactUpload("after.png", Path("after.png").read_bytes(), model_input="image"),
    ],
)
```

`model_input` is keyword-only and defaults to `None`. Unmarked files retain the
released upload behavior: the model receives file metadata, including for image
files. Marked images follow the request text, in upload order. Mixed image/file
uploads and multiple images are supported. `Runner.stream` accepts the same
uploads. Pass `input=""` for an image-only turn; `input=None` keeps its existing
persistent-continuation meaning and cannot carry new uploads.

PNG, JPEG, WebP and non-animated GIF are supported. SDK validation uses actual
file contents; an explicitly supplied `media_type` must match. Corrupt files,
animations and unsupported formats fail explicitly. Since 0.11.6, images share runtime normalization and deterministic model-request
derivation; see [processing and budgets](image-processing-and-budgets.md).

For an explicit visual request, overrides of `messages` or `input` must retain
the selected images in order; conflicting overrides fail before generation.
Other override precedence remains unchanged.

## Let an agent read a workspace image

Every Runner registers `tool.read_image` by default:

```python
agent = dagent.ToolAgent(profile="conversation")
result = await runner.run(agent, input="Read uploads/screenshot.png and describe it.")
```

`tool.read_image(path)` uses existing file boundaries and review rules. It is a
parallel-safe read and supports the built-in sandbox transport. Fresh Runners
also register it when resuming checkpoints. If you set an agent's `capabilities`
explicitly, include `"tool.read_image"` to allow image reading; an explicit scope
that omits it keeps the tool unavailable. Reading an image sends its validated
snapshot to the model; ordinary uploads still require `model_input="image"`
to be submitted as visual inputs automatically.

A Python function can return a typed image directly:

```python
@dagent.tool
def screenshot() -> dagent.ImageData:
    return dagent.ImageData.from_bytes(capture_png(), media_type="image/png")
```

Custom capability handlers can return `CapabilityResult.completed(...,
images=[ImageData.from_bytes(...)])`. A validated existing snapshot can be
returned as an `ImageReference` instead. Ordinary bytes and Pydantic tool
results retain their existing meanings.

## Receive images from MCP

Enable visual tool results per MCP server:

```python
runner.add_mcp_server("browser", {
    "command": "your-browser-mcp",
    "args": [],
    "image_results_as_input": True,
})
```

The option defaults to `False`. Existing image artifacts continue to be saved
without being submitted as visual inputs. When enabled, image blocks are
validated and their snapshots are shared with artifact references. Audio and
other artifact behavior is unchanged. Image results remain associated with the
originating tool call. Responses uses native image tool outputs; Chat
Completions places associated image data after all replies in the tool group.

## Use images in a static DAG

`artifact_uploads` retains its file semantics. Declare the artifact as an input
of the Agent node and give that agent `tool.read_image`. The node can then read
its permitted file paths. `model_input="image"` is only valid in `input_uploads`;
using it in `artifact_uploads` raises an error. Dependencies and edges remain
explicit. See the [static DAG example](../../examples/static_dag_images.py).

## Configure limits and context budgets

```python
runner = dagent.Runner(
    provider=provider,
    image_input_policy=dagent.ImageInputPolicy(
        max_image_bytes=20 * 1024 * 1024,
        max_image_pixels=40_000_000,
        max_images_per_request=16,
        max_total_image_bytes=100 * 1024 * 1024,
    ),
)
```

These admission and aggregate limits are defaults. Normalization and model request
constraints are configured separately with `ImageNormalizationPolicy`,
`ImageRequestPolicy` and `dagent.providers.ImageModelPolicy`.
[Processing and budgets](image-processing-and-budgets.md) lists their defaults,
encoding rules and model token configuration.

All strategies, including `cache_aware`, prefer a trusted complete image-aware
exact count and otherwise use model rules or a dimension-dependent SDK estimate.
They reserve output and safety margin, preserve stable-prefix rules, and exclude
Base64 from text counts. `ContextUsage.image_count` and `estimated_image_tokens`
expose the visual estimate; the request's `ModelCallMetadata.image_budget`
records the precision used. A missing precise counter alone does not stop a run.
An estimate is not actual usage or a universal upper bound.

Image count and total-byte limits apply to the actual derived model input.
Preparation summarizes eligible older history before rejecting aggregate limits.
The initiating input and latest atomic tool exchange remain protected; inputs
that cannot fit still fail explicitly. Source validation runs at admission.

All three compaction strategies send selected image content to the summarizer.
A successful visual summary preserves snapshot references. Failed visual summaries
never replace selected images with a metadata-only fallback, including when
reference fallback is enabled for `chunked` or `cache_aware`. If continuation needs
that fallback, preparation fails explicitly and retains the original items.
Already summarized images remain recoverable when later text-only history uses fallback.
The summary contributes text and an image-index notice to later requests;
archived images are not automatically resubmitted as visual inputs. See the
[image history example](../../examples/image_history.py) for a twenty-turn run.

`ContextSummary.image_manifest` points to a JSONL index of archived `ImageReference`
records. Requests contain one bounded index notice instead of every snapshot path,
so recovery metadata does not grow with the image history. An agent needs
`read_file` to read the index and `read_image` to inspect a selected snapshot;
both tools must be allowed by its file boundaries. Preserve the index resource
alongside the image snapshots when restoring a conversation. Earlier visual
summaries without an index acquire one during context preparation.

Configured result validation also receives the images returned by dynamic DAG
nodes in a v6 validator conversation. Missing or corrupt evidence raises
`ImageInputError` instead of skipping validation. See the offline
[visual validation example](../../examples/image_validation.py).

## Persist and restore what the model saw

Uploaded workspace files remain mutable. Each explicitly selected visual input
has a separate content-addressed snapshot containing its original bytes.
Editing or deleting the workspace file does not change earlier visual inputs;
call `read_image` again to inspect a new version.

`ImageReference` identifies normalized bytes and keeps immutable original bytes
in `source`. Messages, normalized tool results and checkpoints carry references,
not Base64. `ModelCallMetadata.request_images` points to the immutable manifest
of actual derivatives sent in that call, including size, length, SHA-256 and
frozen request fingerprint. History previews for a call must use this manifest.
Persist originals, normalized objects, derivatives, manifests and summary
archives, and restore them within the new workspace boundary. Missing or
modified evidence fails explicitly. Image failures derive from
`ImageInputError`; failures after execution starts retain the failed-run audit.

Visual conversations use schema V6, RunState V7, Plan/Checkpoint V10 and
conversation-change batch V3. Text-only formats stay unchanged. Hosts must use
`batch.conversation_schema_version` when reconstructing state and acknowledge
resources plus prepared model-call observations before dispatch. Ordinary V5
conversations import under the same ID; old visual review checkpoints are
rejected. See [0.11.6 migration](migration.md#0116) and
[request evidence](image-processing-and-budgets.md#persist-actual-model-evidence).

Offline wiring examples: [upload](../../examples/image_uploads.py),
[read a file](../../examples/image_reading.py), [MCP](../../examples/image_mcp.py)
and [static DAG](../../examples/static_dag_images.py). Their MockProvider replies
are deterministic; replace the provider with a visual model for image analysis.

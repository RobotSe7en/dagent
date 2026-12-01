# Process and budget images at runtime

Available in **0.11.6**. See [image inputs](images.md) for uploads, Python tools,
MCP and workspace reads. Every selected visual input uses the same runtime
pipeline. The SDK needs no Enterprise service, database or control-plane image
processing. Ordinary file uploads and MCP's default artifact-only behavior stay
unchanged.

## Configure admission and the model

```python
import dagent
from dagent.providers import ImageModelPolicy, ImageTokenRule, Provider

provider = Provider(
    model="your-deployed-vision-model", base_url="http://localhost:8000/v1",
    api_key="your-key", context_window_tokens=32768, max_output_tokens=2048,
    image_policy=ImageModelPolicy(
        request=dagent.ImageRequestPolicy(max_pixels=1_048_576, max_dimension=2048),
        # Only configure a rule matching the deployed model's image processor.
        token_rule=ImageTokenRule(kind="grid", id="deployment-grid", version="1",
                                  patch_width=32, patch_height=32, base_tokens=2),
    ),
)
runner = dagent.Runner(provider=provider, workspace="workspace",
    image_input_policy=dagent.ImageInputPolicy())
agent = dagent.ToolAgent(profile="conversation", capabilities=[],
    context=dagent.ContextPolicy(compaction_strategy="cache_aware"))
```

`ProviderConfig.image_policy` accepts the same typed value through the existing
configuration path. Omit `token_rule` for the SDK envelope estimate. Omit
`image_policy` to use `ImageInputPolicy.request_defaults`. An OpenAI-compatible
URL, a model alias and vLLM alone do not identify the image processor; the SDK
never infers a precise rule from those strings. Public API services can use the
same configuration.

| Stage | Default limit / behavior |
| --- | --- |
| Original admission | 20 MiB, 40,000,000 decoded pixels, longest side 65,535 |
| Generic normalization | 16,777,216 pixels, longest side 16,384, 64 MiB |
| Request derivative | 4,194,304 pixels, longest side 8,192, 8 MiB |
| Complete model request | 16 images and 100 MiB of actual encoded image bytes |
| Conversion concurrency | 2 per Runner; configurable from 1 through 8 |

These are SDK resource defaults, not any model's advertised limits. Set stricter
model constraints in `ImageModelPolicy.request`; optional `max_width` and
`max_height` bound individual axes. Dimensions preserve aspect ratio where integer
sizes allow, round down to positive integers and never enlarge small inputs.
Both normalization and request derivatives enforce `max_pixels` after clamping
either dimension to one pixel. Encoded-byte limits can
cause additional shrinking. Count/aggregate limits are enforced after eligible
history compaction; irreducible input still fails.

## Preserve originals, normalize once, derive once per policy

Admission validates actual PNG, JPEG, WebP or non-animated GIF bytes, declared
media type, decode limits and complete decode. It snapshots original bytes,
applies EXIF orientation, converts to 8-bit sRGB, removes metadata and preserves
transparency. Generic normalization uses PNG when conversion is needed; an
already suitable RGB/RGBA source can be reused byte-for-byte. The workspace
original is never rewritten. A malformed ICC profile fails explicitly.

Request preparation uses model constraints on the normalized image. It tries
PNG, then JPEG qualities 90, 85 and 75 for opaque images, then lossless WebP if
explicitly allowed. JPEG uses 4:4:4 subsampling. Existing suitable encoded bytes
can be reused. Alpha requires PNG/WebP or an explicit RGB `alpha_background`
before JPEG. The SDK does not silently flatten transparent images. When no
encoding fits, dimensions shrink by
`min(0.85, sqrt(0.95 * byte_limit / smallest_encoded_length))`; encoding repeats
until a representation fits or even 1×1 fails.

Objects live under the existing workspace/Runtime boundary in
`images/objects`, transform mappings in `images/transforms`, and request manifests
in `images/requests`. Cache identity covers original and normalized content,
normalization identity, all request parameters (including `detail`), algorithm
version and Pillow/codec versions. Equal inputs and policy reuse immutable
objects across calls, retries and restarts. A corrupted mapping or object raises
an error; it is not silently replaced. Encoder upgrades can produce a new
transformation identity. Old objects and manifests remain immutable.

## Count the actual derivative

During `Runner.stream()` with `context_observability=True`, legacy visual summaries
are prepared and dispatched in streaming mode.

Generation and summary calls use this order, in all three compaction strategies
and both streaming modes:

1. Use a trusted count of the frozen request declaring **both** `exact=True` and
   `includes_image_tokens=True`.
2. Otherwise use the configured model image rule or the provider's synchronous
   `estimate_image_tokens(width, height, policy)` extension returning
   `dagent.providers.ImageTokenEstimate` (or `None` for the SDK rule).
3. Otherwise use `open_vision_envelope:1`, evaluated on 2026-11-30.

Unknown image coverage can still supply a discovered context window. It cannot
supply an exact visual count. Base64 is removed from text-token estimates;
image estimates use actual derivative dimensions. Estimates receive the existing
`ContextPolicy.token_safety_margin`, and output tokens remain reserved. Estimates
never acquire exact/image-coverage evidence. Provider usage remains actual
reported usage and does not train an automatic estimator. Missing precision
alone neither changes `cache_aware` nor triggers a retry.

The SDK envelope is a deliberately conservative approximation across reviewed
open-model processors, **not a universal upper bound**:

```text
gw = ceil(width / 28); gh = ceil(height / 28)
grid = gh * (gw + 1) + 2
tiles = 256 * (selected_blocks + (1 if selected_blocks > 1 else 0))
estimate = max(grid, tiles, 1120) + 64
```

Tiles use InternVL-style aspect selection over `(columns, rows)` with product at
most 12 and a 448-pixel reference tile. Candidates sort by block count, columns,
rows; closest aspect wins, with an equal-aspect larger candidate chosen when the
input area exceeds half that candidate's tile area. Consequently tiny square
images retain a conservative floor, and estimates are not a pure pixel ratio.

| Actual request size | Estimated image tokens |
| --- | ---: |
| 512 × 512 | 1,184 |
| 768 × 768 | 1,344 |
| 1,024 × 1,024 | 2,624 |
| 2,048 × 2,048 | 5,616 |
| 8,192 × 512 | 5,652 |

There is no fixed 8,192-token image fallback. For a known model, configure its
actual rule/constraints instead of relying on this envelope. The rule interface
supports fixed budgets and patch grids; model-specific tile processors can use
the provider extension. A smaller request image can reduce the estimate, while
a trusted full count always takes precedence even if the estimate exceeds the
window. Actual server tokenization may differ; an explicit server over-limit
error remains an error.

The profile draws on [Qwen3.8's vision configuration](https://huggingface.co/Qwen/Qwen3.8-Flash-Next-FP8/blob/e48fb5edcf546f63c0d3e55e935d947b67019fad/config.json)
(16-pixel patches merged 2×2), the [InternVL preprocessing implementation](https://huggingface.co/OpenGVLab/InternVL3_5-8B/blob/main/README.md),
and [Gemma 4's supported image budgets](https://gemma.ai/get-started/capabilities/vision/).
The 28-pixel grid and 64-token overhead are SDK envelope choices, not claims of
exact counting for these models. The two-stage lifecycle follows the ownership
separation described by [DeepSeek Harness attachments](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/attachment.md)
and [request image preparation](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/llm/llm-deepseek/src/images.ts).

## Persist actual model evidence

`ImageReference.reference`, `width` and `height` describe the normalized image;
`source` describes original immutable bytes. They do not claim which derivative
a particular model received. For that evidence, read
`ModelCallMetadata.request_images`: a version-1 `ModelImageManifest` containing
source message/tool association, the actual derivative's path, dimensions,
encoded length, SHA-256, transform identity and estimate, plus the frozen request
fingerprint. Its `image_budget` records estimated/exact precision, input/output
reservation and window. A preview of a particular call should use the manifest's
`images[].variant.image`, rather than assume the normalized reference was sent.

Persistent ToolLoop streams emit V3 batches for visual conversations, including
`observations[].type="model_call"` changes for prepared/started/terminal calls. Resources
and the prepared observation must be acknowledged before dispatch. This covers
failed/cancelled calls and summaries that produce no assistant message. Preserve
all resources, including originals, normalized objects, derivatives, transform
cache mappings, manifests and summary archives. Transform mappings are also
delivered through the resource/ACK protocol so restoring into another Runtime
can reuse the cached encoding. Revalidate evidence and the budget against the frozen
payload before provider dispatch. No sending path may substitute a new image.

Visual formats are Conversation V6, RunState V7, Plan/Checkpoint V10, batch V3
and visual compaction archive V2. Text-only formats remain unchanged. Ordinary
V5 conversations import on the next run under the same conversation ID, without
modifying old records or fabricating historical request evidence; the one-time prefix break is reported as
`image_pipeline_upgrade`. New visual review checkpoints freeze image policies.
Old V5 visual review checkpoints require completing the pending review with the
old SDK first; they are rejected by `ImageCheckpointUpgradeRequired`.

Catch `ImageDecodeError`, `ImageSnapshotError` or `ImageRequestLimitExceeded`
(subclasses of `ImageInputError`) for image failures; context overflow remains
`ContextWindowExceeded`. These errors do not introduce recovery or retry flows.
Custom providers must implement prepared-call dispatch for visual requests,
preserve selected image associations and the frozen payload, and retain the
shared evidence/budget assessment. Raw low-level image calls without runtime
preparation are not supported. See the runnable
[processing example](../../examples/image_processing.py) and
[0.11.6 migration notes](migration.md#0116).

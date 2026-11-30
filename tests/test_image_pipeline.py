"""The image actually sent is the image persisted, budgeted, and reused."""

import asyncio
import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

import dagent
from dagent.capabilities.image_store import ImageStore, image_store_context
from dagent.capabilities.image_tokens import estimate_image_tokens
from dagent.capabilities.images import image_policy_context, image_model_policy_context
from dagent.capabilities.workspace import workspace_context
from dagent.harness_runtime.images import save_image, project_images
from dagent.harness_runtime.context import ContextAssembler
from dagent.harness_runtime.compaction import HistoryCompactor
from dagent.harness_runtime.result_storage import ResultStore
from dagent.providers import ImageModelPolicy, ImageTokenRule, ChatResponse, MockProvider
from dagent.providers.model_io import ModelTokenCount, text_only_request
from tests.test_image_inputs import picture
from tests.test_reasoning_mapping import _endpoint
from tests.test_cache_usage import _completion, _usage
from tests.test_compaction_strategy import summary_response


def png(size=(100, 200), mode="RGB", color="red"):
    output = BytesIO()
    Image.new(mode, size, color).save(output, "PNG")
    return output.getvalue()


def wire_images(body):
    images = []
    def visit(value):
        if isinstance(value, dict):
            if value.get("type") in ("image_url", "input_image"):
                part = value["image_url"]
                images.append(part["url"] if isinstance(part, dict) else part)
            else:
                for child in value.values():
                    visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(body)
    return images


@pytest.mark.parametrize("size,tokens", [((512, 512), 1184), ((768, 768), 1344),
    ((1024, 1024), 2624), ((2048, 2048), 5616), ((8192, 512), 5652)])
def test_versioned_open_model_envelope(size, tokens):
    estimate = estimate_image_tokens(*size)
    assert estimate.tokens == tokens
    assert estimate.precision == "estimated" and estimate.rule_version == "1"


def test_normalization_keeps_original_and_applies_exif(tmp_path):
    output = BytesIO()
    original = Image.new("RGB", (120, 80), "red")
    exif = Image.Exif()
    exif[274] = 6
    original.save(output, "JPEG", exif=exif)
    data = output.getvalue()
    source = tmp_path / "original.jpg"
    source.write_bytes(data)
    image = save_image(dagent.ImageData.from_bytes(data), tmp_path)
    assert (image.width, image.height) == (80, 120)
    assert (image.source.width, image.source.height) == (120, 80)
    assert (tmp_path / image.source.reference.path).read_bytes() == source.read_bytes() == data
    assert image.source.reference.sha256 == hashlib.sha256(data).hexdigest()
    assert image.normalization_fingerprint is not None


def test_16_bit_values_are_scaled_instead_of_clipped(tmp_path):
    raster = Image.new("I", (2, 1))
    raster.putdata([0, 65535])
    output = BytesIO()
    raster.convert("I;16").save(output, "PNG")
    image = save_image(dagent.ImageData.from_bytes(output.getvalue()), tmp_path)
    with Image.open(tmp_path / image.reference.path) as result:
        assert list(result.get_flattened_data()) == [(0, 0, 0), (255, 255, 255)]


def test_bounded_normalization_and_request_are_separate(tmp_path):
    policy = dagent.ImageInputPolicy(normalization=dagent.ImageNormalizationPolicy(max_pixels=5000, max_dimension=100),
        request_defaults=dagent.ImageRequestPolicy(max_pixels=1000, max_dimension=50))
    with image_policy_context(policy), image_store_context(ImageStore(policy)):
        image = save_image(dagent.ImageData.from_bytes(png()), tmp_path)
        assert (image.width, image.height) == (50, 100)
        projected = project_images((image,), tmp_path)[0]
        assert (projected.width, projected.height) == (22, 44)
        assert projected.variant.source == image
        small = project_images((save_image(dagent.ImageData.from_bytes(picture()), tmp_path),), tmp_path)[0]
        assert (small.width, small.height) == (12, 8)


@pytest.mark.parametrize("stage", ["normalization", "request"])
@pytest.mark.parametrize("size", [(10000, 1), (1, 10000)])
@pytest.mark.parametrize("max_pixels", [1, 100])
def test_extreme_aspect_ratio_respects_pixel_cap(tmp_path, stage, size, max_pixels):
    policy = dagent.ImageInputPolicy(
        normalization=dagent.ImageNormalizationPolicy(max_pixels=max_pixels)
    ) if stage == "normalization" else dagent.ImageInputPolicy()
    store = ImageStore(policy)
    source = store.admit(dagent.ImageData.from_bytes(png(size)), tmp_path)
    image = source if stage == "normalization" else store.derive(
        source, tmp_path, dagent.ImageRequestPolicy(max_pixels=max_pixels)
    ).image
    expected = (max_pixels, 1) if size[0] > size[1] else (1, max_pixels)
    assert (image.width, image.height) == expected
    assert image.width * image.height <= max_pixels
    with Image.open(tmp_path / image.reference.path) as raster:
        assert raster.size == expected


def test_transform_cache_reuses_bytes_and_detects_corruption(tmp_path, monkeypatch):
    policy = dagent.ImageInputPolicy()
    store = ImageStore(policy)
    source = store.admit(dagent.ImageData.from_bytes(png()), tmp_path)
    calls = []
    original = store._encode
    def encode(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(store, "_encode", encode)
    target = dagent.ImageRequestPolicy(max_dimension=60)
    first = store.derive(source, tmp_path, target)
    encoded = len(calls)
    assert encoded
    second = store.derive(source, tmp_path, target)
    assert first == second and len(calls) == encoded
    assert store.derive(source, tmp_path, target.model_copy(update={"max_dimension": 40})).key != first.key
    (tmp_path / ".runtime/images/transforms" / (first.key + ".json")).write_text("invalid")
    with pytest.raises(dagent.ImageSnapshotError):
        store.derive(source, tmp_path, target)


def test_concurrent_equal_transforms_singleflight(tmp_path, monkeypatch):
    policy = dagent.ImageInputPolicy(max_transform_concurrency=1)
    store = ImageStore(policy)
    source = store.admit(dagent.ImageData.from_bytes(png()), tmp_path)
    calls = []
    original = store._derive
    def derive(*args):
        calls.append(1)
        return original(*args)
    monkeypatch.setattr(store, "_derive", derive)
    with ThreadPoolExecutor(max_workers=8) as pool:
        versions = list(pool.map(lambda _: store.derive(source, tmp_path,
            dagent.ImageRequestPolicy(max_dimension=32)), range(8)))
    assert len(calls) == 1 and all(version == versions[0] for version in versions)


def test_alpha_requires_preservation_or_explicit_background(tmp_path):
    store = ImageStore(dagent.ImageInputPolicy())
    source = store.admit(dagent.ImageData.from_bytes(png(mode="RGBA", color=(255, 0, 0, 32))), tmp_path)
    with pytest.raises(dagent.ImageRequestLimitExceeded, match="alpha_background"):
        store.derive(source, tmp_path, dagent.ImageRequestPolicy(media_types=("image/jpeg",)))
    variant = store.derive(source, tmp_path, dagent.ImageRequestPolicy(media_types=("image/jpeg",), alpha_background=(255,255,255)))
    assert variant.image.reference.media_type == "image/jpeg"
    with pytest.raises(dagent.ImageRequestLimitExceeded, match="1x1"):
        store.derive(source, tmp_path, dagent.ImageRequestPolicy(max_bytes=1))


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["chat_completions", "responses"])
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("strategy", ["legacy", "chunked", "cache_aware"])
@pytest.mark.parametrize("token_counting", ["heuristic", "auto", "vllm"])
async def test_missing_exact_count_uses_actual_request_image_and_evidence(tmp_path, protocol, stream, strategy, token_counting):
    async with _endpoint(protocol=protocol, token_counting=token_counting, context_window_tokens=8192,
        max_output_tokens=512, responder=lambda request: _completion(protocol, stream, usage=_usage(protocol), content="Seen")) as (provider, posts):
        provider.config.image_policy = ImageModelPolicy(request=dagent.ImageRequestPolicy(max_dimension=128))
        with closing(dagent.Runner(provider=provider, workspace=tmp_path)) as runner:
            args = dict(input="Look", input_uploads=[dagent.ArtifactUpload("a.png", png((512,512)), model_input="image")])
            target = dagent.ToolAgent(profile="conversation", capabilities=[], context=dagent.ContextPolicy(compaction_strategy=strategy))
            if stream:
                events = [event async for event in runner.stream(target, **args)]
                result = events[-1].data.result
            else:
                result = await runner.run(target, **args)
    assert result.status == "completed"
    assert result.plan.schema_version == 10 and result.state.schema_version == 7
    assert result.conversation.schema_version == 6
    metadata = result.conversation.items[-1].model_call
    assert metadata.image_budget.precision == "estimated"
    assert metadata.image_budget.input_tokens + metadata.image_budget.output_tokens <= metadata.image_budget.context_window_tokens
    manifest = json.loads((Path(result.workspace_path) / metadata.request_images.path).read_text())
    url = wire_images(json.loads(posts[-1].content))[0]
    data = base64.b64decode(url.split(",", 1)[1])
    image = manifest["images"][0]["variant"]["image"]
    assert (image["width"], image["height"]) == (128,128)
    assert image["reference"]["sha256"] == hashlib.sha256(data).hexdigest()
    assert image["reference"]["byte_length"] == len(data)
    assert (Path(result.workspace_path) / image["reference"]["path"]).read_bytes() == data
    assert manifest["request_fingerprint"] == metadata.image_budget.request_fingerprint


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["chat_completions", "responses"])
@pytest.mark.parametrize("strategy", ["chunked", "cache_aware"])
async def test_visual_summary_without_exact_counter_dispatches_budgeted_snapshot(tmp_path, protocol, strategy):
    compactor = None
    def respond(request):
        content = summary_response(text_only_request(compactor.prepared_call.request)).content
        return _completion(protocol, True, usage=_usage(protocol), content=content)
    async with _endpoint(protocol=protocol, token_counting="heuristic", context_window_tokens=8192,
                         max_output_tokens=512, responder=respond) as (provider, posts):
        assembler = ContextAssembler(context_window_tokens=8192, max_output_tokens=512,
            request_preparer=provider.prepare_call, prepared_token_counter=provider.count_prepared)
        async def chat(request):
            async for event in provider.stream_prepared(compactor.prepared_call):
                if event.response is not None:
                    return event.response
        compactor = HistoryCompactor(policy=dagent.ContextPolicy(compaction_strategy=strategy),
            assembler=assembler, result_store=ResultStore(tmp_path, ".runtime"),
            system_message={"content":"Help"}, chat=chat)
        image = save_image(dagent.ImageData.from_bytes(picture()), tmp_path)
        summary = await compactor.compact(None, (dagent.UserMessage(content="Describe", images=(image,)),), 256)
    assert summary.images == (image,)
    assert posts and wire_images(json.loads(posts[-1].content))
    assert compactor.prepared_call.image_budget.precision == "estimated"
    assert compactor.prepared_call.metadata.request_images is not None
    archive = json.loads((tmp_path / summary.compaction_record.path).read_text())
    assert archive["schema_version"] == 2
    sources = json.loads((tmp_path / archive["source"]["path"]).read_text())
    assert sources["schema_version"] == 2


@pytest.mark.asyncio
async def test_old_conversation_import_keeps_original_history_and_session(tmp_path):
    from dagent.schemas.images import ImageReference
    image = save_image(dagent.ImageData.from_bytes(picture()), tmp_path)
    old = ImageReference(reference=image.source.reference, width=image.source.width, height=image.source.height)
    conversation = dagent.ConversationState(schema_version=5, items=(dagent.UserMessage(content="Old image", images=(old,)),))
    original = conversation.model_dump_json()
    with closing(dagent.Runner(provider=MockProvider([ChatResponse(content="Continued")]), workspace=tmp_path)) as runner:
        result = await runner.run(dagent.ToolAgent(profile="conversation", capabilities=[],context=dagent.ContextPolicy(compaction_strategy="cache_aware")),
            input="Continue", conversation=conversation, workspace_path=tmp_path)
    assert result.conversation.id == conversation.id
    assert conversation.model_dump_json() == original
    assert result.conversation.items[0].images[0].source == image.source
    assert result.context_usage[-1].image_pipeline_upgraded
    assert result.context_usage[-1].prefix_break_reason == "image_pipeline_upgrade"


@pytest.mark.asyncio
async def test_stale_prepared_budget_and_deleted_evidence_never_send(tmp_path):
    async with _endpoint(protocol="chat_completions", token_counting="heuristic") as (provider, posts):
        assembler = ContextAssembler(request_preparer=provider.prepare_call,prepared_token_counter=provider.count_prepared)
        image = save_image(dagent.ImageData.from_bytes(picture()), tmp_path)
        prepared = await assembler.prepare(system_message={"content":"Help"},
            conversation=dagent.ConversationState(schema_version=6,items=(dagent.UserMessage(content="Look",images=(image,)),)),
            policy=dagent.ContextPolicy(), result_store=ResultStore(tmp_path,".runtime"))
        call = prepared.prepared_call
        with pytest.raises(dagent.ImageInputError, match="budget assessment"):
            await provider.complete_prepared(replace(call, payload_json=call.payload_json + " "))
        (tmp_path / call.metadata.request_images.path).unlink()
        with pytest.raises(dagent.ImageSnapshotError):
            await provider.complete_prepared(call)
    assert not posts


def test_model_rule_and_provider_estimator_use_actual_dimensions(tmp_path):
    from dagent.providers import ImageTokenEstimate
    source = save_image(dagent.ImageData.from_bytes(png((600, 300))), tmp_path)
    model = ImageModelPolicy(request=dagent.ImageRequestPolicy(max_dimension=128, detail="low"),
        token_rule=ImageTokenRule(kind="grid", id="model-grid", version="2",
            patch_width=32, patch_height=32, base_tokens=2))
    with image_model_policy_context(model):
        projected, = project_images((source,), tmp_path)
    assert (projected.width, projected.height) == (128, 64)
    assert projected.estimate.tokens == 10
    assert projected.estimate.precision == "estimated"
    assert projected.variant.detail == "low"
    seen = []
    def estimator(width, height, policy):
        seen.append((width, height, policy))
        return ImageTokenEstimate(tokens=37, rule_id="provider-rule", rule_version="3")
    with image_model_policy_context(model, estimator):
        custom, = project_images((source,), tmp_path)
    assert custom.estimated_tokens == 37
    assert seen == [(128, 64, model)]
    assert custom.variant == projected.variant  # Estimates do not change image bytes.
    with image_model_policy_context(model, lambda *args: None):
        assert project_images((source,), tmp_path)[0].estimate == projected.estimate
    high = model.model_copy(update={"request": model.request.model_copy(update={"detail": "high"})})
    with image_model_policy_context(high):
        assert project_images((source,), tmp_path)[0].variant.key != projected.variant.key


def test_old_visual_review_checkpoint_has_explicit_upgrade_error():
    with pytest.raises(dagent.ImageCheckpointUpgradeRequired):
        dagent.RunCheckpoint.model_validate({"schema_version": 9, "state": {
            "status": "awaiting_review", "conversation": {"schema_version": 5}}})


@pytest.mark.asyncio
@pytest.mark.parametrize("strategy", ["legacy", "chunked", "cache_aware"])
async def test_inexact_image_coverage_never_becomes_exact_evidence(tmp_path, strategy):
    provider = MockProvider([ChatResponse(content="Seen")])
    async def count(call):
        return ModelTokenCount(count=1, exact=False, includes_image_tokens=True, max_model_len=8192)
    provider.count_prepared = count
    with closing(dagent.Runner(provider=provider, workspace=tmp_path)) as runner:
        result = await runner.run(dagent.ToolAgent(profile="conversation", capabilities=[],
            context=dagent.ContextPolicy(compaction_strategy=strategy)), input="Look",
            input_uploads=[dagent.ArtifactUpload("a.png", png((512, 512)), model_input="image")])
    assessment = result.conversation.items[-1].model_call.image_budget
    assert assessment.precision == "estimated" and assessment.input_tokens > 1184
    assert assessment.safety_margin > 0
    assert result.context_usage[-1].count_precision == "estimated"


@pytest.mark.asyncio
async def test_provider_preparation_cannot_drop_selected_images(tmp_path):
    from dagent.providers.model_io import ModelUserInput
    provider = MockProvider([])
    async def prepare(request, **kwargs):
        changed = replace(request, items=tuple(ModelUserInput(item.source_id, item.text)
            if isinstance(item, ModelUserInput) else item for item in request.items))
        return await provider.prepare_call(changed, **kwargs)
    image = save_image(dagent.ImageData.from_bytes(picture()), tmp_path)
    conversation = dagent.ConversationState(schema_version=6,
        items=(dagent.UserMessage(content="Look", images=(image,)),))
    with pytest.raises(dagent.ImageInputError, match="preserve selected images"):
        await ContextAssembler(request_preparer=prepare).prepare(system_message={"content":"Help"},
            conversation=conversation, policy=dagent.ContextPolicy(compaction_strategy="cache_aware"),
            enable_new_strategy=True, result_store=ResultStore(tmp_path, ".runtime"))


@pytest.mark.asyncio
@pytest.mark.parametrize("auto", [False, True])
async def test_import_before_new_upload_emits_only_new_visual_format(tmp_path, auto):
    image = save_image(dagent.ImageData.from_bytes(picture()), tmp_path)
    old = dagent.ImageReference(reference=image.source.reference, width=image.source.width, height=image.source.height)
    conversation = dagent.ConversationState(schema_version=5,
        items=(dagent.UserMessage(content="Old", images=(old,)),))
    responses = ([ChatResponse(content="tool")] if auto else []) + [ChatResponse(content="Continued")]
    batches = []
    with closing(dagent.Runner(provider=MockProvider(responses), workspace=tmp_path)) as runner:
        target_type = dagent.AutoAgent if auto else dagent.ToolAgent
        target = target_type(profile="conversation", capabilities=[], context=dagent.ContextPolicy(compaction_strategy="cache_aware"))
        async for event in runner.stream(target, input="New", conversation=conversation, workspace_path=tmp_path,
            input_uploads=[dagent.ArtifactUpload("new.png", picture("blue"), model_input="image")],
            persistence=dagent.StreamPersistenceOptions()):
            if event.type == "conversation.changed":
                batches.append(event.data)
                await runner.acknowledge_changes(event.data.run_id, event.data.batch_id)
            if event.type == "run.failed":
                pytest.fail(event.data.message)
    assert batches and all(batch.schema_version == 3 and batch.conversation_schema_version == 6 for batch in batches)
    assert batches[-1].status == "completed"
    assert batches[-1].context_usage[-1].image_pipeline_upgraded
    assert batches[-1].context_usage[-1].prefix_break_reason == "image_pipeline_upgrade"
    assert conversation.schema_version == 5 and conversation.items[0].images[0].source is None


def test_normalization_applies_icc_and_strips_png_metadata(tmp_path):
    from PIL import ImageCms, PngImagePlugin
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Comment", "Not part of the model input")
    output = BytesIO()
    Image.new("RGB", (4, 4), "red").save(output, "PNG", pnginfo=metadata,
        icc_profile=ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    source = output.getvalue()
    normalized = save_image(dagent.ImageData.from_bytes(source), tmp_path)
    assert normalized.source.reference.sha256 == hashlib.sha256(source).hexdigest()
    assert normalized.source.reference != normalized.reference
    with Image.open(tmp_path / normalized.reference.path) as actual:
        assert actual.mode == "RGB" and not actual.info
        assert actual.getpixel((0, 0)) == (255, 0, 0)


def test_source_dimensions_are_checked_before_normalization(tmp_path):
    store = ImageStore(dagent.ImageInputPolicy(max_image_dimension=100))
    with pytest.raises(dagent.ImageRequestLimitExceeded, match="max_image_dimension"):
        store.admit(dagent.ImageData.from_bytes(png((101, 1))), tmp_path)
    assert not (tmp_path / ".runtime/images/objects").exists()


def test_request_byte_limit_uses_jpeg_ladder_and_additional_shrinking(tmp_path, monkeypatch):
    import random
    output = BytesIO()
    Image.frombytes("RGB", (128, 128), random.Random(0).randbytes(128 * 128 * 3)).save(output, "PNG")
    store = ImageStore(dagent.ImageInputPolicy())
    source = store.admit(dagent.ImageData.from_bytes(output.getvalue()), tmp_path)
    attempts = []
    encode = store._encode
    def record(raster, codec, quality=None):
        attempts.append((raster.size, codec, quality))
        return encode(raster, codec, quality)
    monkeypatch.setattr(store, "_encode", record)
    variant = store.derive(source, tmp_path, dagent.ImageRequestPolicy(max_bytes=8000))
    assert variant.image.reference.byte_length <= 8000
    assert variant.image.width < 128 and variant.image.height < 128
    assert variant.image.reference.media_type == "image/jpeg"
    assert [(codec, quality) for size, codec, quality in attempts if size == (128, 128)] == [
        ("PNG", None), ("JPEG", 90), ("JPEG", 85), ("JPEG", 75)]


def test_restoring_only_delivered_resources_preserves_transform_cache(tmp_path, monkeypatch):
    from dagent.capabilities.image_projection import save_image as admit, project_images as derive
    from dagent.capabilities.image_store import image_resource_context
    policy = dagent.ImageInputPolicy()
    request_policy = dagent.ImageRequestPolicy(max_dimension=20)
    resources = {}
    def note(reference, workspace, directory):
        resources[reference.path] = (Path(workspace) / reference.path).read_bytes()
    original, restored = tmp_path / "original", tmp_path / "restored"
    with image_store_context(ImageStore(policy)), image_resource_context(note), image_model_policy_context(
        ImageModelPolicy(request=request_policy)):
        source = admit(dagent.ImageData.from_bytes(png()), original)
        first, = derive((source,), original)
    assert sum("/transforms/" in path for path in resources) == 2
    for path, data in resources.items():
        destination = restored / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    store = ImageStore(policy)
    def reject_encoding(*args, **kwargs):
        pytest.fail("Restored cached images must not be re-encoded")
    monkeypatch.setattr(store, "_encode", reject_encoding)
    with image_store_context(store):
        assert store.derive(source, restored, request_policy) == first.variant

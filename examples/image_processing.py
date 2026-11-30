"""Inspect cached request-image evidence without an exact visual counter.

Run: uv run python -m examples.image_processing
"""

import asyncio
import json
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

import dagent
from dagent.providers import ChatResponse, MockProvider


async def main() -> None:
    source = BytesIO()
    Image.new("RGB", (2400, 1200), "navy").save(source, "PNG")
    policy = dagent.ImageInputPolicy(
        request_defaults=dagent.ImageRequestPolicy(max_dimension=512))
    provider = MockProvider([ChatResponse(content="First view."), ChatResponse(content="Still visible.")])
    target = dagent.ToolAgent(profile="conversation", capabilities=[],
        context=dagent.ContextPolicy(compaction_strategy="cache_aware"))
    with TemporaryDirectory() as workspace, closing(dagent.Runner(
        provider=provider, workspace=workspace, image_input_policy=policy,
    )) as runner:
        first = await runner.run(target, input="Describe this image.", input_uploads=[
            dagent.ArtifactUpload("source.png", source.getvalue(), model_input="image")])
        second = await runner.run(target, input="Look again.", conversation=first.conversation,
            workspace_path=first.workspace_path)
        def manifest(result):
            ref = result.conversation.items[-1].model_call.request_images
            return json.loads((Path(result.workspace_path) / ref.path).read_text())
        before, after = manifest(first), manifest(second)
        variant = after["images"][0]["variant"]
        assert before["images"][0]["variant"] == variant
        assert (variant["image"]["width"], variant["image"]["height"]) == (512, 256)
        assert variant["image"]["width"] * variant["image"]["height"] <= policy.request_defaults.max_pixels
        assert (variant["source"]["source"]["width"], variant["source"]["source"]["height"]) == (2400, 1200)
        assert second.conversation.items[-1].model_call.image_budget.precision == "estimated"
        print(json.dumps(variant["image"], indent=2))


if __name__ == "__main__":
    asyncio.run(main())

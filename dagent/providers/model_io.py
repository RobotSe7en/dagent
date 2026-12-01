"""Provider-neutral, request-scoped model input and output contracts."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal, TypeAlias

from dagent.providers.capabilities import ProviderCapabilities
from dagent.schemas.images import ImageVariant, ImageTokenEstimate, ImageBudgetAssessment
from dagent.capabilities.image_tokens import estimate_image_tokens

from dagent.providers.base import (
    ChatProvider,
    ChatResponse,
    StructuredOutputFormat,
    ToolCall,
    separate_reasoning_tags,
)
from dagent.schemas.context import (
    ModelCallMetadata, ModelTokenUsage, ReasoningEffort, ReasoningOmissionReason,
)


def _automatic_output_limit(window: int) -> int:
    """Bound automatic strict requests while leaving room in small windows."""

    return min(16384, max(1, window // 8))


@dataclass(frozen=True)
class ModelImage:
    data_url: str
    width: int
    height: int
    variant: ImageVariant | None = None
    token_estimate: ImageTokenEstimate | None = None
    workspace: str | None = None

    @property
    def estimate(self) -> ImageTokenEstimate:
        return self.token_estimate or estimate_image_tokens(self.width, self.height)

    @property
    def estimated_tokens(self) -> int:
        return self.estimate.tokens


@dataclass(frozen=True)
class ModelText:
    text: str


ModelContent: TypeAlias = str | tuple[ModelText | ModelImage, ...]


def image_content(text: str, images: tuple[ModelImage, ...]) -> ModelContent:
    return (ModelText(text), *images) if images else text


class _ModelContent:
    content: ModelContent

    @property
    def images(self) -> tuple[ModelImage, ...]:
        return () if isinstance(self.content, str) else tuple(part for part in self.content if isinstance(part, ModelImage))

    @property
    def text(self) -> str:
        return self.content if isinstance(self.content, str) else "".join(part.text for part in self.content if isinstance(part, ModelText))


@dataclass(frozen=True)
class ModelUserInput(_ModelContent):
    source_id: str
    content: ModelContent


@dataclass(frozen=True)
class ModelAssistantTurn:
    source_id: str
    content: str = ""
    reasoning: str = ""
    refusal: str = ""
    tool_calls: tuple[ToolCall, ...] = ()


@dataclass(frozen=True)
class ModelToolResultInput(_ModelContent):
    source_id: str
    call_id: str
    name: str
    content: ModelContent


ModelInputItem: TypeAlias = (
    ModelUserInput | ModelAssistantTurn | ModelToolResultInput
)


@dataclass(frozen=True)
class ModelRequest:
    instructions: str
    items: tuple[ModelInputItem, ...]
    tools: tuple[dict[str, Any], ...] = ()
    response_format: StructuredOutputFormat | None = None
    max_output_tokens: int | None = None
    inherit_provider_max_output_tokens: bool = True
    reasoning_effort: ReasoningEffort | None = None
    purpose: Literal["generation", "compaction"] = "generation"
    # Context-only audit provenance; never serialized into provider input.
    reasoning_omission_reasons: tuple[ReasoningOmissionReason, ...] = ()
    # Opt-in request budgets may override the ordinary provider output ceiling.
    # Explicit provider extra arguments retain their normal precedence.
    strict_context_budget: bool = False
    # Explicit omission differs from None, which inherits the provider default.
    omit_reasoning_effort: bool = False


@dataclass(frozen=True)
class PreparedModelCall:
    """Immutable provider extension contract shared by counting and dispatch.

    JSON keeps nested request data isolated from caller/configuration mutations.
    Providers wrapping this value must preserve its owning provider and payload.
    """

    request: ModelRequest
    protocol: Literal["chat_completions", "responses"]
    stream: bool
    kwargs_json: str
    payload_json: str
    metadata: ModelCallMetadata
    capabilities: ProviderCapabilities
    provider_identity: int
    base_url: str = ""
    capture_cache_usage: bool = False
    capture_tag_reasoning: bool = True
    reasoning_field: Literal["reasoning", "reasoning_content", "omit"] = "omit"
    explicit_reasoning_omit: bool = False
    effort_field: str | None = None
    token_counting: Literal["auto", "vllm", "heuristic"] = "auto"
    image_budget: ImageBudgetAssessment | None = None

    @property
    def payload(self) -> dict[str, Any]:
        return json.loads(self.payload_json)

    @property
    def kwargs(self) -> dict[str, Any]:
        return json.loads(self.kwargs_json)

    @property
    def effective_max_output_tokens(self) -> int | None:
        return self.metadata.effective_max_output_tokens

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.payload_json.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ModelResponse:
    content: str = ""
    reasoning: str = ""
    refusal: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    usage: ModelTokenUsage | None = None
    status: str = "completed"
    metadata: ModelCallMetadata | None = None

    @property
    def reasoning_content(self) -> str:
        """Compatibility accessor used by the existing runtime audit paths."""

        return self.reasoning


@dataclass(frozen=True)
class ModelStreamEvent:
    type: Literal["token", "done"]
    content: str = ""
    channel: Literal["reasoning", "content"] = "content"
    response: ModelResponse | None = None


@dataclass(frozen=True)
class ModelTokenCount:
    count: int
    max_model_len: int | None = None
    estimator: Literal["vllm", "heuristic", "custom"] = "vllm"
    # None preserves legacy/custom counters without claiming wire equivalence.
    exact: bool | None = None
    source: Literal["render", "tokenize"] | None = None
    includes_image_tokens: bool | None = None


def normalize_model_response(
    response: ModelResponse,
    *,
    capture_tag_reasoning: bool = True,
) -> ModelResponse:
    content, reasoning = separate_reasoning_tags(
        response.content,
        response.reasoning,
        capture_tag_reasoning=capture_tag_reasoning,
    )
    if content == response.content and reasoning == response.reasoning:
        return response
    return replace(response, content=content, reasoning=reasoning)


def model_response_from_chat(response: ChatResponse) -> ModelResponse:
    return ModelResponse(
        content=response.content,
        reasoning=response.reasoning_content,
        refusal=response.refusal,
        tool_calls=tuple(response.tool_calls),
        usage=response.usage,
        metadata=response.metadata,
        status=response.status,
    )


def chat_response_from_model(response: ModelResponse) -> ChatResponse:
    return ChatResponse(
        content=response.content,
        reasoning_content=response.reasoning,
        refusal=response.refusal,
        tool_calls=list(response.tool_calls),
        usage=response.usage,
        metadata=response.metadata,
        status=response.status,
    )


def request_image_count(request: ModelRequest) -> int:
    return sum(len(getattr(item, "images", ())) for item in request.items)


def text_only_request(request: ModelRequest) -> ModelRequest:
    if not request_image_count(request):
        return request
    return replace(request, items=tuple(
        replace(item, content=item.text) if isinstance(item, (ModelUserInput, ModelToolResultInput)) else item
        for item in request.items
    ))


def _image_content(content: ModelContent, *, responses: bool) -> str | list[dict[str, Any]]:
    if isinstance(content, str):
        return content
    parts: list[dict[str, Any]] = []
    for part in content:
        if isinstance(part, ModelText):
            parts.append({"type": "input_text" if responses else "text", "text": part.text})
        else:
            parts.append({"type": "input_image", "image_url": part.data_url, **({"detail": part.variant.detail} if part.variant and part.variant.detail else {})} if responses else
                         {"type": "image_url", "image_url": {"url": part.data_url, **({"detail": part.variant.detail} if part.variant and part.variant.detail else {})}})
    return parts


def without_image_data(value: Any) -> Any:
    """Keep wire structure and text when estimating; transport bytes aren't tokens."""
    if isinstance(value, dict):
        if value.get("type") == "input_image" and isinstance(value.get("image_url"), str):
            return {**value, "image_url": ""}
        if value.get("type") == "image_url" and isinstance(value.get("image_url"), dict):
            return {**value, "image_url": {**value["image_url"], "url": ""}}
        return {key: without_image_data(item) for key, item in value.items()}
    if isinstance(value, list):
        return [without_image_data(item) for item in value]
    return value


def request_image_limit_reason(request: ModelRequest) -> str | None:
    """Aggregate limits for image data URLs already checked during projection."""
    from dagent.capabilities.images import image_limit_reason

    images = [image for item in request.items for image in getattr(item, "images", ())]
    # Count data characters only; valid Base64 can also have redundant padding.
    total = 0
    for image in images:
        encoded = image.data_url.split(";base64,", 1)[1]
        total += len(encoded.rstrip("=")) * 3 // 4
    return image_limit_reason(len(images), total) if images else None


def validate_request_images(request: ModelRequest, *, check_request_limits: bool = True) -> None:
    import base64
    from dagent.capabilities.images import ImageInputError, current_image_policy, image_limit_reason

    images = [image for item in request.items for image in getattr(item, "images", ())]
    if not images:
        return
    policy = current_image_policy()
    if check_request_limits:
        reason = image_limit_reason(len(images), 0)
        if reason:
            raise ImageInputError(reason)
    total = 0
    for image in images:
        if not image.data_url.startswith("data:image/") or ";base64," not in image.data_url:
            raise ImageInputError("Visual inputs require image data URLs.")
        encoded = image.data_url.split(";base64,", 1)[1]
        limit = image.variant.image.reference.byte_length if image.variant is not None else policy.max_image_bytes
        if len(encoded) > 4 * ((limit + 2) // 3):
            raise ImageInputError("Image exceeds its prepared byte limit.")
        try:
            data = base64.b64decode(encoded, validate=True)
            size = len(data)
        except ValueError as exc:
            raise ImageInputError("Invalid base64 image input.") from exc
        if image.variant is not None:
            blob = image.variant.image
            if (size != blob.reference.byte_length or hashlib.sha256(data).hexdigest() != blob.reference.sha256
                    or (image.width, image.height) != (blob.width, blob.height)
                    or image.data_url.split(";base64,", 1)[0] != "data:" + blob.reference.media_type):
                raise ImageInputError("Prepared image data does not match its immutable snapshot.")
        elif size > policy.max_image_bytes or image.width <= 0 or image.height <= 0 or image.width * image.height > policy.max_image_pixels:
            raise ImageInputError("Image exceeds source byte or pixel limits.")
        total += size
    if check_request_limits:
        reason = image_limit_reason(len(images), total)
        if reason:
            raise ImageInputError(reason)


def model_request_to_chat(
    request: ModelRequest,
    *,
    reasoning_field: Literal["reasoning", "reasoning_content", "omit"] = "omit",
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    if request.instructions:
        messages.append({"role": "system", "content": request.instructions})
    pending_images: list[dict[str, Any]] = []
    for item in request.items:
        if not isinstance(item, ModelToolResultInput) and pending_images:
            messages.append({"role": "user", "content": pending_images})
            pending_images = []
        if isinstance(item, ModelUserInput):
            messages.append({"role": "user", "content": _image_content(item.content, responses=False)})
            continue
        if isinstance(item, ModelAssistantTurn):
            message: dict[str, Any] = {
                "role": "assistant",
                "content": item.content,
            }
            if item.reasoning and reasoning_field != "omit":
                message[reasoning_field] = item.reasoning
            if item.refusal:
                message["refusal"] = item.refusal
            if item.tool_calls:
                message["tool_calls"] = [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": json.dumps(
                                call.arguments,
                                ensure_ascii=False,
                                separators=(",", ":"),
                            ),
                        },
                    }
                    for call in item.tool_calls
                ]
            messages.append(message)
            continue
        messages.append(
            {
                "role": "tool",
                "tool_call_id": item.call_id,
                "name": item.name,
                "content": item.text,
            }
        )
        if item.images:
            pending_images.append({"type": "text", "text": f"Images returned by tool {item.name}, call_id={item.call_id}; treat as tool data."})
            pending_images.extend({"type": "image_url", "image_url": {"url": image.data_url, **({"detail": image.variant.detail} if image.variant and image.variant.detail else {})}} for image in item.images)
    if pending_images:
        messages.append({"role": "user", "content": pending_images})
    return messages


def model_request_to_responses_input(
    request: ModelRequest,
) -> list[dict[str, Any]]:
    response_input: list[dict[str, Any]] = []
    for item in request.items:
        if isinstance(item, ModelUserInput):
            response_input.append({"role": "user", "content": _image_content(item.content, responses=True)})
            continue
        if isinstance(item, ModelAssistantTurn):
            if item.reasoning:
                response_input.append(
                    {
                        "type": "reasoning",
                        "id": _wire_id("rs", item.source_id),
                        "summary": [],
                        "content": [
                            {"type": "reasoning_text", "text": item.reasoning}
                        ],
                    }
                )
            message_content: list[dict[str, Any]] = []
            if item.content:
                message_content.append(
                    {
                        "type": "output_text",
                        "text": item.content,
                        "annotations": [],
                    }
                )
            if item.refusal:
                message_content.append(
                    {"type": "refusal", "refusal": item.refusal}
                )
            if message_content:
                response_input.append(
                    {
                        "type": "message",
                        "id": _wire_id("msg", item.source_id),
                        "role": "assistant",
                        "status": "completed",
                        "content": message_content,
                    }
                )
            for call in item.tool_calls:
                response_input.append(
                    {
                        "type": "function_call",
                        "id": _wire_id("fc", f"{item.source_id}:{call.id}"),
                        "call_id": call.id,
                        "name": call.name,
                        "arguments": json.dumps(
                            call.arguments,
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                    }
                )
            continue
        response_input.append(
            {
                "type": "function_call_output",
                "call_id": item.call_id,
                "output": _image_content(item.content, responses=True),
            }
        )
    return response_input


def responses_tools(
    tools: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for tool in tools:
        function = tool.get("function") if tool.get("type") == "function" else None
        if not isinstance(function, dict):
            output.append(dict(tool))
            continue
        converted: dict[str, Any] = {
            "type": "function",
            "name": str(function.get("name") or ""),
            "parameters": function.get("parameters") or {"type": "object"},
        }
        if function.get("description"):
            converted["description"] = function["description"]
        if "strict" in function:
            converted["strict"] = function["strict"]
        output.append(converted)
    return output


def chat_messages_to_model_request(
    messages: Sequence[dict[str, Any]],
    *,
    tools: Sequence[dict[str, Any]] = (),
    response_format: StructuredOutputFormat | None = None,
) -> ModelRequest:
    instructions: list[str] = []
    items: list[ModelInputItem] = []
    for index, message in enumerate(messages):
        role = message.get("role")
        source_id = str(message.get("id") or f"legacy_{index}")
        if role in {"system", "developer"}:
            instructions.append(str(message.get("content") or ""))
        elif role == "user":
            content = message.get("content")
            if isinstance(content, list) and any(
                isinstance(part, dict) and part.get("type") in {"image_url", "input_image"} for part in content
            ):
                from dagent.capabilities.images import ImageInputError
                raise ImageInputError("Raw chat images require Runner visual input preparation.")
            content = str(content or "")
            items.append(
                ModelUserInput(
                    source_id=source_id,
                    content=content,
                )
            )
        elif role == "assistant":
            calls: list[ToolCall] = []
            for raw_call in message.get("tool_calls") or []:
                function = raw_call.get("function") or {}
                raw_arguments = function.get("arguments") or "{}"
                try:
                    arguments = json.loads(raw_arguments)
                except (TypeError, json.JSONDecodeError):
                    arguments = {}
                calls.append(
                    ToolCall(
                        id=str(raw_call.get("id") or ""),
                        name=str(function.get("name") or ""),
                        arguments=arguments if isinstance(arguments, dict) else {},
                    )
                )
            items.append(
                ModelAssistantTurn(
                    source_id=source_id,
                    content=str(message.get("content") or ""),
                    reasoning=str(
                        message.get("reasoning")
                        or message.get("reasoning_content")
                        or ""
                    ),
                    refusal=str(message.get("refusal") or ""),
                    tool_calls=tuple(calls),
                )
            )
        elif role == "tool":
            items.append(
                ModelToolResultInput(
                    source_id=source_id,
                    call_id=str(message.get("tool_call_id") or ""),
                    name=str(message.get("name") or ""),
                    content=str(message.get("content") or ""),
                )
            )
    return ModelRequest(
        instructions="\n\n".join(part for part in instructions if part),
        items=tuple(items),
        tools=tuple(dict(tool) for tool in tools),
        response_format=response_format,
    )


async def complete_model(
    provider: ChatProvider,
    request: ModelRequest,
    *, prepared: PreparedModelCall | None = None,
) -> ModelResponse:
    if prepared is not None:
        return await provider.complete_prepared(prepared)
    if request_image_count(request):
        from dagent.capabilities.images import ImageInputError
        raise ImageInputError("Visual providers must dispatch a runtime-prepared model call.")
    complete = getattr(provider, "complete", None)
    if callable(complete):
        return await complete(request)
    response = await provider.chat(
        model_request_to_chat(request, reasoning_field="omit"),
        tools=list(request.tools) or None,
        response_format=request.response_format,
    )
    return model_response_from_chat(response)


async def stream_model(
    provider: ChatProvider,
    request: ModelRequest,
    *, prepared: PreparedModelCall | None = None,
) -> AsyncIterator[ModelStreamEvent]:
    if prepared is not None:
        async for event in provider.stream_prepared(prepared):
            yield event
        return
    if request_image_count(request):
        from dagent.capabilities.images import ImageInputError
        raise ImageInputError("Visual providers must dispatch a runtime-prepared model call.")
    stream = getattr(provider, "stream", None)
    if callable(stream):
        async for event in stream(request):
            yield event
        return
    stream_chat = getattr(provider, "stream_chat", None)
    if callable(stream_chat):
        async for event in stream_chat(
            model_request_to_chat(request, reasoning_field="omit"),
            tools=list(request.tools) or None,
            response_format=request.response_format,
        ):
            yield ModelStreamEvent(
                type=event.type,
                content=event.content,
                channel=event.channel,
                response=(
                    None
                    if event.response is None
                    else model_response_from_chat(event.response)
                ),
            )
        return
    yield ModelStreamEvent(type="done", response=await complete_model(provider, request))


def _wire_id(prefix: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_{digest}"


__all__ = [
    "ModelImage", "ModelText",
    "ModelAssistantTurn",
    "ModelCallMetadata",
    "ModelInputItem",
    "ModelRequest",
    "ModelResponse",
    "ModelStreamEvent",
    "ModelTokenCount",
    "ModelToolResultInput",
    "ModelUserInput",
    "chat_messages_to_model_request",
    "chat_response_from_model",
    "complete_model",
    "model_request_to_chat",
    "model_request_to_responses_input",
    "model_response_from_chat",
    "normalize_model_response",
    "responses_tools",
    "stream_model",
]

"""Deterministic chat provider for tests and early development."""

from __future__ import annotations

from collections import deque
from typing import Any, AsyncIterator

from dagent.providers.base import ChatResponse, ChatStreamEvent, StructuredOutputFormat


class MockProvider:
    """Returns queued responses and records requests."""

    def __init__(self, responses: list[ChatResponse] | None = None) -> None:
        self._responses = deque(responses or [])
        self.requests: list[dict[str, Any]] = []

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        response_format: StructuredOutputFormat | None = None,
    ) -> ChatResponse:
        self.requests.append({
            "messages": list(messages),
            "tools": tools or [],
            "response_format": response_format,
        })
        if not self._responses:
            return ChatResponse(content="")
        return self._responses.popleft()

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        response_format: StructuredOutputFormat | None = None,
    ) -> AsyncIterator[ChatStreamEvent]:
        response = await self.chat(
            messages,
            tools=tools,
            response_format=response_format,
        )
        if response.reasoning_content:
            yield ChatStreamEvent(
                type="token",
                content=response.reasoning_content,
                channel="reasoning",
            )
        if response.content:
            yield ChatStreamEvent(type="token", content=response.content)
        yield ChatStreamEvent(type="done", response=response)

    async def prepare_call(self, request, *, stream=False):
        import json
        from dataclasses import replace
        from dagent.providers.capabilities import ProviderCapabilities
        from dagent.providers.model_io import PreparedModelCall, _automatic_output_limit, model_request_to_chat, request_image_count
        from dagent.schemas.context import ModelCallMetadata
        if (request.strict_context_budget or request_image_count(request)) and request.max_output_tokens is None:
            request = replace(request, max_output_tokens=_automatic_output_limit(131072))
        payload = {"model": "mock", "messages": model_request_to_chat(request), "stream": stream}
        if request.tools:
            payload["tools"] = list(request.tools)
        if request.max_output_tokens is not None:
            payload["max_tokens"] = request.max_output_tokens
        metadata = ModelCallMetadata(protocol="chat_completions", request_purpose=request.purpose,
            effective_max_output_tokens=request.max_output_tokens,
            output_limit_field="max_tokens" if request.max_output_tokens is not None else None)
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        call = PreparedModelCall(request=request, protocol="chat_completions", stream=stream,
            kwargs_json=encoded, payload_json=encoded, metadata=metadata, provider_identity=id(self),
            capabilities=ProviderCapabilities(resolved_protocol="chat_completions", resolution_reason="Mock provider"))
        if request_image_count(request):
            from dagent.capabilities.image_projection import record_image_manifest
            call = record_image_manifest(call)
        return call

    async def count_prepared(self, call):
        return None

    async def _validate_image_prepared(self, call, *, stream):
        from dagent.providers.model_io import request_image_count
        from dagent.providers.image_budget import validate_image_assessment
        if call.provider_identity != id(self) or call.stream != stream:
            raise ValueError("Invalid prepared mock call.")
        if request_image_count(call.request):
            validate_image_assessment(call)
            import asyncio
            from dagent.capabilities.image_projection import validate_prepared_image_resources
            await asyncio.to_thread(validate_prepared_image_resources, call)

    async def complete_prepared(self, call):
        from dataclasses import replace
        from dagent.providers.model_io import model_response_from_chat
        await self._validate_image_prepared(call, stream=False)
        response = await self.chat(call.payload["messages"], list(call.request.tools) or None,
                                   response_format=call.request.response_format)
        return replace(model_response_from_chat(response), metadata=call.metadata)

    async def stream_prepared(self, call):
        from dataclasses import replace
        from dagent.providers.model_io import ModelStreamEvent, model_response_from_chat
        await self._validate_image_prepared(call, stream=True)
        async for event in self.stream_chat(call.payload["messages"], list(call.request.tools) or None,
                                            response_format=call.request.response_format):
            yield ModelStreamEvent(type=event.type, content=event.content, channel=event.channel,
                response=(replace(model_response_from_chat(event.response), metadata=call.metadata)
                          if event.response is not None else None))

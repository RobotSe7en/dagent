"""Generic LLM-backed agent role loaded from an editable profile."""

from __future__ import annotations

from dagent.harness_runtime.conversation_changes import flush_resources, publish_messages, current_changes
from dagent.schemas.conversation import ResultObservation, conversation_with_images
from dagent.harness_runtime.result_storage import ResultStore

import json
import re
from pathlib import Path
from typing import Any

from dagent.profiles import AgentProfile
from dagent.providers import ChatProvider, ChatResponse
from dagent.providers.base import normalize_chat_response
from dagent.providers.model_io import chat_response_from_model
from dagent.harness_runtime.context import ContextAssembler
from dagent.harness_runtime.model_observation import complete_model_call
from dagent.harness_runtime.llm_retry import run_with_llm_retries
from dagent.schemas import AssistantMessage, ContextPolicy, ContextUsage, ConversationState, UserMessage
from dagent.state import PromptBuilder, PromptRequest


class ProfiledAgent:
    """Runs a single profile-defined LLM role."""

    def __init__(
        self,
        *,
        provider: ChatProvider,
        profile: AgentProfile,
        prompt_builder: PromptBuilder | None = None,
        context_policy: ContextPolicy | None = None,
        context_assembler: ContextAssembler | None = None,
    ) -> None:
        self.provider = provider
        self.profile = profile
        self.prompt_builder = prompt_builder or PromptBuilder()
        self.context_policy = context_policy or ContextPolicy()
        self.context_assembler = context_assembler or ContextAssembler(
            context_window_tokens=getattr(
                provider,
                "configured_context_window_tokens",
                getattr(provider, "context_window_tokens", None),
            ),
            max_output_tokens=getattr(provider, "max_output_tokens", None),
            server_max_model_len=getattr(provider, "server_max_model_len", None),
            model_context_window_tokens=getattr(
                provider, "model_context_window_tokens", None,
            ),
            request_preparer=getattr(provider, "prepare_call", None),
            prepared_token_counter=getattr(provider, "count_prepared", None),
            request_token_counter=getattr(provider, "count_tokens", None),
            image_model_policy=getattr(provider, "image_policy", None),
            image_token_estimator=getattr(provider, "estimate_image_tokens", None),
            request_reasoning_field=getattr(
                provider,
                "context_reasoning_field",
                None,
            ),
        )

    async def run_text_response(
        self,
        *,
        task_content: str,
        workspace_path: str | Path | None = None,
        result_observations: tuple[ResultObservation, ...] = (),
        result_store: ResultStore | None = None,
        **prompt_values: Any,
    ) -> tuple[ChatResponse, ContextUsage]:
        messages = self.prompt_builder.build(
            PromptRequest(
                profile=self.profile,
                task_content=task_content,
                workspace_path=workspace_path,
                variables=prompt_values,
            )
        )
        if len(messages) != 2 or messages[0].get("role") != "system":
            raise ValueError("Profiled agent prompt must contain system and user messages.")
        conversation = conversation_with_images(ConversationState().model_copy(update={
            "items": (
                UserMessage(
                    content=str(messages[1].get("content") or ""),
                    scope="validator",
                    visibility="internal",
                    result_observations=result_observations,
                ),
            ),
        }))
        await publish_messages(conversation.items)
        prepared = await self.context_assembler.prepare(
            result_store=result_store,
            system_message=messages[0],
            conversation=conversation,
            policy=self.context_policy,
            # Profiled agents have no tools: keep their context bounded, but
            # write no files they could never read.
            result_overflow="truncate",
        )

        async def chat_attempt() -> ChatResponse:
            return chat_response_from_model(await complete_model_call(self.provider, prepared.request, prepared=prepared.prepared_call))

        await publish_messages(prepared.conversation.items)
        await flush_resources()
        response = normalize_chat_response(
            await run_with_llm_retries(chat_attempt)
        )
        changes = current_changes()
        if changes is not None and changes.response is not None:
            record = changes.response
            await record.finish(AssistantMessage(
                id=record.message_id, run_id=record.context.run_id,
                content=response.content, reasoning=response.reasoning_content,
                refusal=response.refusal, usage=response.usage, model_call=response.metadata,
                scope="validator", visibility="internal",
            ), status="completed" if response.status == "completed" else "failed")
        return response, prepared.usage

    async def run_text(
        self,
        *,
        task_content: str,
        workspace_path: str | Path | None = None,
        **prompt_values: Any,
    ) -> str:
        response, _usage = await self.run_text_response(
            task_content=task_content,
            workspace_path=workspace_path,
            **prompt_values,
        )
        return response.content

    async def run_json(
        self,
        *,
        task_content: str,
        workspace_path: str | Path | None = None,
        **prompt_values: Any,
    ) -> dict[str, Any]:
        return extract_json_object(
            await self.run_text(
                task_content=task_content,
                workspace_path=workspace_path,
                **prompt_values,
            )
        )

    async def run_json_response(
        self,
        *,
        task_content: str,
        workspace_path: str | Path | None = None,
        **prompt_values: Any,
    ) -> tuple[dict[str, Any], ChatResponse, ContextUsage]:
        response, usage = await self.run_text_response(
            task_content=task_content,
            workspace_path=workspace_path,
            **prompt_values,
        )
        return extract_json_object(response.content), response, usage


def extract_json_object(content: str) -> dict[str, Any]:
    stripped = content.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)

    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        parsed = _decode_first_json_object(stripped)

    if not isinstance(parsed, dict):
        raise ValueError("Agent response JSON must be an object.")
    return parsed


def _decode_first_json_object(content: str) -> Any:
    decoder = json.JSONDecoder()
    cursor = 0
    while True:
        start = content.find("{", cursor)
        if start == -1:
            raise ValueError("Agent response did not contain a JSON object.")
        try:
            parsed, _ = decoder.raw_decode(content[start:])
        except json.JSONDecodeError:
            cursor = start + 1
            continue
        return parsed

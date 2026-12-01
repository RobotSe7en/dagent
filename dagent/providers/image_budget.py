"""Shared visual-budget arithmetic and frozen-request verification."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace

from dagent.schemas.images import ImageBudgetAssessment


def complete_input_count(request, count):
    """An unscoped visual counter supplies window facts, not a complete count."""
    from dagent.providers.model_io import request_image_count
    if request_image_count(request) and (count is None or count.exact is not True
                                        or count.includes_image_tokens is not True):
        return None
    return count


def image_fingerprint(request):
    value = [(item.source_id, image.variant.model_dump(mode="json") if image.variant else None,
              hashlib.sha256(image.data_url.encode()).hexdigest(), image.estimate.model_dump(mode="json"))
             for item in request.items for image in getattr(item, "images", ())]
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def assess_image_call(call, *, input_tokens, window, margin, count=None):
    from dagent.providers.model_io import request_image_count
    if not request_image_count(call.request):
        return call
    output = call.effective_max_output_tokens
    if output is None or output >= window or input_tokens + output > window:
        raise ValueError("Visual budget assessment requires a fitting request and a bounded output limit.")
    exact = complete_input_count(call.request, count) is not None
    assessment = ImageBudgetAssessment(request_fingerprint=call.fingerprint,
        image_fingerprint=image_fingerprint(call.request), provider_identity=call.provider_identity,
        input_tokens=input_tokens, output_tokens=output, context_window_tokens=window,
        precision="exact" if exact else "estimated",
        source=(count.source or count.estimator) if exact else "+".join(sorted({
            image.estimate.rule_id + ":" + image.estimate.rule_version
            for item in call.request.items for image in getattr(item, "images", ())})),
        safety_margin=0 if exact else margin)
    return replace(call, image_budget=assessment,
                   metadata=call.metadata.model_copy(update={"image_budget": assessment}))


def validate_image_assessment(call):
    from dagent.capabilities.images import ImageInputError
    assessment = call.image_budget
    if (assessment is None or assessment.request_fingerprint != call.fingerprint
            or assessment.provider_identity != call.provider_identity
            or assessment.image_fingerprint != image_fingerprint(call.request)
            or assessment.output_tokens != call.effective_max_output_tokens
            or assessment.input_tokens + assessment.output_tokens > assessment.context_window_tokens):
        raise ImageInputError("Visual requests require a matching frozen-request budget assessment.")


def estimated_payload_tokens(call, counter):
    from dagent.providers.model_io import without_image_data
    return counter.count_text(json.dumps(without_image_data(call.payload), ensure_ascii=False)) + sum(
        image.estimated_tokens for item in call.request.items for image in getattr(item, "images", ()))


def validate_prepared_image_selection(request, call):
    from dagent.capabilities.images import ImageInputError
    def selected(value):
        return [(item.source_id, image.data_url, image.variant.detail if image.variant else None)
                for item in value.items for image in getattr(item, "images", ())]
    if selected(request) != selected(call.request):
        raise ImageInputError("Provider preparation must preserve selected images and their associations.")

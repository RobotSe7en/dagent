"""Independent distillation is separate from its source runs and persistence context."""

import asyncio
from contextvars import ContextVar

import pytest

import dagent
from dagent.capabilities.sandbox_context import current_run_execution, run_execution_context
from dagent.capabilities.workspace import workspace_context
from dagent.harness_runtime.execution_usage import ExecutionUsageTracker, execution_usage_scope, _CURRENT_EXECUTION_USAGE
from dagent.harness_runtime.conversation_changes import current_changes
from dagent.providers import ChatResponse, MockProvider, ToolCall


PROBE = ContextVar("distillation_test_probe", default=None)


def source_result(run_id="source", items=(), status="completed"):
    return dagent.RunResult(state=dagent.RunState(run_id=run_id, kind="tool", status=status,
        conversation=dagent.ConversationState(items=items), user_request="Prepare a report"), output_text="Done")


def tool_response(name, arguments, call_id="call"):
    return ChatResponse(tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments)])


def save_responses():
    return [
        tool_response("skill_view", {"name": "skill-creator"}, "creator"),
        tool_response("tool_write_file", {"path": "draft/SKILL.md", "content":
            "---\nname: reporting\ndescription: Verified report method\n---\nNormalize dates before grouping."}, "write"),
        tool_response("skill_save", {"source_dir": "draft"}, "save"),
        ChatResponse(content="Saved reporting."),
    ]


def test_signals_are_scoped_and_explicit_evidence_obeys_eligibility():
    previous = dagent.UserMessage(id="steer_old", run_id="old", content="Old correction")
    assert not dagent.evaluate_distillation_signals(source_result(items=(previous,))).should_distill
    current = dagent.UserMessage(id="steer_current", run_id="source", content="Current correction")
    assessment = dagent.evaluate_distillation_signals(source_result(items=(current,)))
    assert [signal.kind for signal in assessment.signals] == ["user_steer"]
    assert not dagent.evaluate_distillation_signals(source_result(status="failed"), feedback="learn").should_distill
    assert dagent.evaluate_distillation_signals([source_result("a"), source_result("b")]).should_distill
    assert dagent.evaluate_distillation_signals(source_result(), feedback="A verified correction").should_distill


@pytest.mark.parametrize("options", [{"max_steps": True}, {"timeout_seconds": float("inf")},
    {"max_pending": -1}, {"dispatch": lambda _: None, "save_root": "saved"}])
def test_config_validation(options):
    with pytest.raises(ValueError):
        dagent.SkillDistillationConfig(**options)


@pytest.mark.asyncio
async def test_explicit_save_runs_with_clean_context_and_separate_records(tmp_path):
    snapshots = []
    class Provider(MockProvider):
        async def chat(self, messages, tools=None, **kwargs):
            snapshots.append((PROBE.get(), current_changes(), current_run_execution(), _CURRENT_EXECUTION_USAGE.get()))
            return await super().chat(messages, tools, **kwargs)
    provider = Provider(save_responses())
    runner = dagent.Runner(workspace=tmp_path, provider=MockProvider([]), skill_roots=[])
    source = source_result()
    before = source.model_dump(mode="json")
    tracker = ExecutionUsageTracker()
    token = PROBE.set("source-only")
    try:
        with execution_usage_scope(tracker), workspace_context(tmp_path), run_execution_context("sandbox"):
            result = await runner.distill_skills(source, feedback="This date normalization was verified",
                config=dagent.SkillDistillationConfig(provider=provider, save_root=tmp_path / "saved"))
    finally:
        PROBE.reset(token)
    assert result.status == "saved", result.error
    assert result.source_run_ids == (source.run_id,)
    assert result.distillation_run_id != source.run_id
    assert result.records[0].action == "created"
    assert result.records[0].view.name == "reporting"
    assert result.usage.model_turns == 4 and result.usage.capability_calls == 3
    assert source.model_dump(mode="json") == before
    assert tracker.snapshot().total_operations == 0
    assert all(probe is None and changes is None and execution == "local" and usage is not tracker
               for probe, changes, execution, usage in snapshots)
    assert (tmp_path / "saved/reporting/SKILL.md").is_file()
    runner.close()


@pytest.mark.asyncio
async def test_explicit_no_action_skips_cost_and_requires_target(tmp_path):
    provider = MockProvider([ChatResponse(content="No reusable change.")])
    runner = dagent.Runner(workspace=tmp_path, provider=provider, skill_roots=[])
    with pytest.raises(ValueError, match="explicit"):
        await runner.distill_skills(source_result(), force=True)
    skipped = await runner.distill_skills(source_result(), save_root=tmp_path / "saved")
    assert skipped.status == "skipped" and not provider.requests
    result = await runner.distill_skills(source_result(), force=True, save_root=tmp_path / "saved")
    assert result.status == "no_action" and len(provider.requests) == 1
    assert not (tmp_path / "saved").exists()
    runner.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("persistent", [False, True])
async def test_automatic_starts_after_completion_and_keeps_main_stream_unchanged(tmp_path, persistent):
    began, release = asyncio.Event(), asyncio.Event()
    observations = []
    class Background(MockProvider):
        async def chat(self, messages, tools=None, **kwargs):
            observations.append((PROBE.get(), current_changes()))
            began.set()
            await release.wait()
            return await super().chat(messages, tools, **kwargs)
    provider = MockProvider([tool_response("tool_missing", {}, "failure"), ChatResponse(content="Main done")])
    background = Background([ChatResponse(content="No useful increment")])
    runner = dagent.Runner(workspace=tmp_path, provider=provider, skill_roots=[],
        skill_distillation=dagent.SkillDistillationConfig(provider=background, save_root=tmp_path / "saved"))
    token = PROBE.set("main-context")
    try:
        if persistent:
            events = []
            async for event in runner.stream(dagent.ToolAgent(profile="conversation"), input="Work", persistence=dagent.StreamPersistenceOptions()):
                events.append(event)
                if event.type == "conversation.changed":
                    await runner.acknowledge_changes(event.run_id, event.data.batch_id)
            assert events[-1].type == "conversation.changed"
            assert events[-1].data.status == "completed"
            before_events = list(events)
            source = None
        else:
            source = await runner.run(dagent.ToolAgent(profile="conversation"), input="Work")
            before = source.model_dump(mode="json")
        await asyncio.wait_for(began.wait(), 3)
        assert observations == [(None, None)]
        with pytest.raises(TimeoutError):
            await runner.wait_for_distillations(timeout=0)
        release.set()
        results = await runner.wait_for_distillations(timeout=3)
        assert len(results) == 1 and results[0].status == "no_action"
        assert len(provider.requests) == 2
        if source:
            assert source.model_dump(mode="json") == before
        else:
            assert events == before_events
        assert await runner.wait_for_distillations() == ()
    finally:
        PROBE.reset(token)
        runner.close()


@pytest.mark.asyncio
async def test_dispatch_uses_independent_context_and_no_model(tmp_path):
    observed = []
    def dispatch(trigger):
        observed.append((PROBE.get(), current_changes(), trigger.runs[0].run_id))
    provider = MockProvider([tool_response("tool_missing", {}), ChatResponse(content="Done")])
    runner = dagent.Runner(workspace=tmp_path, provider=provider, skill_roots=[],
        skill_distillation=dagent.SkillDistillationConfig(dispatch=dispatch))
    token = PROBE.set("main")
    try:
        result = await runner.run(dagent.ToolAgent(profile="conversation"), input="Work")
        assert await runner.wait_for_distillations(timeout=3) == ()
    finally:
        PROBE.reset(token)
    assert observed == [(None, None, result.run_id)]
    assert len(provider.requests) == 2
    derived = runner.derive(skill_distillation=None)
    assert derived.skill_distillation is None
    derived.close()
    runner.close()


@pytest.mark.parametrize("kind", ["reviewer_feedback", "tool_recovery", "validation_retry", "file_mutation"])
def test_structured_candidate_signals(kind):
    if kind == "validation_retry":
        item = dagent.UserMessage(run_id="source", content="Retry validation", scope="validator", visibility="internal")
    else:
        item = dagent.ToolResultMessage(run_id="source", call_id="call", name="tool_edit_file",
            capability_id="tool.edit_file", status="failed" if kind == "tool_recovery" else "completed",
            reviewer_feedback="Use a reusable method" if kind == "reviewer_feedback" else None)
    result = dagent.evaluate_distillation_signals(source_result(items=(item,)),
        policy=dagent.SkillDistillationPolicy(on_file_mutation=kind == "file_mutation"))
    assert kind in {signal.kind for signal in result.signals}


def test_existing_successful_save_prevents_duplicate_distillation():
    item = dagent.ToolResultMessage(run_id="source", call_id="save", name="skill_save", capability_id="skill.save", status="completed")
    assert not dagent.evaluate_distillation_signals(source_result(items=(item,)), feedback="More feedback").should_distill


@pytest.mark.asyncio
async def test_automatic_resume_waits_for_completed_review(tmp_path):
    @dagent.tool(risk="high")
    def write(text: str) -> str:
        return text
    main = MockProvider([tool_response("tool_write", {"text": "report"}), ChatResponse(content="Done")])
    background = MockProvider([ChatResponse(content="No further lesson")])
    runner = dagent.Runner(workspace=tmp_path, provider=main, skill_roots=[], capabilities=[write],
        skill_distillation=dagent.SkillDistillationConfig(save_root=tmp_path / "saved", provider=background))
    paused = await runner.run(dagent.ToolAgent(profile="conversation", review="careful"), input="Write")
    assert paused.status == "awaiting_review" and not background.requests
    assert await runner.wait_for_distillations() == ()
    completed = await runner.resume(paused.review.approve(feedback="This is a reusable reporting method"), checkpoint=paused.checkpoint)
    assert completed.status == "completed"
    results = await runner.wait_for_distillations(timeout=3)
    assert len(results) == 1 and results[0].source_run_ids == (completed.run_id,)
    assert len(background.requests) == 1
    runner.close()


@pytest.mark.asyncio
async def test_no_action_and_callback_failure_do_not_change_source(tmp_path, caplog):
    source = source_result()
    before = source.model_dump(mode="json")
    def fail(_):
        raise RuntimeError("callback failed")
    runner = dagent.Runner(workspace=tmp_path, provider=MockProvider([ChatResponse(content="No new knowledge")]), skill_roots=[])
    result = await runner.distill_skills(source, force=True, config=dagent.SkillDistillationConfig(
        save_root=tmp_path / "saved", on_finished=fail))
    assert result.status == "no_action" and source.model_dump(mode="json") == before
    assert "callback failed" in caplog.text
    runner.close()


@pytest.mark.asyncio
async def test_runner_managed_target_honors_distillation_validator(tmp_path):
    seen = []
    runner = dagent.Runner(workspace=tmp_path, provider=MockProvider(save_responses()), skill_roots=[],
        managed_skill_root=tmp_path / "managed")
    result = await runner.distill_skills(source_result(), force=True,
        config=dagent.SkillDistillationConfig(write_validator=seen.append))
    assert result.status == "saved", result.error
    assert len(seen) == 1 and seen[0].qualified_name == "reporting"
    assert runner.skill_store.exists("reporting")
    runner.close()

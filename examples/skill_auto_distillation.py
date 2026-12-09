"""Offline example: finish a task, independently distill it, then reuse the skill.

Run: uv run python -m examples.skill_auto_distillation
"""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

import dagent
from dagent.providers import ChatResponse, MockProvider, ToolCall


def call(name, arguments, call_id):
    return ChatResponse(tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments)])


async def main():
    with TemporaryDirectory(prefix="dagent-distillation-example-") as temporary:
        workspace = Path(temporary)
        main_provider = MockProvider([
            call("tool_read_file", {"path": "missing.csv"}, "read"),
            call("tool_write_file", {"path": "report.csv", "content": "date,total\n2026-01-01,10\n"}, "report"),
            ChatResponse(content="Prepared the report with normalized dates."),
        ])
        distiller = MockProvider([
            call("skill_view", {"name": "skill-creator"}, "creator"),
            call("skill_list", {"query": "report"}, "search"),
            call("tool_write_file", {"path": "draft/SKILL.md", "content":
                "---\nname: reporting\ndescription: Normalize dates before grouping report rows\nkind: workflow\n---\n"
                "Normalize dates before grouping. Verify totals against input rows."}, "draft"),
            call("skill_save", {"source_dir": "draft"}, "save"),
            ChatResponse(content="Saved reporting."),
        ])
        runner = dagent.Runner(workspace=workspace, runtime_directory="task-runtime", provider=main_provider, skill_roots=[],
            skill_distillation=dagent.SkillDistillationConfig(
                provider=distiller, save_root=workspace / "learned-skills"))
        try:
            result = await runner.run(dagent.ToolAgent(profile="conversation"), input="Prepare a report")
            source_usage = result.usage
            learned = await runner.wait_for_distillations()
            assert len(learned) == 1 and learned[0].status == "saved", learned
            assert result.usage == source_usage
            print(result.output_text)
            print("Independent distillation:", learned[0].status, learned[0].distillation_run_id)
            print("Source usage:", result.usage)
            print("Distillation usage:", learned[0].usage)
            print("Distillation runtime resources:", learned[0].runtime_directory)
            runner.add_skill_root(workspace / "learned-skills")
            reader = MockProvider([
                call("skill_view", {"name": "reporting"}, "reuse"),
                ChatResponse(content="I will normalize dates and verify totals."),
            ])
            followup = runner.derive(provider=reader, skill_distillation=None)
            try:
                reused = await followup.run(dagent.ToolAgent(profile="conversation", skills=["reporting"]),
                    input="Prepare another report")
                print(reused.output_text)
            finally:
                followup.close()
        finally:
            runner.close()


if __name__ == "__main__":
    asyncio.run(main())

"""Offline template selection, skill images, and opt-in skill.save.

Run: uv run python -m examples.skill_templates_and_save
"""

import asyncio
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PIL import Image

import dagent
from dagent.providers import ChatResponse, MockProvider, ToolCall


def call(name, arguments, call_id):
    return ChatResponse(tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments)])


async def main():
    with TemporaryDirectory(prefix="dagent-template-example-") as temporary:
        workspace = Path(temporary)
        draft = workspace / "draft"
        (draft / "templates").mkdir(parents=True)
        (draft / "assets").mkdir()
        (draft / "SKILL.md").write_text(
            "---\nname: project-report\ndescription: Reusable project report master\nkind: template\n"
            "formats: [docx]\nask_before_use: true\n---\nCopy templates/master.docx and replace the placeholders.\n")
        with ZipFile(draft / "templates/master.docx", "w") as archive:
            archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
            archive.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
            archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>{{project_name}}</w:t></w:r></w:p></w:body></w:document>')
        Image.new("RGB", (240, 120), "navy").save(draft / "assets/cover.png")
        # An installed master is visible; the workspace draft is the editable copy.
        store = dagent.SkillStore([], managed_root=workspace / "skills")
        store.save_directory(draft)
        provider = MockProvider([
            call("tool_ui_select", {"title": "Choose a report template", "options": [
                {"id": "project-report", "label": "Project report", "description": "Native Word master with a cover preview"}]}, "choose"),
            call("skill_view", {"name": "project-report", "file_path": "assets/cover.png"}, "preview"),
            call("skill_view", {"name": "skill-creator"}, "creator"),
            call("tool_write_file", {"path": "draft/references/lessons.md", "content": "Keep project names as placeholders in the reusable master."}, "lesson"),
            call("skill_save", {"source_dir": "draft", "overwrite": True}, "save"),
            ChatResponse(content="Updated project-report with the reusable lesson."),
        ])
        runner = dagent.Runner(workspace=workspace, provider=provider, skill_store=store,
                               skill_authoring=True, capabilities=dagent.ui_tools())
        tasks = []
        def on_request(request):
            tasks.append(asyncio.create_task(runner.respond_to_interaction(dagent.UserInteractionAnswer(
                interaction_id=request.interaction_id, run_id=request.run_id,
                invocation_id=request.invocation_id, value="project-report"))))
        try:
            result = await runner.run(dagent.ToolAgent(profile="conversation"), input="Choose and improve a report template",
                workspace_path=workspace, interactions=dagent.UserInteractionOptions(on_request=on_request))
            await asyncio.gather(*tasks)
            assert result.status == "completed"
            assert store.view("project-report", "references/lessons.md").content
            print(result.output_text)
        finally:
            runner.close()


if __name__ == "__main__":
    asyncio.run(main())

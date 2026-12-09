"""Skill package authoring and binary assets preserve the progressive read contract."""

import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from PIL import Image

import dagent
from dagent.capabilities import CapabilityCatalog
from dagent.capabilities.skills import SkillsCapabilityProvider
from dagent.harness_runtime.capability_executor import CapabilityExecutor, CapabilityExecutionContext
from dagent.providers import ChatResponse, MockProvider, ToolCall


def prepare(root, name="report", category=None):
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Reusable reporting\n" +
        (f"category: {category}\n" if category else "") +
        "kind: template\ntags: [office, report]\nformats: [docx]\n---\nUse a clean master.\n", encoding="utf-8")
    return root


def png():
    output = io.BytesIO()
    Image.new("RGB", (3, 2), "blue").save(output, format="PNG")
    return output.getvalue()


def office():
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<document/>")
    return output.getvalue()


def test_save_native_template_and_binary_reads(tmp_path):
    source = prepare(tmp_path / "draft")
    (source / "templates").mkdir()
    (source / "assets").mkdir()
    (source / "templates/master.docx").write_bytes(office())
    (source / "assets/cover.png").write_bytes(png())
    seen = []
    store = dagent.SkillStore([], managed_root=tmp_path / "managed", write_validator=seen.append)
    saved = store.save_directory(source)
    assert saved.skill.managed
    assert len(seen) == 3
    assert {item.file_path for item in seen} == {None, "templates/master.docx", "assets/cover.png"}
    binary = store.view("report", "templates/master.docx")
    assert binary.content_kind == "binary"
    assert binary.media_type.endswith("wordprocessingml.document")
    asset = store.read_bytes("report", "templates/master.docx")
    assert asset.data == (source / "templates/master.docx").read_bytes()
    assert asset.sha256 == hashlib.sha256(asset.data).hexdigest()
    image = store.view("report", "assets/cover.png")
    assert image.content_kind == "image" and image.image_size == (3, 2)
    assert saved.sha256 == hashlib.sha256(saved.path.read_bytes()).hexdigest()
    with pytest.raises(dagent.SkillStoreError):
        store.read_bytes("report", "templates/master.docx", max_bytes=1)


def test_shadow_only_exact_qualified_name(tmp_path):
    first = prepare(tmp_path / "readonly/a/report", category="a")
    prepare(tmp_path / "readonly/b/report", category="b")
    source = prepare(tmp_path / "draft", category="a")
    store = dagent.SkillStore([tmp_path / "readonly"], managed_root=tmp_path / "managed", shadow_managed=True)
    original = (first / "SKILL.md").read_bytes()
    store.save_directory(source, overwrite=True)
    assert [(item.qualified_name, item.managed) for item in store.list()] == [("a/report", True), ("b/report", False)]
    assert (first / "SKILL.md").read_bytes() == original
    with pytest.raises(dagent.SkillAmbiguousError):
        store.view("report")


@pytest.mark.parametrize("extra", ["unknown.txt", ".secret", "references/.secret"])
def test_invalid_directory_leaves_no_skill(tmp_path, extra):
    source = prepare(tmp_path / "draft")
    path = source / extra
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("secret")
    managed = tmp_path / "managed"
    with pytest.raises(dagent.SkillValidationError):
        dagent.SkillStore([], managed_root=managed).save_directory(source)
    assert not managed.exists()


def test_validator_applies_to_install_and_save_before_writes(tmp_path):
    def reject(context):
        raise dagent.SkillValidationError("Rejected by host")
    store = dagent.SkillStore([], managed_root=tmp_path / "managed", write_validator=reject)
    source = prepare(tmp_path / "draft")
    for action in (lambda: store.install("Body", name="report"), lambda: store.save_directory(source)):
        with pytest.raises(dagent.SkillValidationError, match="Rejected"):
            action()
        assert not store.managed_root.exists()


def test_concurrent_create_has_single_winner(tmp_path):
    source = prepare(tmp_path / "draft")
    def save(_):
        store = dagent.SkillStore([], managed_root=tmp_path / "managed")
        try:
            return store.save_directory(source).name
        except dagent.SkillStoreError:
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(save, range(4)))
    assert results.count("report") == 1
    assert list((tmp_path / "managed/report").iterdir()) == [tmp_path / "managed/report/SKILL.md"]


@pytest.mark.parametrize("variant", ["symlink", "runtime", "outside", "ancestor"])
@pytest.mark.asyncio
async def test_save_workspace_checks(tmp_path, variant):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = prepare(tmp_path / "outside")
    if variant == "symlink":
        (workspace / "link").symlink_to(source, target_is_directory=True)
        candidate = "link"
    elif variant == "runtime":
        prepare(workspace / ".runtime/skill")
        candidate = ".runtime/skill"
    elif variant == "ancestor":
        (workspace / "SKILL.md").write_text("---\nname: root\n---\nBody")
        (workspace / ".runtime").mkdir()
        candidate = "."
    else:
        candidate = str(source)
    binding = dagent.skill_authoring_tools(save_root=tmp_path / "managed")[0]
    result = binding.handler(dagent.CapabilityInvocation(capability_id="skill.save", kind="skill",
        arguments={"source_dir": candidate}, boundary=dagent.Boundary(allowed_paths=[str(tmp_path)])),
        context=CapabilityExecutionContext(task_id="task", workspace_path=workspace, runtime_directory=".runtime"))
    assert result.status == "failed"
    assert not (tmp_path / "managed/report").exists()


def test_authoring_is_opt_in_and_derive_preserves_configuration(tmp_path):
    base = dagent.Runner(workspace=tmp_path, provider=MockProvider([]), skill_roots=[])
    assert "skill.save" not in {item.id for item in base.capabilities}
    author = base.derive(managed_skill_root=tmp_path / "managed", skill_authoring=True)
    assert "skill.save" in {item.id for item in author.capabilities}
    assert "skill-creator" in {entry.name for entry in author._skill_provider.store.list()}
    assert author.skill_store.list() == []
    disabled = author.derive(skill_authoring=False)
    assert disabled._skill_provider.store.list() == []
    assert "skill.save" not in {item.id for item in disabled.capabilities}
    for runner in (base, author, disabled):
        runner.close()


def test_factory_inherits_as_local_skill_binding(tmp_path):
    binding = dagent.skill_authoring_tools(save_root=tmp_path / "saved")[0]
    runner = dagent.Runner(workspace=tmp_path, provider=MockProvider([]), capabilities=[binding], skill_roots=[])
    derived = runner.derive(inherit_local_tools=True)
    assert derived.get_capability("skill.save") is not None
    with pytest.raises(ValueError, match="skill capability"):
        dagent.Dag("graph").add_node(dagent.Node("save", target=binding))
    runner.close()
    derived.close()


@pytest.mark.asyncio
async def test_search_scope_limits_and_image_tool(tmp_path):
    source = prepare(tmp_path / "skills/report")
    (source / "assets").mkdir()
    (source / "assets/cover.png").write_bytes(png())
    store = dagent.SkillStore([tmp_path / "skills"])
    catalog = CapabilityCatalog()
    SkillsCapabilityProvider(store=store).register_into(catalog)
    executor = CapabilityExecutor(catalog)
    request = lambda arguments: dagent.CapabilityInvocation(capability_id="skill.list", kind="skill", arguments=arguments)
    found = await executor.execute(request({"query": "office", "kind": "template", "tags": ["report"], "limit": 1}))
    assert found.value["count"] == 1
    hidden = await executor.execute(request({"query": "office"}), context=CapabilityExecutionContext(task_id="none", skills=()))
    assert hidden.value["skills"] == []
    for limit in (True, 0, -1):
        assert (await executor.execute(request({"limit": limit}))).status == "failed"
    image = await executor.execute(dagent.CapabilityInvocation(capability_id="skill.view", kind="skill",
        arguments={"name": "report", "file_path": "assets/cover.png"}))
    assert image.status == "completed" and len(image.images) == 1
    assert image.value["width"] == 3


def test_large_utf8_text_and_multibyte_probe(tmp_path):
    source = prepare(tmp_path / "skills/report")
    (source / "references").mkdir()
    data = "a" * 8191 + "中文" + "a" * 1024 * 1024
    (source / "references/large.md").write_text(data)
    # Existing unconfigured stores retain their released text reading behavior.
    assert dagent.SkillStore([tmp_path / "skills"]).view("report", "references/large.md").content == data
    store = dagent.SkillStore([tmp_path / "skills"], limits=dagent.SkillStorageLimits())
    with pytest.raises(dagent.SkillStoreError, match="too large"):
        store.view("report", "references/large.md")


@pytest.mark.parametrize("quota", ["max_text_file_bytes", "max_skill_total_bytes"])
def test_markdown_install_validates_normalized_bytes_before_writing(tmp_path, quota):
    store = dagent.SkillStore([], managed_root=tmp_path / "managed",
        limits=dagent.SkillStorageLimits(**{quota: 100}))
    with pytest.raises(dagent.SkillValidationError, match="storage limits"):
        store.install("中" * 30, name="report")
    assert not (store.managed_root / "report").exists()
    assert not store.exists("report")
    assert store.install("Short", name="report").content == "Short"


def test_zip_aggregate_quota_requires_explicit_limits(tmp_path):
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("SKILL.md", "---\nname: large\n---\nBody.")
        for index in range(51):
            archive.writestr(f"references/{index}.txt", b"a" * (1024 * 1024))
    package = output.getvalue()
    store = dagent.SkillStore([], managed_root=tmp_path / "default")
    assert store.install(package, filename="large.zip").name == "large"
    limited = dagent.SkillStore([], managed_root=tmp_path / "limited", limits=dagent.SkillStorageLimits())
    with pytest.raises(dagent.SkillValidationError, match="total byte limit"):
        limited.install(package, filename="large.zip")
    assert not (limited.managed_root / "large").exists()


@pytest.mark.parametrize("name,category", [(".hidden", None), ("report", ".category"),
    (".hidden", ".category"), (".skill-save-hidden", ".skill-save-category")])
def test_dot_prefixed_installed_skills_remain_discoverable(tmp_path, name, category):
    store = dagent.SkillStore([], managed_root=tmp_path / "managed")
    qualified = f"{category}/{name}" if category else name
    store.install("Body", name=name, category=category)
    assert store.exists(qualified)
    assert store.view(qualified).content == "Body"
    store.delete(qualified)
    assert not store.exists(qualified)


def test_skill_discovery_ignores_internal_staging_directories(tmp_path):
    prepare(tmp_path / ".skill-save-pending/skill", name="staged")
    (tmp_path / ".skill-save-pending/.dagent-staging").touch()
    prepare(tmp_path / ".visible/report")
    assert [entry.qualified_name for entry in dagent.SkillStore([tmp_path]).list()] == [".visible/report"]


@pytest.mark.asyncio
async def test_skill_image_survives_review_resume_after_source_change(tmp_path):
    source = prepare(tmp_path / "skills/report")
    (source / "assets").mkdir()
    image_path = source / "assets/cover.png"
    image_path.write_bytes(png())
    @dagent.tool(risk="high")
    def finish() -> str:
        return "done"
    provider = MockProvider([
        ChatResponse(tool_calls=[ToolCall(id="image", name="skill_view", arguments={"name": "report", "file_path": "assets/cover.png"})]),
        ChatResponse(tool_calls=[ToolCall(id="finish", name="tool_finish", arguments={})]),
        ChatResponse(content="Completed with the original preview"),
    ])
    runner = dagent.Runner(workspace=tmp_path, provider=provider, skill_roots=[tmp_path / "skills"], capabilities=[finish])
    paused = await runner.run(dagent.ToolAgent(profile="conversation", review="careful"), input="Use preview and finish")
    assert paused.status == "awaiting_review"
    checkpoint = dagent.RunCheckpoint.model_validate_json(paused.checkpoint.model_dump_json())
    image_path.unlink()
    resumed = await runner.resume(paused.review.approve(), checkpoint=checkpoint)
    assert resumed.status == "completed"
    assert any(isinstance(item, dagent.ToolResultMessage) and item.images for item in resumed.conversation.items)
    runner.close()


def test_custom_store_identity_fallback_and_derive(tmp_path):
    local = dagent.SkillStore([], managed_root=tmp_path / "skills")
    class Store:
        def list(self): return local.list()
        def view(self, name, file_path=None): return local.view(name, file_path)
        def read_bytes(self, name, file_path, *, max_bytes=None): return local.read_bytes(name, file_path, max_bytes=max_bytes)
        def exists(self, name): return local.exists(name)
        def install(self, *args, **kwargs): return local.install(*args, **kwargs)
        def delete(self, name): return local.delete(name)
        def save_directory(self, *args, **kwargs): return local.save_directory(*args, **kwargs)
    custom = Store()
    runner = dagent.Runner(workspace=tmp_path, provider=MockProvider([]), skill_store=custom, skill_authoring=True)
    assert runner.skill_store is custom
    assert [entry.name for entry in runner._skill_provider.store.list()] == ["skill-creator"]
    derived = runner.derive()
    assert derived.skill_store is custom
    with pytest.raises(dagent.SkillStoreError, match="local"):
        runner.add_skill_root(tmp_path)
    local.install("Custom creator", name="skill-creator", category="authoring")
    assert [entry.qualified_name for entry in derived._skill_provider.store.list()] == ["authoring/skill-creator"]
    assert derived._resolve_skill_ids(("skill-creator",)) == ("authoring/skill-creator",)
    derived.close()
    runner.close()


@pytest.mark.parametrize("explicit_store", [False, True])
def test_derive_preserves_skill_store_subclass(tmp_path, explicit_store):
    prepare(tmp_path / "skills/first", name="first")
    prepare(tmp_path / "skills/second", name="second")
    class Store(dagent.SkillStore):
        def search(self, **arguments):
            return list(reversed(self.list()))
    custom = Store([tmp_path / "skills"])
    runner = dagent.Runner(workspace=tmp_path, provider=MockProvider([]),
        **({"skill_roots": []} if explicit_store else {"skill_store": custom}))
    derived = runner.derive(**({"skill_store": custom} if explicit_store else {}))
    try:
        assert derived.skill_store is custom
        assert [entry.name for entry in derived.skill_store.search()] == ["second", "first"]
    finally:
        derived.close()
        runner.close()


@pytest.mark.asyncio
async def test_custom_search_ranking_respects_scope_before_limit(tmp_path):
    prepare(tmp_path / "skills/first", name="first")
    prepare(tmp_path / "skills/second", name="second")
    class Store(dagent.SkillStore):
        def search(self, **arguments):
            assert arguments["limit"] is None
            return list(reversed(self.list()))
    store = Store([tmp_path / "skills"])
    catalog = CapabilityCatalog()
    SkillsCapabilityProvider(store=store).register_into(catalog)
    result = await CapabilityExecutor(catalog).execute(dagent.CapabilityInvocation(
        capability_id="skill.list", kind="skill", arguments={"limit": 1}),
        context=CapabilityExecutionContext(task_id="task", skills=("first",)))
    assert [entry["name"] for entry in result.value["skills"]] == ["first"]

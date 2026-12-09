# Skill authoring and background distillation

These APIs are available in the next release after 0.11.7. Skill authoring and
background distillation are disabled by default. They use the existing file
and skill tools; they add no Enterprise service dependency.

## Let an agent save prepared skills

```python
runner = dagent.Runner(
    provider=provider,
    workspace="workspace",
    skill_roots=["published-skills"],
    managed_skill_root="learned-skills",
    skill_authoring=True,
)
```

This registers `skill.save` and makes the bundled `skill-creator` instructions
available. An agent prepares a workspace directory using the normal file tools,
then calls `skill_save(source_dir="draft", overwrite=False)`. Read the creator
skill first. Existing capability and skill scopes still apply. A host-provided
`skill-creator` takes precedence over the bundled version. With
`skills=[]`, no skill instructions are visible.

A prepared skill contains `SKILL.md` and optional `references/`, `templates/`,
`assets/` and `scripts/` directories. Save reusable knowledge and lessons in
references, process instructions in SKILL.md, native `.docx`/`.pptx`/`.xlsx`
masters in templates, and preview images in assets. Use clean masters with
placeholders and documented usage/verification steps. `kind`, `tags`, `formats`
and `ask_before_use` are optional frontmatter routing metadata.

`skill.save` validates the directory and writes to managed storage. Its default
risk is `high`; existing review settings control tool review. The source must
be inside the active workspace and outside runtime storage. The SDK validates
linked paths, symlinks, sizes, text, images and template archive limits.
`SkillStorageLimits` configures storage quotas. A `SkillWriteValidator` receives
a `SkillWriteContext` for every file, for both installs and directory saves;
raise `SkillValidationError` to reject content before installation.
Explicit limits also apply to normalized Markdown installs before any skill is
committed. Existing ZIP installation limits remain the default; the additional
aggregate quota requires an explicit `SkillStorageLimits`.

`overwrite=True` replaces a managed skill. `skill_shadow_managed=True` also lets
a managed update shadow the exact same qualified name in read-only roots.
Original read-only files remain on disk. Managed skills are discoverable after
save; this setting can make a revision effective immediately.

To save independently of the active library, register
`skill_authoring_tools(save_root="candidate-skills")` through `capabilities`.
That target is not added to the Runner's reading roots. Add a root explicitly
when those skills should become available.

## Run automatic distillation after a task

```python
runner = dagent.Runner(
    provider=provider,
    workspace="workspace",
    skill_roots=["published-skills"],
    skill_distillation=dagent.SkillDistillationConfig(
        save_root="candidate-skills",
        max_steps=16,
        timeout_seconds=120,
    ),
)
result = await runner.run(dagent.ToolAgent(profile="conversation"), input=task)
learned = await runner.wait_for_distillations()
```

Automatic distillation starts after a root task completes successfully. Review
pauses, active tool execution, child agents and interrupted streams do not start
it. Persistent streams schedule only after the terminal change batch is
successfully acknowledged. A run is selected at most once by that Runner's
bounded recent-run index.

Candidate selection uses ordinary code and makes no model calls. Defaults look
for user steering, reviewer feedback, tool failure followed by task completion,
and validation retries. Model and tool call counts do not trigger distillation.
Writing a file alone does not
trigger distillation. `SkillDistillationPolicy` controls these signals;
`signal_filter` can decline an assessed candidate. The distiller then checks
reusable value, evidence and novelty, searches skills, and either updates a
skill, creates one, or finishes without saving. Distillation itself consumes
model and tool calls.

The distiller is a trusted task with its own ID, conversation, trace, usage,
workspace, step/timeout budget and cancellation control. It starts in a fresh
execution context. Its requests, tools, callbacks and results belong to that
task; the source task's completed conversation, publisher, result and usage
remain unchanged. The same internal executor serves explicit and automatic
calls. Source workspaces are read as they exist when the distiller uses them.
The configured skills and existing SDK tool boundaries determine access.
Source-file imports use each source run's frozen `plan.runtime_directory` to
exclude its internal records. Keep that plan when transferring source results;
results without a plan can still be distilled from their recorded evidence.

Draft directories are temporary. Images and externalized tool outputs remain
under the owning Runner's configured runtime storage after distillation and
`close()`. Executed results include `workspace_path` and `runtime_directory` for
resolving their references with `runner.resolve_runtime_path(...)`; the workspace
path identifies the discarded draft's resource namespace. Hosts own archival
and cleanup of these runtime resources.

Default concurrency is one, with sixteen pending tasks. Excess work is skipped
with a warning. `wait_for_distillations(timeout=...)` waits for a snapshot of
scheduled tasks and drains bounded completed results; a timeout leaves work
running. This is an in-process background facility. Await it before closing a
short-lived Runner or exiting a script. `close()` cancels tracked work.
`derive()` inherits configuration with independent task state;
`derive(skill_distillation=None)` disables it.
Custom skill stores, including `SkillStore` subclasses, retain their identity
and overridden behavior through `derive()`.

An explicit writable target is required: `save_root`, a mutable `store`, or an
explicitly configured Runner managed store. Distillation does not implicitly
write to the global default skills directory. `provider` can select a separate
model. `profile="skill_distiller"` uses the bundled single-file profile and
supports the normal `profile_root` override.

The default tool set includes file tools, skill discovery/save, and private
helpers for copying an existing skill or importing a source file. These helpers
preserve native binary assets even with `allow_shell=False`. Set
`allow_source_workspace_read=False` to omit source-file import;
`allow_shell=True` enables the existing shell tool.

## Distill explicitly or delegate to a host queue

```python
assessment = dagent.evaluate_distillation_signals(result, feedback="Verified correction")
learned = await runner.distill_skills(
    result,
    feedback="Verified correction",
    save_root="candidate-skills",
)
# Batch runs to consolidate reusable knowledge across tasks.
learned_batch = await runner.distill_skills([first_result, second_result], save_root="candidate-skills")
```

Pass `force=True` to run without the signal gate. By default failed runs and runs
that already saved a skill are excluded. `feedback` and `extra_evidence` do not
bypass eligibility. Explicit calls return an independent
`SkillDistillationResult`: status (`skipped`, `no_action`, `saved`, `failed`,
`cancelled`), source run IDs, distillation run ID, usage, conversation, trace and
actual `DistilledSkillRecord` entries. Records contain `created`/`updated` and
the saved view. `on_finished` receives the result; callback errors are logged
separately from source execution.

For a host-managed queue, pass `SkillDistillationConfig(dispatch=enqueue)`.
The callback receives `SkillDistillationTrigger`; the SDK assesses and dispatches
without starting a distillation model. Synchronous callbacks run in a worker
thread; asynchronous callbacks are awaited in the independent task context.
Queue mode cannot be combined with local execution options. The host owns
queue persistence, scheduling, approval and publication. A worker can call the
same explicit SDK distillation method.

Run the offline examples:

```bash
uv run python -m examples.skill_templates_and_save
uv run python -m examples.skill_auto_distillation
```

# Skills

Skills are readable instructional assets discovered through skill roots and
managed installs. They are not executable capabilities by themselves. Agents
expose readable skills through the built-in `skill.list` and `skill.view`
capabilities.

## Skill Roots

Add skill roots at runner construction or runtime:

```python
runner = dagent.Runner(
    provider=provider,
    workspace="agent-workspace",
    runtime_directory=".runtime",
    skill_roots=["team-skills"],
)

runner.add_skill_root("more-skills")
```

Agents can restrict which concrete skills are visible:

```python
agent = dagent.ToolAgent(
    profile="conversation",
    capabilities=["tool.search", "skill.list", "skill.view"],
    skills=["writing/terse"],
)
```

Use `skills=None` to allow all configured skills, `skills=[]` to allow no
skills, and `skills=[...]` to expose only named skills. This restricts the
skill catalog and readable content; it does not select tools.

`skill.list` and `skill.view` follow the same capability selection and enabled
state as other built-in tools. `capabilities=None` includes all enabled built-ins,
even with an empty skill catalog. An explicit `capabilities=[...]` includes only
those tools, so include each skill accessor you need. `capabilities=[]` exposes
no tools. With `skills=[]`, a selected `skill.list` returns an empty catalog and
`skill.view` rejects access to every skill.

## Prompt Discovery And Loading

Tool-loop agents receive a deterministic `Available Skills` system-prompt
index for their resolved skill scope. The index contains qualified names and,
within its prompt budget, complete descriptions. It does not preload
`SKILL.md` bodies. When the user explicitly requests a listed skill or the task
clearly matches its description, the agent is instructed to call `skill.view`
before acting and follow the returned instructions.

Each index line is a compact JSON array. A complete entry is
`[qualified_name, description]`; a one-item array is a name-only fallback.
This keeps JSON escaping while avoiding repeated object field names.

The description-rich portion of the index has an 8,000-character budget. Once
the next complete description would cross that boundary, subsequent entries
use names only, with a separate 2,000-character budget. Descriptions and names
are never partially truncated. If both budgets are exhausted, the prompt
reports the omitted count and the agent can call `skill.list` for the complete
catalog.

Entries are sorted by qualified name and contain no timestamps or task-based
ranking. Within one conversation, an unchanged skill scope and unchanged skill
metadata therefore produce the same system prompt, preserving provider prompt
cache eligibility. Top-level `ToolAgent` runs, AutoAgent's tool branch, and
registered or inline tool subagents receive the index. The dynamic DAG planner
does not receive this business-skill index; skill-bound subagents receive their
own configured index when invoked.

## Managed Installs

`Runner` exposes the `SkillStore` powering skill discovery and installation:

```python
installed = runner.skill_store.install(
    "Keep every answer to one compact sentence.",
    name="terse",
    description="Compact response style.",
    category="writing",
)

print(installed.skill.qualified_name)
print(runner.skill_store.view("writing/terse").content)
```

You can also construct a store directly:

```python
store = dagent.SkillStore(
    roots=["team-skills"],
    managed_root=".dagent/skills",
)
```

ZIP packages are installed through the same API:

```python
from pathlib import Path

installed = store.install(Path("terse.zip").read_bytes(), filename="terse.zip")
```

`SKILL.md` may be at the archive root or inside a chain of enclosing directories,
such as `export/terse/SKILL.md`. Each enclosing level must contain only the next
directory; sibling files or multiple skill directories are rejected rather than
silently discarded or selected. Installation removes these wrappers and preserves
all files relative to the skill's `SKILL.md`. Package metadata comes from its
frontmatter; name, description, and category overrides apply only to Markdown
installs. Unsafe paths, symlinks, duplicate paths, and package size/file limits
remain checked before extraction.

ZIP uploads are limited to 10 MiB, 256 files, and 1 MiB per file. Every archive
path may contain at most 10 directories, including enclosing wrappers and
directories inside the skill. The filename does not count as a directory;
`export/terse/scripts/run.py` has a depth of 3. Explicit directory entries obey
the same depth limit. Depth is checked before removing wrappers or extracting
files; deeper packages raise `SkillStoreError` (HTTP 400 through the local API).
Repackage deeper archives with fewer wrappers or a flatter internal layout.

## Skill Files

Skills can link files under checked relative paths such as:

- `references/`
- `templates/`
- `assets/`
- `scripts/`

Read linked files through `view(..., file_path=...)`:

```python
view = runner.skill_store.view(
    "writing/terse",
    file_path="scripts/example.py",
)
print(view.content)
```

Path traversal and dot-segment escapes are rejected.

## Example

Run the offline runtime registration and skills example:

```bash
uv run python -m examples.runtime_registration_and_skills
```

See [Capabilities](capabilities.md) for the built-in skill accessor capability
ids, and [Runner and Configuration](runner-and-configuration.md) for skill root
configuration.

## Search, images and native templates

In the next release after 0.11.7, `skill.list` accepts optional `query`, `kind`,
`tags` (all required) and positive `limit` filters, in addition to `category`.
Filters apply within the agent's visible skills. Omitting filters preserves the
full listing. Optional search routing metadata lives in frontmatter.

`SkillView.as_payload()` includes `content_kind` (`text`, `image`, `binary`),
byte length, SHA-256 and media type when available. For SKILL.md the length and
digest describe original bytes including frontmatter; `content` remains the body.
Native office files return metadata instead of UTF-8 decode errors. Raster
images viewed through `skill.view` enter the existing image admission, storage,
compaction and checkpoint pipeline. `SkillStore.read_bytes()` provides bounded
binary access; `SkillStorageLimits` can set explicit read and write limits.
Stores without explicit limits retain existing large-text reads and default
root discovery. `SkillStoreProtocol` supports custom stores;
`MutableSkillStoreProtocol` adds install, delete and directory save.

See [Skill authoring and background distillation](skill-distillation.md) for
opt-in `skill.save`, office template organization, authoring validators,
independent background runs and host queue delegation.

Custom stores can optionally implement
`search(*, query=None, kind=None, tags=None, limit=None, category=None)` returning
ranked `SkillEntry` objects. The accessor restricts returned entries to the
visible catalog before applying the requested limit. Without that extension,
the SDK uses deterministic local matching.

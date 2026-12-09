---
name: skill-creator
description: Create or improve reusable skills from verified methods, corrections, workflows, lessons and document templates.
kind: authoring
---
# Create and improve skills

First decide whether there is a reusable method, workflow, design rule or lesson.
One-off business facts do not need a skill. If nothing useful is new, finish
without saving. Preserve the conditions and evidence supporting each lesson;
a completed tool call alone does not prove that the intended task succeeded.

1. Search with `skill_list` before creating a skill. Read relevant instructions
   with `skill_view`. Prefer improving an existing skill when it covers the task.
2. Read existing linked files before changing them. Copy the whole skill into a
   workspace draft directory, preserve unrelated content and native templates,
   and consolidate repeated lessons in `references/lessons.md`.
3. Keep `SKILL.md` concise and task-oriented. YAML frontmatter contains `name`
   and `description`, and optionally `category`, `kind`, `tags`, `formats` and
   `ask_before_use`. Use one name/category path segment each. Descriptions should
   explain when the skill is useful. `ask_before_use: true` requests a choice
   before applying a template when user interaction is available.
4. Put supporting knowledge in `references/`, reusable native files in
   `templates/`, preview images in `assets/`, and inspected executable helpers in
   `scripts/`. Keep all paths relative to the skill directory. Exclude hidden
   files, symlinks and unrelated top-level files.
5. For office templates, keep the native `.docx`, `.pptx` or `.xlsx` master in
   `templates/`. Prepare a clean reusable copy: remove customer names, amounts,
   personal information, author properties, tracked changes and comments.
   Include a cover preview and `assets/contact_sheet.png` when useful, and put
   visual/layout guidance in `references/design_system.md`. Keep instructions
   independent of a particular document generation engine.
6. Check files and preview images with the available tools. Use `skill_save` on
   the prepared draft directory; use `overwrite=true` to revise an existing
   skill. Correct validation failures and retry within the task's budget.
7. Report the actual save result. If no save succeeded, do not claim that a
   skill was created or updated.

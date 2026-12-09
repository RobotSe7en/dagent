# 技能编写与后台沉淀

这些接口将随 0.11.7 之后的下一版本提供。技能编写和后台沉淀默认关闭，复用 SDK
已有文件工具和技能工具，不依赖企业宿主服务。

## 允许 Agent 保存准备好的技能

```python
runner = dagent.Runner(
    provider=provider,
    workspace="workspace",
    skill_roots=["published-skills"],
    managed_skill_root="learned-skills",
    skill_authoring=True,
)
```

开启后注册 `skill.save`，并提供内置 `skill-creator` 元技能。Agent 先阅读元技能，
使用已有文件工具在工作区准备目录，再调用 `skill_save(source_dir="draft", overwrite=False)`。
能力和技能的可见范围继续生效；宿主提供的同名 creator 优先于内置版本。
`skills=[]` 时不提供任何技能指令。

技能由 `SKILL.md` 和可选的 `references/`、`templates/`、`assets/`、`scripts/`
目录组成。知识和经验写入 references，操作流程写入 SKILL.md，原生
`.docx`/`.pptx`/`.xlsx` 母版放入 templates，预览图放入 assets。母版使用干净的
占位内容，并写明使用步骤和验证方法。frontmatter 可添加 `kind`、`tags`、`formats`
及 `ask_before_use` 路由元数据。

`skill.save` 校验目录并保存到托管存储，默认风险级别为 `high`，工具审核仍由现有
review 设置决定。源目录位于当前工作区内，并避开运行时存储。SDK 校验关联路径、
符号链接、体积、文本、图片和模板压缩包。`SkillStorageLimits` 配置存储限额。
`SkillWriteValidator` 在 install 和 save 时逐文件接收 `SkillWriteContext`；
抛出 `SkillValidationError` 可在写入前拒绝内容。
显式限额也会在 Markdown 安装写入前检查规范化后的字节大小。ZIP 安装保留既有默认
限制，新增的总大小限额仅在显式配置 `SkillStorageLimits` 时生效。

`overwrite=True` 替换已有托管技能。`skill_shadow_managed=True` 还允许托管版本
覆盖只读 roots 中 qualified name 完全一致的技能；原文件保留，托管版本进入读取集合。
这类装配可以使修订立即生效。

需要独立保存目标时，通过 `capabilities` 注册
`skill_authoring_tools(save_root="candidate-skills")`。它不会把目标目录加入
Runner 的读取 roots；需要使用这些技能时再显式添加 root。

## 主任务完成后自动沉淀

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

自动沉淀在根任务成功完成后启动；执行中、审核暂停、子 Agent 和中途停止的流均不触发。
持久化流在最终变更批次成功确认之后调度。每个 Runner 使用有界的近期任务索引去重。

初筛由普通代码执行，不调用模型。默认信号包括用户中途纠正、审核反馈、工具失败后
任务完成和结果校验重试。模型调用和工具调用次数不作为触发条件。
单纯写文件默认不触发。`SkillDistillationPolicy` 配置信号，`signal_filter` 可拒绝候选。
沉淀 Agent 再判断可复用价值、证据和新增信息，检索已有技能，决定更新、新建或无需保存。
真正的沉淀过程会产生独立的模型调用和工具调用。

沉淀作为可信的独立任务，拥有自己的任务 ID、会话、trace、调用统计、工作目录、
步数与超时预算、取消控制，并在全新执行上下文中启动。请求、工具调用、回调和结果
均归属沉淀任务；主任务已完成的会话、publisher、返回值和统计保持原样。
显式调用和自动触发共用同一执行器。来源工作区按沉淀执行时的当前内容读取，
访问范围由配置的技能库及 SDK 既有工具边界决定。
来源文件导入按各原任务冻结的 `plan.runtime_directory` 排除内部运行记录。传递来源结果
时应保留该 plan；没有 plan 的结果仍可依据已有记录沉淀。

草稿目录为临时目录。图片和外置工具输出保留在所属 Runner 配置的运行存储中，沉淀结束和
`close()` 均不会删除它们。执行过的沉淀结果提供 `workspace_path`、`runtime_directory`，
供宿主通过 `runner.resolve_runtime_path(...)` 解析引用；工作区路径用于标识已清理草稿的
资源命名空间。运行资源的归档和清理由宿主负责。

默认并发数为一，最多等待十六项，超出时跳过并记录 warning。
`wait_for_distillations(timeout=...)` 等待调用时已有任务并返回有界结果缓冲；
超时后任务继续执行。这是进程内后台能力，短脚本退出或关闭 Runner 前应等待完成。
`close()` 取消跟踪中的工作。`derive()` 继承配置，但后台任务状态独立；
`derive(skill_distillation=None)` 显式关闭。
自定义技能存储（包括 `SkillStore` 子类）在 `derive()` 后保留原实例及其自定义行为。

必须提供明确写入目标：`save_root`、可变 `store`，或 Runner 显式配置的托管库。
SDK 不会隐式向全局默认技能目录写入。`provider` 可选择单独模型，
`profile="skill_distiller"` 使用内置单文件 profile，支持现有 `profile_root` 覆盖。

默认工具集包含文件工具、技能检索和保存，以及复制已有技能、导入来源文件的私有辅助工具。
`allow_shell=False` 时也能保留原生二进制模板。`allow_source_workspace_read=False`
关闭来源文件导入；`allow_shell=True` 启用已有 shell 工具。

## 显式沉淀与宿主队列

```python
assessment = dagent.evaluate_distillation_signals(result, feedback="已验证的纠正")
learned = await runner.distill_skills(
    result,
    feedback="已验证的纠正",
    save_root="candidate-skills",
)
learned_batch = await runner.distill_skills([first_result, second_result], save_root="candidate-skills")
```

`force=True` 跳过信号门控。默认排除失败任务和已保存技能的任务；`feedback` 和
`extra_evidence` 不绕过资格筛选。显式调用返回独立的 `SkillDistillationResult`，
包括状态（`skipped`、`no_action`、`saved`、`failed`、`cancelled`）、来源任务 ID、
沉淀任务 ID、统计、会话、trace 和实际 `DistilledSkillRecord` 保存记录。
保存记录包含 `created`/`updated` 与保存后的 view。`on_finished` 接收结果，
回调错误单独记录，不影响来源任务。

宿主管理队列时传入 `SkillDistillationConfig(dispatch=enqueue)`。回调接收
`SkillDistillationTrigger`；SDK 只初筛和委派，不启动沉淀模型。同步回调在独立任务的
工作线程执行，异步回调在独立任务上下文等待。队列模式与本地执行选项互斥。
队列持久化、调度、审核与发布由宿主负责，worker 可调用同一个显式 SDK 接口。

运行离线示例：

```bash
uv run python -m examples.skill_templates_and_save
uv run python -m examples.skill_auto_distillation
```

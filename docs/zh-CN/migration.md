# 迁移说明

达智已经发布公开 SDK contracts。本页记录升级时可能需要用户采取行动的面向用户变化。

## 当前发布线

当前包版本为 `0.11.8`。

## 0.11.8

使用 `pip install --upgrade 'dagent-ai==0.11.8'` 从 0.11.7 升级。

- `skill.list` 新增可选过滤参数，`tool.ui_select` 选项新增可选说明，能力定义随之变化。
  升级前用旧 SDK 完成包含任一能力的待审核任务，或在升级后重新运行这些暂停任务。
  已完成的历史会话继续可用。
- `SkillView.as_payload()` 增加内容类型及资源元数据。二进制关联文件返回元数据，原先
  捕获 `UnicodeDecodeError` 的调用方应改用 `content_kind` 判断；文本内容仍可读取。
- 编写工具、creator 元技能和自动沉淀均显式开启，沉淀要求明确可写目标。默认技能工具
  仍为 `skill.list`、`skill.view`；后台状态与来源任务分开，复用已有持久化运行 schema。
- 保留既有默认 roots 和未配置限额时的大文本读取行为；显式 `SkillStorageLimits`
  在安装写入前按配置执行限额。新增 ZIP 总量限制显式开启；点开头的技能继续可发现。
- 沉淀结果的附件保留在 Runner 运行存储中，草稿清理不会删除附件。通过结果的
  `workspace_path`、`runtime_directory` 解析引用；传递来源结果以导入文件时需保留 plan。

启用前参见[使用指南](skill-distillation.md)和离线示例。


## 0.11.7

使用 `pip install --upgrade 'dagent-ai==0.11.7'` 从 0.11.6 升级。
公开签名、配置形状和持久化 schema 保持不变。

structured output 能力声明不再作为发送请求的门槛，无需修改配置。`auto` 模式不再因
缺少该声明而从 Responses 改选 Chat；服务需要 Chat 时，请显式设置
`protocol="chat_completions"`。请求的格式仍会发送，服务端错误直接返回，不换协议重试。
其他能力检查继续执行。

## 0.11.6

新版本发布后固定使用不可变 SDK 构建 `dagent-ai==0.11.6`，同步升级 Runtime 环境或
wheel 与 lockfile。只改控制面依赖不会升级已部署 Runtime；SDK 不需要 Enterprise 专属依赖。

本版本调整图片行为与格式。纯文本公开契约、普通文件、capability 授权与 MCP 图片
显式启用方式不变。视觉输入使用方需要：

- 删除 `ImageInputPolicy.estimated_tokens_per_image`。通过 `request_defaults` 或
  `Provider.image_policy.request` 设置请求尺寸，通过 `ImageModelPolicy.token_rule`
  配置已知模型规则。未知模型使用版本化尺寸估算，完整精确计数仍优先。
- 接受自动归一化与请求派生。`ImageReference` 根字段描述归一化图片，`source`
  保留原始快照。实际入模证据与历史预览使用 `ModelCallMetadata.request_images`，
  持久化它引用的派生图片与清单资源。
- 支持 Conversation V6、RunState V7、Plan/Checkpoint V10、视觉 batch V3、视觉压缩
  归档 V2；纯文本仍为 V4/V6/V9/V2/V1。V3 新增 `observations[].type="model_call"`，
  含 prepared/started/终止状态，发送前与资源一起完成持久化 ACK。
- 恢复资源后，通过普通 Runner 续接 API 传入既有 V5 会话即可原 ID 导入，旧不可变
  历史不被覆盖。保留 `cache_aware`，无需新建会话；首次转换前缀报告
  `image_pipeline_upgrade`，可能产生一次缓存未命中。
- **旧视觉 review checkpoint** 先在 0.11.5 完成待审核运行再升级；0.11.6 会抛出
  `ImageCheckpointUpgradeRequired`。普通旧视觉会话可以继续，新视觉 checkpoint 冻结图片策略。
- 自定义 Provider 实现视觉 prepared 发送并保留冻结 payload、预算与图片证据。
  未经运行侧准备的底层原始图片调用不再支持。

先升级读取端和持久化消费端，再启用新 Runtime；旧 SDK 不能读取新视觉记录。
需要回退时保留旧环境和旧不可变历史，在旧环境完成旧待处理运行；新视觉记录必须使用
新 SDK。参见[图片处理与预算](image-processing-and-budgets.md)与
[可运行示例](../../examples/image_processing.py)。

## 0.11.5

使用 `pip install --upgrade 'dagent-ai==0.11.5'` 从 0.11.4 升级。

图片读取成为默认内置工具。这会改变 `capabilities=None` 的 Agent 发送给模型的
默认工具列表，并直接删除公开方法 `Runner.add_image_tools()`，不保留弃用过渡期。

从 0.11.4 升级时：

- 删除所有 `runner.add_image_tools()` 调用。每个 Runner 都会注册 `tool.read_image`，
  包括用于恢复 checkpoint 的新 Runner。
- 重命名使用 `tool.read_image` 的自定义工具；该 id 现在由默认内置工具占用。
- 保留已有的显式 capability 列表；只有包含 `"tool.read_image"` 的列表会开放图片读取。
  如果原先使用默认范围且需要排除图片读取，请显式列出应用所需的 capabilities，
  不包含 `"tool.read_image"`。
- Checkpoint 保留已保存的 capability 范围及指纹；恢复旧 checkpoint 不会自动扩充
  其范围以加入图片工具。

调用 `tool.read_image` 需要支持视觉输入的模型和端点。上传视觉标记、图片校验、预算、
审核、沙箱传输和会话格式沿用既有行为。参见[图片输入](images.md)及
[工作区图片示例](../../examples/image_reading.py)。

## 0.11.4

使用 `pip install --upgrade 'dagent-ai==0.11.4'` 从 0.11.3 升级。
本版本没有破坏性变更；图片输入需要显式启用。

既有应用无需修改。`ArtifactUpload.model_input` 默认为 `None`，默认工具和文本请求保持不变。
Pillow 新增为基础依赖。视觉会话使用 v5，纯文本保留 v4；持久化宿主重建会话时应传入
`batch.conversation_schema_version`，并保存/恢复图片快照资源。旧 SDK 不支持新的视觉记录。
`ContextSummary.image_manifest` 仅用于图片恢复索引，应与快照资源一起保存和恢复；
原有文本记录不增加该字段，此前的视觉摘要会在准备上下文时自动补充索引。
新字段缺省不改变既有 checkpoint 指纹。静态 DAG 使用显式 `read_image`，严格图片预算
需要覆盖图片的计数器。详见[图片输入](images.md)。

## 0.11.3

使用 `pip install --upgrade 'dagent-ai==0.11.3'` 从 0.11.2 升级。
本版本没有破坏性变更；工具并行需要显式启用。

现有应用无需修改。保持 `max_tool_concurrency=1` 即保留串行执行，包括同步装饰函数
原有的线程行为。已发布 checkpoint 和默认指纹继续可读。启用并行时声明工具安全性，
并将 Agent 上限设为大于 1。MCP 服务端通过工具 `_meta` 发布 `dagent/parallelSafe`，
宿主另设连接容量。并行派发的同步工具在线程中执行，完成事件可能乱序到达；自定义
交互工具应保持独占。参见[工具并行](parallel-tools.md)。

线程中并行工具的回调在执行事件循环上交付。已接收的 steer 会在运行中的工具结束后
处理，即使所有调用都已启动；模型步数耗尽时继续使用既有的明确丢弃行为。

## 0.11.2

使用 `pip install --upgrade 'dagent-ai==0.11.2'` 从 0.11.1 升级，既有应用无需修改代码或配置。

## 0.11.1

使用 `pip install --upgrade 'dagent-ai==0.11.1'` 安装。

既有 0.11.0 应用无需迁移，本版本不包含破坏性变更。需要时注册 `ui_tools()`，
并为每次受支持执行传入 `interactions=UserInteractionOptions(...)`。
宿主提供接收方、持久化及截止策略；pending 等待不作为重启恢复 checkpoint。
首版仅支持 local 根 ToolLoop。见[用户交互](user-interactions.md)。

## 0.11.0

使用 `pip install --upgrade 'dagent-ai==0.11.0'` 安装。

本版本包含持久化回调、工作目录选择和文件存储的破坏性变更。依赖这些契约的宿主
应先完成下文迁移步骤再升级。V4/V6/V9 持久化记录仍可读取。

### ToolLoop 持久化：回调 V1 → 流 V2（破坏性变更）

0.11.0 删除四个执行入口的 `on_conversation_change`，同时删除
`ConversationChangeHandler`、`ConversationChangeFailure`、`ConversationChangeError`
及其根导出，以及 `RunFailedData.conversation_change_failure`。不保留回调适配或忽略参数。
其他既有公开默认行为继续兼容。

持久化改用 `stream(..., persistence=StreamPersistenceOptions())`，保存
`conversation.changed` 批次后调用 `acknowledge_changes`，保存失败时调用
`reject_changes`。展示与保存独立时使用读取和写入任务。持久化模式以最终 V2 批次代替
完整 `run.finished`，交付失败通过 `run.failed` 报告确认位置，不携带完整结果。
宿主自行重建 `ConversationState`，保留所有字段与顺序。只有审核需要最终批次中的
现有无 trace V9 checkpoint，通过公开审核/调用视图检查并整体传回 `resume_stream`。
审核状态 ACK 后释放，普通终态保留策略需显式配置。

持久化交付使用无界有序事件队列。移除草案中的 max_buffer_events、max_buffer_bytes
和 stall_timeout_seconds，继续传入这些参数会被拒绝。使用 StreamPersistenceOptions()
或只配置 ack_timeout_seconds。展示增量保持原有分段，只有事实批次等待确认。
此项调整只作用于 0.11.0 之前的持久化接口草案，普通流式调用不变。

持久化上下文现在保留最终纯文本失败回复；重试丢弃的回复和包含失败调用的回复仍只入审计。
input=None 沿宿主提供的上下文继续，包括保留的部分文本；原样重试应重建该回复之前的上下文。
关闭 Runner 时持久化读流正常结束，但不声称未确认终态已保存；普通流的关闭行为不变。

新交付只支持 ToolLoop。DAG 仅移除旧回调钩子，默认执行、结果和恢复不变。
V1 批次仍可读取，会话/状态/checkpoint 格式仍为 V4/V6/V9，不新增 RunSummary。
参见 [完整契约和迁移示例](conversation-changes.md)与[版本说明](release-notes.md)。
下文 0.10.4 回调说明仅记录已移除的历史 API，不代表仍支持第二条运行路径。

### 可选已结束 run 保留上限

`Runner(max_retained_runs=None)` 保持无限保留。`0` 或正整数按结束顺序释放已结束
根 run 的重状态及 Runner 创建的 DAG 子会话，运行中和待审批 run 受保护。
淘汰后查询返回 `None`，已导出的结果、checkpoint 和磁盘文件仍然有效。
设置上限时，已用 id 和已消费审批的防重放元数据仍随历史增长；无限保留不额外记录 id，
未保存状态就结束的 run 与以前一样可以用原 `run_id` 重试。`derive` 默认继承配置，显式
`None` 恢复无限；此设置不进入指纹。参见 [Runner 配置](runner-and-configuration.md)。

### 可选响应重试

响应重试是默认关闭的增量功能。非零 `ToolAgent.response_retries` /
`AutoAgent.response_retries` 纳入 plan 和子 agent 执行指纹，并在 checkpoint 恢复后
继续生效。默认字段逐项省略，schema version 保持 9。子 agent 需单独配置。
使用该功能的流式宿主应处理 `response.discarded`，并将 token 输出视为临时内容。
用户消息之后的重试原样重发同一请求，只有工具结果之后的重试才加入内部提示。
参见 [Agents](agents.md)。

没有 `tool.read_file` 时，工具全文留在消息和 trace 中，结果对象及 checkpoint 会
明显变大。需要控制体积的宿主应给 agent 配上 `tool.read_file`。

### 工具调用 trace 修复

当 provider 在不同模型轮次复用 call id 时，ToolAgent 现在为每次调用保留独立 trace 节点。
结果的保留信息和文件引用只同步到对应调用，审批续跑和 steer 不再覆盖已完成的同 id 调用。
公开 invocation id 和 trace 记录结构不变。恢复 checkpoint 后，仅为无歧义的 call id
重建历史结果对应关系；之后上下文准备替换结果消息时，有歧义的历史节点保留已保存的元数据。
同一条模型回复内出现重复 call id 时（包括自定义 provider），现在以
`invalid_tool_call` 拒绝：`Runner.run` 返回失败结果，`Runner.stream` 以携带该结果的
`run.finished` 结束。不执行工具，无效调用仅保留在 trace 的 `provider_details` 中，
会话可以继续使用。自定义 provider 在此场景下之前会抛出原始 `pydantic.ValidationError`。

### 破坏性变更：按会话固定 workspace，文件改为尽力保存

本版本调整运行目录和 SDK 存储文件的方式：同一会话的所有 run 共用一个 workspace，SDK 不再在
workspace 之间复制、恢复或校验文件。溢出文件只为能读取它的模型写入，从不校验。新上传的附件
不带摘要。升级前请确认以下行为变化：

- **每个会话一个 workspace。** 不传 `workspace_path` 时，run 改为使用
  `<workspace_root>/conversation_<key>`（`<key>` 为 `ConversationState.id` 的 SHA-256 前 32 位
  十六进制），不再每个 run 新建 `<workspace_root>/<run_id>`。不传 `conversation` 的 run 会开启
  新会话，因此得到新目录；静态 DAG run 仍使用 `<workspace_root>/<run_id>`。显式的
  `workspace_path`、审批续跑和 checkpoint 不变。影响：某一轮中工具、上传和溢出写入的文件在
  之后几轮仍然可见；之后上传同名文件会覆盖之前的文件；同一会话并发 run 共用目录，不加锁；
  目录按会话累积，而不是按 run。
- **不再跨 workspace 搬运文件。** SDK 不再在 `<runtime_directory>/conversations` 中保存压缩
  归档副本，Run 开始时不再恢复到新 workspace，结束时也不再校验。归档留在压缩写入的位置，
  也就是该会话下一次 run 读取的位置。`dagent.ConversationResourceError` 已删除，归档缺失或
  被改也不再导致 Run 失败。已有的 `conversations/` 目录不再读写，可以删除。

- **溢出文件需要 `read_file`。** 超过展示上限的结果仍会截断。只有读取结果的模型能打开
  溢出文件时，完整文本才写入溢出文件：模型具备内置 `read_file` 工具，且 ToolAgent 的读取
  边界允许 runtime 的 `results/` 和 `history/` 目录（DagAgent 为能力列表包含
  `tool.read_file`）。否则不写文件，被截断的展示标 `[RECOVERY_UNAVAILABLE: no saved original]`。
  含 NUL 的文本 `read_file` 打不开，即使模型具备 `read_file`，也同样截断、不写文件。
  `ValidatorAgent` 等没有工具的 profiled agent 同样截断但不写文件。静态 DAG 仍按大小保存大值。
- **不带摘要，不做检查。** `ContentReference.sha256` 改为可选，工具输出、大值和产物均为
  `None`。读取时不再校验大小、摘要或文件身份，不再拒绝被改过的文件，也不再回读刚写的
  文件。文件被改后读到改后的内容；被删除时由读取工具报告不存在。静态 DAG 下游读取上游值时
  不再报大小或校验和不符。溢出文件名不再包含内容 hash。
- **Shell 输出。** 未超过 shell 内联上限（100,000 字节且 2,000 行）的输出完整返回，不再
  写文件。更大的输出只在具备 `read_file` 时流式写入一个溢出文件；否则，或输出中含 NUL
  时，只保留尾部，并标 `[SOURCE_TRUNCATED]`。
- **冻结展示（`chunked`、`cache_aware`）。** `FrozenResultDisplay.recovery` 改为可选，完整
  展示的结果，以及为无法打开文件的模型截断的结果，均为 `None`，不写文件。接收时已保存的结果直接复用该文件，不再写第二份快照。
  恢复文件缺失不再抛出 `ResultBudgetExceeded`。紧急切换不读取文件，不再写
  `previous_display`，并且只在模型能打开文件时进行；否则所有展示保持不变。展示文件写入
  失败不再以 `OSError` 让 Run 失败：结果保留存储告警，没有文件而被截断的展示标
  `[RECOVERY_UNAVAILABLE: no saved original]`。
- **压缩。** 不再读取或校验工具输出文件，写入新归档前不再遍历更早的归档，
  `CompactionSourceV1.refs` 不再列出工具输出引用。读取所需的上一条压缩记录时不校验摘要，
  也不套用模型的读取边界。旧版结果索引原样归档结果，不再为每条结果单独写文件。引用回退
  需要 `read_file` 工具，且读取边界允许 runtime 文件。
- **归档缺失时降级。** 读不到上一条压缩记录不再导致压缩失败：它覆盖的历史标为未完全覆盖，
  摘要带 `[DEGRADED_CONTEXT]`。保存了可复用替换结果的失败记录读不到时，对应来源可以重新压缩。
  打不开的上一份旧版结果索引不再并入新索引，并设置 `result_archive_incomplete`。
- **展示标记。** 不再输出 `[RECOVERY_UNAVAILABLE: read_file unavailable, path denied or
  missing]`。没有文件的截断结果标 `[RECOVERY_UNAVAILABLE: no saved original]`（模型无法打开
  文件、写入失败或没有工具的验证器）；之前已保存、但模型打不开的结果标
  `[RECOVERY_UNAVAILABLE: read_file unavailable]`。
- **会话变化。** 压缩归档仍在写入时通知；由于不再恢复，不会再在其他 workspace 中重复通知。
  工具输出资源不带摘要。所有通知的文件宿主都可以不存。
- **上传。** `Attachment.sha256` 改为可选，新上传的附件为 `None`，仍记录 `byte_length`。
  上传只写入一次，不再回读校验；写入字节数不足时仍抛出 `OSError`。新附件给模型的描述为
  `(<媒体类型>, <n> bytes)`。早期版本的附件保留摘要，描述文字不变。
- **工具操作的是拷贝。** tool agent 或动态 DAG 调用的 capability 处理函数，拿到的是参数里
  普通 dict、list 和 tuple 的拷贝，结果值按返回那一刻记录。工具修改参数，或修改仍持有的
  返回对象，都不再改变记录下来的调用和结果；动态 DAG 节点修改参数，不再改变规划器看到的
  观察。其他对象仍然共享；静态 DAG 的运行方式不变。开启
  持久化流 V2 时，`stream` 使用 SDK 自己那份传入 `conversation` 的拷贝，
  之后修改宿主自己的对象不会再影响它；已发布的消息也不会再因为被原地修改而报告为已更新。
  交付时不再为每个批次复制整个会话。

### 迁移步骤

- 读取 `ContentReference.sha256` 或 `FrozenResultDisplay.recovery` 的宿主代码需接受 `None`。
- 希望模型能找回截断内容的 agent，加上 `tool.read_file` 能力，并让读取边界包含 runtime 目录。
  否则展示仍然有界，但省略的内容不会保存。
- 如果依赖每个 run 一个新目录，请为每个 run 自行传入 `workspace_path`。如果每次 run 后删除
  run 目录，请在会话可能继续期间保留该会话的目录。
- 在不同的 `workspace_path` 中续聊时，由宿主把需要的文件复制过去；压缩归档的做法见
  [把会话移到另一个 workspace](conversation-changes.md#把会话移到另一个-workspace)。不复制时，
  run 照常继续，但历史会降级。
- 升级后，不传 `workspace_path` 续聊已有会话时，第一次 run 会落在新的会话目录中，里面没有
  之前的归档（它们在旧的按 run 建的目录和 `conversations/` 里）。除非用
  `runner.resolve_runtime_path` 把归档复制到相同的逻辑路径，这次压缩会降级一次。
- 删除对 `dagent.ConversationResourceError`、`HarnessRuntime.conversation_resources`，以及
  上下文失败时可能带有的 `recovery_error` 属性的处理，它们都已不存在。
- 为下一轮重建会话时保留 `ConversationState.id`：共用的 workspace 由它决定。
- `Attachment.sha256` 需接受 `None`；如果用它给上传文件去重或校验，请改由宿主自行计算。
- 如果工具通过修改参数把信息传回，请改为通过返回值传回。run 使用传入的 `conversation` 期间，
  请把它当作只读。
- 若此前依赖 SDK 的完整性报错来发现结果文件被改，请改由宿主实现。
- 若此前依赖 `OSError` 在展示文件写不进去时停止 `chunked` 或 `cache_aware` Run，请改为
  监听 `tool_result_storage_warning` 事件（`Runner.stream` 中为
  `capability.result.storage_warning`）或检查 `retention.storage_warnings`。

无需迁移记录。ConversationState V4、RunState V6 和 RunCheckpoint V9 记录原样加载，包括
带摘要的引用，以及早期版本的冻结展示和附件。保持不变的部分：压缩归档的内容寻址文件名
和摘要、runtime 路径包含检查和外置 runtime 目录映射，以及 `ResultStoragePolicy` 的全部
字段。回归测试覆盖 ToolAgent、DagAgent 与验证器的 `read_file` 规则、shell 溢出、冻结展示、
压缩、会话 workspace、在其他 workspace 续聊、上传和会话变化。

## 0.10.4

使用 `pip install --upgrade 'dagent-ai==0.10.4'` 安装。

### 兼容性与升级

两项新增能力均需显式启用。已有 SDK 调用、配置默认值、模型请求及会话/checkpoint
持久化格式保持兼容，没有破坏性变更，无需迁移源码、配置或记录格式。保持现有回调和
运行目录设置即可保留原有行为。

### 可选会话变化交付

`run`、`stream`、`resume` 和 `resume_stream` 新增可选异步回调
`on_conversation_change`。包根新增 `ConversationChangeBatch` 和
`ConversationChangeError`；详细载荷模型属于 `dagent.schemas.conversation_changes`。
默认不启用。ConversationState V4、RunState V6 和 RunCheckpoint V9 不变，已有记录
无需迁移，完整结果继续支持。未使用的流式身份和失败字段不参与序列化。启用后 SDK
等待宿主保存确认，保存失败停止执行，工具副作用不回滚。
这也覆盖每次 Map 调用和嵌套执行证据。发布快照可检测嵌套参数修改，恢复文件即使
逻辑路径不变也会通知。已有记录无需迁移。

详见[会话变化](conversation-changes.md)及
`uv run python -m examples.conversation_changes`。回归覆盖独立状态重放、四入口、三种
压缩策略、Chat/Responses 请求一致性、审计、文件、取消及保存失败。

### 外置运行存储

`Runner.runtime_directory` 新增显式绝对路径支持，可将工具结果、恢复历史和会话资源
保存到工作目录外。默认值和相对目录行为不变，仍拒绝相对路径中的 `..`；已有应用无需修改。
新增 `Runner.resolve_runtime_path` 供宿主解析结果的逻辑路径。
旧 checkpoint 保留其存储设置；改变设置不会迁移已有资源。
参见[外置运行存储](runner-and-configuration.md#将-sdk-私有运行文件放到工作区外)，以及
`uv run python -m examples.external_runtime_directory`。

回归覆盖跨工作区多轮恢复、shell 输出、静态 DAG 值恢复、审核续跑和沙箱 worker。
Docker 会将外置存储的 run 资源挂载为可读写；目录搬迁本身不会阻止有写权限的进程删除文件。

### 发布验证

启用 dev、MCP 依赖的完整 Python 测试结果为 **2278 passed，3 skipped**。上述两个离线
示例、wheel/sdist 构建、包元数据、锁文件一致性及差异格式检查均通过。跳过项为两个需
显式启用的真实 MiniMax 测试，以及因缺少 daemon 而跳过的真实 Docker 测试。
本次发布不发送真实模型请求；宿主持久化和真实 Docker 部署仍需各自完成集成验证。

## 0.10.3

使用 `pip install --upgrade 'dagent-ai==0.10.3'` 安装。

### 推理能力探测

本版本直接应用维护者确认的能力判断修复，不新增配置开关。Chat 强度只取决于
`reasoning_effort`，历史回传取决于所选 assistant 消息字段。网关已声明强度却没有顶层
`reasoning`、`include_reasoning` 时，不再因缺少这些字段而拒绝强度请求。消息 Schema
开放或不完整、回传支持未知时，可以尝试发送显式配置的字段；能力报告仍为未知，调用诊断
标记未验证。明确禁止的字段仍在生成前拒绝，包括兼容 Chat 入口。未设置强度或使用
`"none"` 本身不会删除已有历史思考。

`ProtocolCapabilities` 新增可选的 `replay_reasoning`、`replay_reasoning_content`，
均默认为 `unknown`，旧构造方式保持有效。使用自有封闭 Schema 验证能力报告的调用方
应允许这两个字段。会话和检查点格式、回放策略、响应解析保持不变，无需迁移持久化记录。

SDK 仅在接口明确声明兼容字段时自动添加 `include_reasoning=True`；此前 Chat 内置
强度请求和 vLLM Responses 强度请求不论是否声明都会添加。显式额外参数优先级不变。
服务需要这个开关却没有在 OpenAPI 中声明时，应补齐声明，或显式设置
`extra_body={"include_reasoning": True}`。映射控制仍不自动添加该开关。Responses
也不再仅凭响应开关声明就认定支持其 `reasoning` 对象。

这些修正可能改变协议选择，或把原本的预检拒绝变成由服务端接受或拒绝的请求；不会新增
强度降档、删除历史或跨协议重发。已识别服务的字段选择保持不变，未知网关应显式配置
回传字段。参阅[模型上下文与推理](model-context-and-reasoning.md)，可运行
`uv run python -m examples.reasoning_gateway` 查看离线示例。

验证覆盖实际请求参数、开放／封闭及组合消息 Schema、流式、压缩、工具续接和完整 SDK
测试。具体模型支持及网关转发仍需部署联调；本版本发布验证不发送真实模型请求。

## 0.10.2

此稳定版本包含 [0.10.2a0](#0102a0) 中的 provider 计数、失败处理与观测修复，
以及下述上下文维护改进。使用 `pip install --upgrade 'dagent-ai==0.10.2'` 安装。

### 兼容性与升级

公开 SDK 签名和持久化记录格式保持兼容，无需迁移源码或记录格式。此前已批准的
自动输出预算及摘要 wire 协议变化影响显式启用的 `chunked`、`cache_aware` 策略。
需要保留旧 8K 普通生成预留的部署可设置 `max_output_tokens=8192`；自定义摘要服务和
测试替身应采用下文的 Markdown 协议。`legacy` 策略保留已发布行为。

### 直接计数的摘要预算与 16K 自动生成输出

相较 `0.10.2a0`，经维护者确认的预算变化直接应用于 `chunked` 和 `cache_aware`，
不新增策略开关。普通生成自动输出改为 `min(16384, max(1, W // 8))`，此前上限为
8192。128K、256K 窗口因此多预留 8192 输出 token，输入预算减小，可能更早触发压缩。
显式输出限制与额外参数优先级不变；这些大窗口部署可指定 `max_output_tokens=8192`
保留旧的普通生成预留，但不会恢复旧摘要算法。小窗口保留按比例分配的自动输出。
`ProviderConfig.max_output_tokens=None`、非严格调用及 `legacy` 行为不变。

摘要规划直接计数保留请求，不再从采用不同口径的总量中减去原始来源估算。
新算法预留摘要包装空间，协调正文目标与推理／输出余量，并可先降低前缀请求的多余输出，
再决定是否分块。自动摘要总输出上限仍为窗口的四分之一。`summary_max_tokens` 默认仍为
8192，仍接受低至 64 的配置；小根摘要仍可收紧一次。纯预检容量不足不会永久标记来源
失败；请求投影发生变化后，可在同一有界压缩过程内重新规划。
硬压力下，`allow_reference_fallback=True` 仍允许在摘要预检容量不足时通过可恢复引用
续接，历史压缩与根摘要收紧均适用，无需增加配置。

这会改变摘要提示词、请求输出上限，以及部分前缀／分块选择、延迟和费用。
规划通常每个候选增加一次计数，多段历史检查可能再增加一次。更大摘要预算不保证压缩
次数减少，也不保证所有模型都有足够推理空间。验证采用确定性回归与离线压力测试；
真实模型的推理质量和缓存收益需针对部署另行验证。

公开签名、导出、除严格请求自动输出之外的配置默认值和持久化记录 schema 不变。
旧记录仍可读取，已付费替换仍可复用。已有失败来源标记不会自动清空。需要明确重试旧的
被阻塞历史时，可使用 `conversation.model_copy(update={"compaction_state": None})`；
这也会丢弃该状态中的付费记录复用条目，请仅在有意重试时使用。无需迁移配置或记录格式。

### Markdown 压缩摘要协议

显式启用 `chunked`、`cache_aware` 策略时，摘要请求的指令文本和模型输出协议已从
JSON 加真实来源 ID 改为固定标题的 Markdown 加本次压缩的短别名（`S0` 通常指上一份摘要）。
维护者已批准此 provider wire payload 变化。依赖旧 JSON 协议的自定义摘要服务或测试替身
需要使用请求提供的别名，改为输出如 `### Next Step\n- Continue the task. [S1]` 的条目。
JSON 输出不再解析为结构化条目，其各行作为条目文本保留。只有不含任何条目的输出才会在
既有压缩预算内带说明重试一次。

带引用的条目现在会在后续说明前结束，检查点数据中的字面量 `</think>` 会完整保留。
别名会避开当前及继承的真实来源 ID，包括小写、前导零变体，避免已支持的真实 ID 引用
被归到错误来源。`S0` 被占用时，指令和来源位置说明会使用实际分配给上一份摘要的别名。
自定义摘要服务应使用每次请求实际提供的别名。

检查点解析采用宽松规则：接受标题变体（大小写、编号、分隔符、单复数及常见中文名称）、
带行内条目的标题、无列表符号的行，以及引用变体（全角括号或逗号、`、`、`;` 或空格分隔、
末尾标点）。条目不再因缺少已知标题或引用而丢弃：首个已知标题之前的条目归入
Completed Work，未知标题之后的条目留在当前分区，无引用条目引用其所属请求的首个和
最后一个来源。说明性文字也作为条目保留。这样可避免格式偏差引起的纠正重试和来源失败
标记；重试预算不变。

压缩记录 schema、`task_summary` 字段及其中的真实来源 ID、放回上下文的摘要渲染均不变，
旧记录仍可正常读取，无需迁移记录或配置；`legacy` 策略不变。

### `chunked` 与 `cache_aware` 上下文维护修复

除特别说明外，以下修复只影响显式启用的 `chunked`、`cache_aware` ToolAgent 策略，
`legacy` 上下文行为不变。公开导出和持久化记录 schema 不变，无需修改源码、配置或记录。

- 请求重试后仍存在的摘要服务传输失败（连接错误、超时、HTTP 408/409/425/429 或 5xx）
  即使发生在部分分块完成之后，也不再把选中的历史永久标记为失败。本次压缩停止调用
  摘要服务，失败的前缀请求不再改走分块；本次 Run 内只有硬压力会重试该来源，之后的 Run
  或续跑也会重试。`compaction_reason` 保持 `CompactionError:` 前缀。摘要无效或超长、预算或时限耗尽、终止性
  re-preparation 信号仍会记录。`0.10.0` 至 `0.10.2a0` 保存的对话若因服务中断被阻塞，
  可从 `conversation.model_copy(update={"compaction_state": None})` 继续以重试。
- 除本地估算超过可用输入两倍的情况外，generation 候选和压缩请求现在都由服务端计数。
  此前中文为主的输入可能被估算为超过硬预算，实际渲染只占约 60%，却被迫硬压缩几乎全部
  历史。本地估算已超预算的候选被 render 拒绝时抛出新的 `ProviderTokenCountError` 子类
  `ProviderRenderRejected`，SDK 压缩或拆分而不是失败；tokenizer 计数在预算内的拒绝仍是
  诊断性 `ProviderTokenCountError`。被拒请求的 tokenizer 计数超过预算时即使带工具也作为
  估算返回。计数返回更大的 `max_model_len` 时，不再放大本次 Run 之前探测到的较小窗口。
- 软压力下（超过触发线但未超过硬预算），压缩会等到可压缩的较早历史约达硬输入预算的
  10% 再进行。此前必要输入持续高于触发线时，每一步都会做一次小规模付费摘要并打断前缀。
  在带大 system prompt 的 61 步离线运行中，摘要次数从 57 降到 19，保持前缀的 generation
  请求从 3 次增加到 41 次。硬压力下仍立即压缩。
- 摘要请求现在会写明大小上限（token 数及约合字符数），并要求沿用上一份摘要的条目时
  引用请求提供的该摘要别名；这会改变显式启用策略下压缩请求发送的指令文本。超长摘要在
  失败前会在本次调用预算内重试一次。从上一份摘要内部抄来的引用会映射到该摘要，其他
  未知引用会被去掉；没有已知引用的条目采用其请求的首个和最后一个来源，如上文所述。
  此前长时间运行中的累积摘要最终会
  超过模型并不知道的上限，从上一份摘要抄来的引用也会使整份已付费摘要被拒绝，最终都以
  `ContextWindowExceeded` 结束运行。
- `capture_cache_usage=True` 时（Chat 流式还需 `stream_include_usage=True`），
  `cache_aware` 会检查每次前缀摘要由 provider 报告的缓存命中，连续两次低于 50% 时本次
  Run 剩余部分改用分块摘要；以同一次压缩中刚生成的摘要开头的前缀不计入；用量未知时不改变
  行为。Qwen3 等模板在摘要指令之后会丢弃较早
  推理，使用这类模板时请配合 `reasoning_replay="none"` 或改用 `chunked`，参见
  [会丢弃较早推理的聊天模板](model-context-and-reasoning.md#会丢弃较早推理的聊天模板)。
- Run 边界保存和恢复对话资源时，不再重新读取未变化的历史。同一个 `Runner` 的各次
  Run 共用存储，以及已校验文件身份和压缩记录引用的有界缓存；变化、缺失或损坏的文件仍
  校验失败。此项适用于所有策略。

### 验证与已知限制

验证：完整 Python/MCP 测试 2,059 项通过、3 项跳过（两项需显式启用的真实 MiniMax
测试和一项真实 Docker 测试），含一条预期 tokenizer 降级告警。离线上下文管理与
prepared 计数重准备示例均通过。wheel/sdist 构建、包元数据检查、隔离 Python 3.13
wheel 安装，以及内置资源检查和 Runner 执行均通过。render 拒绝和耐久性测试使用
模拟端点；真实模型推理质量、真实 vLLM 验收及缓存收益仍需针对部署验证。

## 0.10.2a0

此预发布版本替代 `0.10.1a0`，使版本号排序位于稳定版 `0.10.1` 之后。
固定使用旧预发布版本的应用应更新到 `0.10.2a0`。

### prepared token 计数阶段重新准备

Provider 包装识别请求拒绝并更新准备策略后，现在可从 `count_prepared` 抛出
`ProviderReprepareRequired`。显式启用的 `cache_aware`、`chunked` ToolAgent 路径
会重新准备并计数快照，按实际输出上限及有效上下文窗口检查预算，发送通过检查的同一
快照。覆盖生成阶段请求重准备后的计数及压缩请求。每条计数链最多替换四次，fingerprint
不变或循环时保留原类型化信号失败。

普通计数错误、已有生成阶段重准备、默认上下文行为及公共签名/导出不变，不重放工具
或整个 Run。拒绝识别、降级规则与拒绝缓存由上层包装负责，已有应用无需迁移。参见
[Provider 包装](model-context-and-reasoning.md#provider-包装与观测)
及离线示例 `examples.prepared_count_reprepare`。

### 失败处理与观测修复

- 注册子代理和 DAG ToolAgent 的观测事件不再因归属字段触发严格校验失败。
  适配层显式处理这些字段，保持观测事件结构不变；父能力、DAG 和节点归属继续
  通过 response、capability 事件提供。
- 计数重准备以类型化信号终止时，保存已完成压缩分块，将部分记录关联到失败会话。
  后续显式引用恢复可复用这些已付费摘要，无需新模型调用。即使启用了引用降级，
  仍保留原类型化信号向上传递。
- 生成替换请求超预算时，失败结果包含该请求溢出的 `ContextUsage`，包括流式结果。

### 安装与验证

这是 `0.10.2` 的 alpha 预发布版本，排序为 `0.10.1 < 0.10.2a0 < 0.10.2`。
请显式安装该预发布版本：`pip install 'dagent-ai==0.10.2a0'`。
本次没有 breaking changes，无需迁移源码、配置或持久化记录。

验证：完整 Python/MCP 测试 1,872 项通过、3 项跳过，含一条预期 tokenizer 告警。
离线 prepared 计数包装示例、wheel/sdist 构建、包元数据检查和隔离 wheel 安装均通过。
render 拒绝测试使用模拟端点，不代表真实 vLLM 验收。

## 0.10.1

### Provider 扩展与上下文观测

Provider 包装可使用受支持的 `dagent.providers.ModelRequest`、
`PreparedModelCall` 和 `ProviderReprepareRequired`。包装只应在明确的请求拒绝后、
尚未输出响应事件时请求重准备。ToolAgent 的预算所有者重新冻结、计数并校验替代请求，
保留已完成工具及已付费摘要。一次调用最多改变请求四次，重复 fingerprint 明确拒绝。
摘要尝试继续共享一次压缩的十二次请求尝试额度和截止时间。

`ModelRequest(omit_reasoning_effort=True)` 显式省略思考强度，不继承 Provider 默认值，
并移除额外参数中的当前映射强度字段和标准强度字段。其它嵌套参数和显式思考开关保留，
不会修改 Provider 配置。省略为显式行为，本身不增加重试、不改变映射或协议选择。

`Runner(context_observability=True)` 为 ToolAgent 开启模型调用观测及压缩进度。
`model.call.observed` 包含唯一请求 ID、用途、可用 usage、元数据、状态与耗时，
不包含提示或响应正文；失败请求的 usage 可能未知。
`context.compaction.progress` 上报内部摘要的真实进展，每秒最多一次；
`context.compaction.ended` 在失败或取消时也结束当前压缩过程。
`context.compaction.finished` 仍仅表示实际发生上下文替换。
默认不发送新增观测事件，SDK 旧默认、legacy 压缩、4/6/9 状态版本和默认 checkpoint
fingerprint 保持不变。

流式上下文失败现在也传递原异常已经附带的类型化失败 result，保留与非流式调用一致的
失败证据；不增加同 Run 或跨服务重启恢复。

## 0.10.0

本次发布增加显式启用的长任务上下文管理与提示缓存用量采集。已有应用保留已发布的
默认行为，两项功能均需通过配置主动启用。

### 上下文管理正确性修复

新策略保留外置工具结果的人工审批反馈，在后续准备或计数失败时保存已付费摘要，
并允许总摘要更新后继续合法引用降级。含 NUL 文本不会通过不兼容的文件读取器截断。
运行期归档索引避免旧正文重复读取和解析，每轮仍检查文件身份。

严格预算拒绝显式 `truncation=null`；请省略该字段或使用 `"disabled"`。render 拒绝
自动输出预算后，可通过服务端窗口发现重新预算，覆盖带工具 Chat 和 Responses。
窗口探测不是生成输入计数。显式输出上限和无关 HTTP 400 错误保持原有含义。
默认 legacy 行为及现有 checkpoint 无需迁移。

### 显式启用有界 ToolAgent 上下文管理

`ContextPolicy.compaction_strategy` 新增 `"chunked"` 和 `"cache_aware"`，默认
`"legacy"` 保留原有 SDK 行为，DAG 执行也不变。新策略对同一份冻结的最终 provider
请求计数并发送，强制预留 generation 输出，并通过独立且有界的摘要请求连续覆盖来源。
未配置普通输出上限时，仅新策略在请求里发送
`min(8192, context_window_tokens // 8)`。新模式拒绝将已投影历史、模型、instructions
或 tools 替换为不同值的额外参数；legacy 仍支持原有覆盖优先级。

工具结果 display receipt 保存首次按预算展示的片段，后续步骤、review 与会话续聊
保持稳定。新模式的 `max_tool_result_tokens` 表示正文额度，必要元数据另计；
已弃用的总结果预算仍忽略。最新批次仅在原文真实可读时，允许明确地紧急转为引用
一次，全部 call/result 关系保留。`allow_reference_fallback` 默认 `False`；启用后，
当语义摘要不能使请求放下时，允许明确记录的部分摘要或仅引用摘要。

一次压缩最多 8 次逻辑调用、12 次模型请求尝试。
`compaction_timeout_seconds=None` 不增加超出 provider timeout 的总时限；显式值
限制一次压缩过程，不限制整个任务。vLLM 优先使用探测到的 render 计数，再使用
兼容的 `/tokenize`，`auto` 最后允许明确标注的估算。新模式取配置、服务端和模型窗口的
最小值，发现更小的有效服务端上限时缩小自动输出预留；legacy 配置校验不变。
不增加 HTTP 400 自动重放。
已知过大的请求会在生成前停止，但未知计数及必要输入自身过大时仍不能保证超限归零。

准备上下文失败时，原异常附带的失败 result/checkpoint 保留最新已执行工具。
解决原因并保留恢复资源后，通过
`Runner.run(..., conversation=error.result.conversation)` 发起新 run 继续。
既有 review-resume 行为不变。新增字段取默认值时不序列化，保持旧默认 checkpoint
fingerprint；启用新模式的记录需要兼容读取方。无需迁移旧记录，也不增加同 run 续跑 API。
初始配置本身非法时没有已解析 checkpoint，但失败结果仍保留会话；后续发现窗口变化
而失败时，checkpoint 保留最后有效的生成配置。

配置、128K/256K 预算、恢复边界与真实缓存验证见
[ToolAgent 上下文策略](model-context-and-reasoning.md#有界的-toolagent-上下文策略)。
Render 能力和标准缓存统计依赖实际服务端版本及开关，启用采集本身不会开启缓存。

验证：Python 测试 1,804 项通过，3 项因环境条件跳过。覆盖 200 次工具执行及至少
5 次实际压缩、Chat/Responses 流式调用、失败恢复，以及提交 `8c2e9f2` 生成的旧
checkpoint 原样读取。新增回归覆盖外置结果审批反馈、已付费摘要链恢复、旧总摘要下
失败记录降级、小窗口发现、NUL 文本及归档文件删改。每轮文件状态遍历仍随历史量线性增长。
离线上下文示例、文档代码片段与 `git diff --check` 通过。
真实 vLLM 一小时 soak 需要服务端地址，尚未执行。

### 显式启用提示缓存统计

`Provider(...)` 和 `ProviderConfig` 新增 `capture_cache_usage=False`。启用后，
Chat/Responses 的标准缓存计数进入可选字段 `ModelTokenUsage.cached_input_tokens`，
覆盖流式与压缩调用。不增加请求字段，也不自动开启流式 usage 或服务端缓存。
非法缓存计数会被省略并告警，生成结果与其它合法 usage 保留。本次不包含私有缓存
字段或 run 级汇总。

WebUI 用户模型可在 `~/.dagent/config.yaml` 中设置 `capture_cache_usage: true`；
选择、编辑和保存模型时均会保留该选项。

默认行为、reasoning 回放、workspace 选择和上下文投影不变。缓存数未知时，序列化
usage 省略该字段，包括嵌套的会话、摘要和 checkpoint。旧记录无需迁移；包含已知
缓存计数的新记录需要支持该字段的读取方。外层 schema 版本保持不变。
详见[提示缓存用量](model-context-and-reasoning.md#提示缓存用量)和
离线[示例](../../examples/cache_usage.py)。

### 发布验证与升级

使用 `pip install --upgrade dagent-ai==0.10.0` 安装。从 0.9.19 升级无需修改源码、
配置或迁移存储记录，没有破坏 SDK 兼容性的变更。上下文策略默认仍为 `"legacy"`，
缓存采集默认仍关闭。包含新增可选字段的记录需要兼容 0.10.0 的读取方，不应降级交给
不支持这些字段的旧版本读取。

已知限制：摘要存在信息损失；必要输入自身过大或服务端上限未知时仍可能超限。
前缀缓存命中取决于部署、tokenizer 和服务端缓存状态。

- 验证：Python 3.11 上 1,804 项 Python/MCP 测试通过，3 项依赖环境的测试跳过；
  128 项 WebUI 测试和生产构建通过。
- wheel 和源码发行包构建、包元数据检查、独立环境安装检查、缓存及上下文离线示例
  和 `git diff --check` 通过。

## 0.9.19

### 可选的思考字段与强度名称映射

`Provider(...)` 和 `ProviderConfig` 新增 `reasoning_mapping`，分别配置 Chat 和
Responses 的字段路径及字符串强度名称。未列出的值原样发送；未配置映射的协议保留内置
行为。同一映射覆盖普通生成、流式调用、Chat 入口和压缩，压缩继续独立默认使用 `low`。

映射显式启用，已有应用无需修改源码或配置；原有请求默认值、额外参数优先级及
结果和事件 schema 保持不变。已配置映射的协议信任显式 effort 设置，跳过内置 effort
能力检查，并停止自动添加 reasoning 控制字段；其他能力检查继续执行。

启用时，按[思考配置文档](model-context-and-reasoning.md#自定义思考字段与强度名称)
提供实际端点的字段路径和需要转换的强度名称。目标值只允许字符串，不增加 token 预算 API、
自动降档或省略参数重试。`auto` 仍可能选择未配置映射的协议，并使用该协议原有的内置控制。
无需迁移持久化记录，映射诊断通过已有模型调用元数据记录。

WebUI 用户模型会将映射传给 provider，并在选择、保存或重新加载模型时保留。
模型 API 接受这项可选配置，并在模型响应中增加可空的 `reasoning_mapping` 字段。

### 发布验证与升级

使用 `pip install --upgrade dagent-ai==0.9.19` 安装。从 0.9.18 升级无需修改源码、
配置或迁移存储记录。本次发布增加可选配置，没有破坏 SDK 兼容性的变更。

已知限制：映射字段路径和强度名称须匹配端点契约，能力探测不会验证自定义思考控制。
`auto` 仍可能选择未配置映射的协议，并使用该协议原有的内置行为。

- 验证：1,526 项 Python/MCP 测试和 128 项 WebUI 测试通过；WebUI 构建、离线思考映射
  示例、wheel 和源码发行包构建、包元数据检查、发行包安装检查及 `git diff --check` 通过。
- 跳过 3 项依赖环境的 Python 测试。

## 0.9.18

### 稳定工具结果展示以复用缓存前缀

**不兼容行为变更：**工具结果和 planner observations 各自使用固定的
`max_tool_result_tokens` 上限。新增结果不再重新分配总预算，也不再逐轮缩短历史结果。
上下文窗口压力不再触发额外的当前请求展示缩减。

`max_total_tool_result_tokens` 已弃用且不再生效，仍接受并序列化以便读取已保存策略，
不再限制结果总量或约束单条上限。旧完整交互的摘要只由整体上下文压力触发。
最新原子交互继续受保护；完成历史和推理缩减后必要输入仍超过模型窗口时，
在生成前抛出 `ContextWindowExceeded`。

迁移时，请按模型窗口、预期并行工具批次、系统提示、工具定义、用户输入和预留输出
配置单条上限。过大的单条上限不再自动缩小以适应窗口。默认配置值及公共签名保持不变，
无需变更持久化 schema 或迁移存储记录。升级时历史展示可能因新策略改变一次；之后在结果、
策略、counter 和恢复可用性不变时，追加步骤保持保留结果的文本稳定。摘要和推理省略仍会
改变相应的缓存前缀。存储、结构化值及权限边界保留现有行为。

### 发布验证与升级

使用 `pip install --upgrade dagent-ai==0.9.18` 安装。从 0.9.17 升级时，按上述说明
配置单条结果预算。公共签名、请求形状、capability id、默认配置值和持久化 schema
版本保持不变，无需迁移存储记录。

已知限制：较大的并行结果批次现在可能超过模型窗口，而不会自动缩短。前缀缓存能否复用
也取决于其他提示内容；历史摘要和推理省略仍可能改变前缀。

- 验证：1,434 项 Python/MCP 测试通过，离线工具结果恢复示例运行成功；wheel 和源码
  发行包构建、包元数据检查及 `git diff --check` 通过。
- 跳过 3 项依赖环境的测试：2 项需显式启用的真实 MiniMax 测试，以及 1 项需要
  正在运行的 Docker daemon 的测试。

## 0.9.17

### 独立选择技能访问工具

**不兼容行为变更：**`skill.list` 和 `skill.view` 由 agent 的 capability 范围和目录的
启用状态控制，与 `skills` 独立。省略 capability 范围时包含全部已启用的内置工具，
即使没有已配置技能；显式范围只包含列出的工具，空范围不暴露任何工具。
选择技能不再隐式加入这两个工具。

`skills=None`、`skills=[]` 和 `skills=[...]` 只限制可读取内容。空技能范围仍保留
已选择的访问工具：列表返回空目录，查看拒绝访问。ID、函数名、capability kind 和
SDK 持久化 schema 均保持不变。

迁移时，请为需要技能访问工具的显式 capability 列表按需加入 `skill.list` 和/或
`skill.view`，包括注册和内联子 agent。隐藏工具时，从 capability 列表排除它们，
或调用 `Runner.set_capability_enabled(...)` 关闭；不要再把 `skills=[]` 用作工具开关。

### 本地 API 和 Web UI 的 Agent 范围

Agent preset 和 inline DAG agent 范围现在接受已启用的技能访问 capabilities。
两个 Web UI 编辑器均将 `skill.list` 和 `skill.view` 与其他能力一起列出，并与技能名称
选择保持独立。嵌套 agent capabilities、未知 capabilities 和已禁用 capabilities 仍会被拒绝。

### 发布验证与升级

使用 `pip install --upgrade dagent-ai==0.9.17` 安装。从 0.9.16 升级时，按上述说明显式
选择所需技能访问工具。请求形状、公共签名、capability id 和持久化 schema 版本保持不变，
无需迁移存储记录。

已知限制：未选择访问工具时，技能路由提示词仍可能要求调用 `skill_view`。需要读取技能
指令的 agent 应在显式能力范围中包含 `skill.view`。

- 验证：1,426 项 Python/MCP 测试通过，离线运行时注册与技能示例运行成功；wheel
  和源码发行包构建、包元数据检查及 `git diff --check` 通过。
- Web 验证：128 项前端测试、生产构建，以及两个 agent 编辑器选择和保存访问工具的
  浏览器检查均通过。
- 跳过 3 项依赖环境的测试：2 项需显式启用的真实 MiniMax 测试，以及 1 项需要
  正在运行的 Docker daemon 的测试。

## 0.9.16

### ZIP 技能包外层目录

- `SkillStore.install()` 支持压缩包根目录中的 `SKILL.md`，也支持连续外层目录中的
  `SKILL.md`，例如 `export/terse/SKILL.md`。安装时移除外包目录，保留相对于技能
  `SKILL.md` 的全部文件，包括关联的 references、templates、assets 和 scripts。
- 每层外包目录只能包含下一层目录。技能目录外的同级文件、多个技能目录，以及缺少
  `SKILL.md` 的包会明确拒绝。解压前继续检查危险路径、符号链接、重复路径和现有
  包大小及文件数限制。
- 外包目录规范化只计算一次公共目录前缀，每条路径只裁剪一次，消除深层压缩包路径
  带来的平方级处理开销。

### 技能包目录深度

**行为变更：**ZIP 技能安装现在会拒绝包含超过 10 层目录的压缩包路径，在移除外包目录前
计数。限制同时包含外包目录和技能内部目录，也适用于显式目录条目。此前没有明确的目录
深度上限。请移除不必要的外包目录或减少内部目录层级，同步更新 `SKILL.md` 中的
关联路径，然后重新打包安装。已经安装的技能仍可正常读取。包限制和示例见
[Skills](skills.md)。

### 发布验证与升级

使用 `pip install --upgrade dagent-ai==0.9.16` 安装。公共签名、请求形状、capability id、
配置字段和持久化 schema 版本均未改变，无需迁移存储记录。若安装超过新的深度限制，
请按上述说明调整目录结构后重新打包。

- 验证：1,407 项 Python/MCP 测试通过，离线运行时注册与技能示例运行成功；wheel
  和源码发行包构建、包元数据检查及 `git diff --check` 通过。
- 跳过 3 项依赖环境的测试：2 项需显式启用的真实 MiniMax 测试，以及 1 项需要
  正在运行的 Docker daemon 的测试。

## 0.9.15

### 上下文预算与结果恢复

- 历史和推理缩减后仍硬超限时，进一步缩短工具结果展示，以配置的压缩触发阈值为目标。
  单项和总预算继续作为上限，保留最低状态、恢复信息和短摘录。当前输入、最新推理及工具
  调用与结果配对继续受保护；必要输入仍放不下时，在生成前明确失败。
- 首次被缩短的原文沿用现有结果存储和告警语义。结构化值、审计记录及已保存上下文策略
  保持原有含义。
- 引用清单写入失败后保留一条存储告警，重新拟合预算时不再反复写入，避免可恢复的
  存储故障因重复追加告警而耗尽上下文预算。
- SDK 创建的子 agent 和辅助模型角色在精确计数不可用时继承缓存的服务端窗口。
  `auto` 的未知窗口兜底和显式 `vllm` 的严格计数规则保持原样。
- `context.compaction.finished` 现在要求实际发生摘要压缩，包括模型和确定性 fallback。
  单纯结果存储或展示缩短不再误报压缩事件；展示变化应读取 `ContextUsage` 工具结果计数。
- 公共签名、配置字段和持久化 schema 版本均未改变，无需存储记录迁移。若测试假定展示上限
  一定全部分配，或结果存储必然产生压缩事件，应更新对应预期。

### 发布验证与升级

- 使用 `pip install --upgrade dagent-ai==0.9.15` 安装。宿主应通过 `ContextUsage`
  观察结果展示变化；从 0.9.14 升级无需 API 或数据迁移。
- 验证：1,390 项 Python/MCP 测试通过，离线结果恢复示例运行成功；wheel 和源码发行包
  构建、包元数据检查及 `git diff --check` 通过。
- 跳过 3 项依赖环境的测试：2 项需显式启用的真实 MiniMax 测试，以及 1 项需要
  正在运行的 Docker daemon 的测试。

## 0.9.14

### 模型完成判定与 Token 诊断

- ToolAgent 仅有推理或空的最终回合现在明确失败。`RunResult.error` 提供类型化 trace
  错误及稳定 code，`output_text` 保持为空。此前工具结果和最后模型响应保留在
  conversation/trace。普通工具错误仍允许模型发出新的合法调用，不自动重跑工具或 Run。
- 内置 Provider 的流式和非流式响应都要求有效终止信息。Chat 缺少 `finish_reason`、
  Responses 缺少完成事件/状态、输出耗尽和明确失败均抛出 `ProviderResponseError`，
  保留部分 `response` 和 `reason`。工具 JSON 无效现在使用该 typed error，替代
  `ValueError`。ToolAgent 将其转成 failed 结果，并跳过任务验证重跑。
- 公开 `ModelCallAttempt` 记录和实际终止字段写入 `ModelCallMetadata`。
  传输/HTTP 失败现在抛出 `dagent.providers.ProviderRequestError`，保留 `cause`、
  `metadata` 和可能存在的部分响应。Runner 沿用瞬态请求重试策略；OpenAI client
  自动重试被关闭，注入的 client 也如此。
- 路由、结果验证和上下文压缩同样由运行时重试瞬态请求失败。步数耗尽仍允许通过验证
  恢复，仅终止模型错误跳过验证。这些修复无需迁移。
- 无效 `/tokenize` 在 `auto` 下转为明确标注的 heuristic 计数，显式 `vllm` 则抛出
  `ProviderTokenCountError`。窗口来源区分配置值、服务端值、模型值和兜底值；
  131,072-token 兜底预算不是已验证的服务端能力。
- **迁移：**展示输出前检查 `result.status` 和 `result.error`；自定义 HTTP endpoint
  和测试替身应提供有效终止字段。捕获 typed provider error，而非原始 OpenAI 异常
  或工具 JSON 的 `ValueError`。`ModelTokenUsage` 字段现在允许 `None`，表示未知；
  明确返回的零保持为零，缺失 total 不再推算。新增审计字段是可选增量，旧记录无需
  schema 转换；严格解析序列化元数据的宿主需允许新增字段和可空 usage。
- 回归验证涵盖工具错误后的恢复、不可执行的推理调用文本、拒绝、流截断/缺终止信息、
  重试诊断和无效计数。参见[模型契约](model-context-and-reasoning.md)与
  [离线失败示例](../../examples/model_failure.py)。

### 发布验证与升级

- 使用 `pip install --upgrade dagent-ai==0.9.14` 安装。升级时按上述说明处理模型响应、
  typed provider error 和可空 token usage。
- 验证：1,367 项 Python/MCP 测试通过；wheel 和源码发行包构建、包元数据检查及
  `git diff --check` 通过。
- 跳过 3 项依赖环境的测试：2 项需显式启用的真实 MiniMax 测试，以及 1 项需要
  正在运行的 Docker daemon 的测试。

## 0.9.13

### 上传文件可编辑

- 会话上传和静态 DAG 上传在写入后立即以收到的 bytes 校验大小和 SHA-256；
  上传写入或校验失败抛出 `OSError`。不新增客户端摘要字段，不改变 HTTP 上传请求。
- 历史 `Attachment` 的大小和摘要仅记录上传时内容。修改、覆盖或删除工作文件
  不再因附件完整性校验导致等待审核或运行收尾失败。
- **行为变更：**续聊不再自动向新工作区复制历史上传附件或改写附件路径。
  持续编辑时请传入相同的 `workspace_path`，或显式迁移工作文件。
  已有附件若指向 `.runtime/history`，迁移对应工作文件时保留该相对路径。
  缺失附件由工具在实际访问时处理，不自动恢复。
- 原始版本由宿主独立快照保存。已有 backing-store 对象和历史记录不自动重写或删除。
  `ContentReference` 结果引用的完整性校验和恢复行为保持不变。
- 公开签名、附件字段及 conversation/checkpoint schema 版本保持不变，无需转换存量记录。
  对模型提示词做精确匹配的宿主需更新上传说明的预期文本。
- 回归覆盖上传损坏、文件编辑和删除、流式运行、审核重启、复用工作区续聊及结果完整性。
  参见[工作区指南](runner-and-configuration.md#编辑上传文件)与
  [可运行示例](../../examples/editable_uploads.py)。

### 发布验证与升级

- 使用 `pip install --upgrade dagent-ai==0.9.13` 安装。需要继续编辑文件的宿主必须
  复用 `workspace_path` 或显式迁移工作文件。
- 验证：1,300 项 Python/MCP 测试通过；wheel 和源码发行包构建、包元数据检查及
  `git diff --check` 通过。
- 跳过 3 项依赖环境的测试：2 项需显式启用的真实 MiniMax 测试，以及 1 项需要
  正在运行的 Docker daemon 的测试。

## 0.9.12

### 工具批量审核与编辑

- `tool.edit_file` 新增可选 `replace_all=False`；显式设为 `True` 时替换原文中全部
  不重叠的精确匹配。默认唯一匹配、换行及 BOM 行为保持不变，capability id 不变。
- Shell 预览由最多 200 行提高到 2000 行，仍限制为 100,000 字节；留存和模型 token
  预算保持不变。
- 工具轮在执行前整体预检，有待审项则整轮等待；兄弟调用保存在队列中，不再因审核
  标为 skipped。拒绝或普通工具错误后继续其他调用；必需存储失败和取消仍终止执行。
- 保留单项审核 payload 和 `approve/reject` 用法。宿主需支持批量 `capability_calls`，
  并可通过 `capability_decisions` 提交类型化 `CapabilityReviewDecision`。
  整批决定与逐项决定互斥；拒绝项改为发出 `capability.call.failed`，不再表现为成功事件。
- **Checkpoint 破坏性变更：**新 checkpoint 和 resolved plan 使用 V9，RunState 使用 V6，
  以 `pending_tool_batch` 替换 `pending_invocation`；ConversationState 仍为 V4。
  升级前完成待审运行。V8 及更早 checkpoint 明确拒绝且不转换；请使用原 SDK 完成，
  或重新启动运行。编辑工具新增参数也会改变冻结的 capability 指纹。
- SDK 与 API/WebUI 消费者应同步升级。不重写历史会话；继续使用 JSON 持久化，不新增
  数据库列。跨进程的审核认领仍由宿主负责。
- 验证覆盖混合决定、整轮等待、重启/游标恢复、边界重检、静态 Agent 节点、文件字节
  保留、shell 上限、API 持久化和界面逐项选择/完整参数。真实 Docker 测试依赖 daemon；
  本次不扩展嵌套 DAG 审核或跨节点聚合审核。


### 发布验证与升级

- 使用 `pip install --upgrade dagent-ai==0.9.12` 安装。升级前用原 SDK 完成旧版
  待审运行；本版无法恢复旧 checkpoint。API/WebUI 消费者需与 SDK 同步升级。
- 验证：Python 1,279 项通过、3 项跳过，前端 128 项通过；生产构建和空白检查
  通过，已验证浏览器审核交互及批量审核示例。


## 0.9.11

### 文件窗口与展示预算

- 文件展示区分源 EOF/窗口坐标与实际呈现字符区间。单条及总预算缩短后，续读游标
  均指向实际展示末尾。既有 retention 坐标仍描述源窗口；不改变 checkpoint 版本
  或全局预算默认值。
- 行窗口保留末尾 LF/CRLF。原始受限行读取使用 `[SOURCE_TRUNCATED]` 与字符续读，
  模型 `[TRUNCATED]` 表示展示缩短。可读结果文本有意变化，解析文本的宿主须更新
  预期，源数据优先使用类型化 retention；不重写既有保存结果。
- 工具说明及通用提示建议沿游标推进、避免重复区间，不新增自动补读、重试、恢复
  或执行去重。详见[工具结果说明](tool-result-recovery.md)。


### 最终请求推理可观测性

- `ModelCallMetadata.request_reasoning` 新增可选类型化摘要，统计最终 HTTP 请求的
  推理字段、条数、字符数及省略原因。原 `ContextUsage` 推理计数保持内部投影语义。
- 旧数据加载时 `request_reasoning=None`，表示未知而非零。沿用可选字段扩展契约：
  Checkpoint V8、RunState V5、ConversationState V4 不变，不转换或回填历史数据。
- 严格校验持久化或流式嵌套元数据的宿主，读取新数据前须接受新增字段或升级 SDK
  与解析器；不保证旧 SDK 能读取新记录。应协调消费者升级，避免回滚后用旧解析器
  读取新数据。不新增推理正文、完整请求或凭据日志。


### DeepSeek 推理字段映射

- Chat `auto` 对已确认的官方 DeepSeek V4 端点和模型发送 `reasoning_content`。
  显式配置、vLLM 与 Responses 行为保持不变，未知端点和模型仍保守省略。
- 不改变 active_run 边界和预算删推理策略，不承诺预算压力或跨 Run 历史下的
  完整协议合规。详见[推理说明](model-context-and-reasoning.md#deepseek-chat-工具推理回传)。
- 真实验收已通过：`api.deepseek.com`、`deepseek-v4-flash`、Chat Completions、
  `high` effort，共三次生成请求；一次工具循环完整回传 1 条、95 字符推理。
  auto 与显式 `reasoning_content` 请求消息一致，最终请求指标与请求体一致。
  此前 `low` 验收返回空推理，无法验证回传；示例现使用 `high`。这些结果证明
  请求携带且获得成功响应，不证明服务端使用推理或重复调用的原因。


### 正式版迁移与验证

- 使用 `pip install 'dagent-ai==0.9.11'` 安装新的不可变版本，并更新宿主依赖
  锁文件；不要向消费者复制 SDK 源码。
- 本正式版也包含此前 `0.9.10a0` 的 Tool 存储失败审计改进：公开
  `RunExecutionError`、完整先前 trace 和可选 `RunFailedData.result`。迁移方式
  见下方该版本条目。
- 从 0.9.9 升级还包含 0.9.10 对 `fast` 边界审核行为的有意变更；需要人工
  批准边界覆盖时，请显式选择 `careful`。
- 验证覆盖完整 Python/MCP 测试、离线公开 SDK 示例、wheel/sdist 构建和包元数据
  检查，1257 项通过、3 项跳过；有界 DeepSeek 验收结果见上文。MiniMax 实测
  和 Docker 测试仍依赖环境。

## 0.9.10a0 (0.9.10-alpha)

### Tool 结果存储失败审计

- 修复两次及以上验证重试后发生 Tool 存储失败时的审计遗漏：失败快照保留所有先前尝试的 trace。
- `RunFailedData.result` 新增可选 `RunResult` 字段，默认 `None`。
  使用严格 payload schema 的流消费者需要接受此新增字段。
  终态仍为 `run.failed`，原有错误消息和错误类型不变。
- Tool 必需结果存储失败时，`run()` / `resume()` 改为抛出公共异常
  `dagent.RunExecutionError`。原先导入、捕获内部 `ResultStorageError`
  的调用方应改为捕获 `dagent.RunExecutionError`，通过 `exc.result` 审计。
  该异常仍继承 `RuntimeError`，原异常通过异常链保留。
- 失败快照保留实际执行及结果留存审计，停止后续执行，不提供 checkpoint，
  包括审核恢复失败。DAG 失败结果和可恢复的文本存储告警行为保持不变。


### 验证与安装

- 验证覆盖完整 Python 测试（含 MCP）、wheel/sdist 构建及包元数据检查。
- 此版本为预发布。Python 将 `0.9.10-alpha` 规范化为 `0.9.10a0`，
  版本排序低于已发布的正式版 `0.9.10`，请显式安装：
  `pip install 'dagent-ai==0.9.10a0'`。
- 审计快照不会恢复丢失数据或回滚工具副作用；Workspace 发布和审计持久化仍由宿主负责。


## 0.9.10

### Fast 默认批准边界审核

- `fast` 现在表示所有可审核操作默认通过，包括工具和 DAG 的路径越界，不再暂停请求边界审核。
- 这是对默认授权行为的有意变更。如需 ToolAgent 越界必须人工批准，请改用 `careful`。
  shell 硬性拦截、能力可见范围以及操作系统、沙箱权限保持不变。

### 验证与已知限制

- 发布验证覆盖完整 Python 测试，以及 wheel/sdist 元数据检查。
- 两项真实 MiniMax 集成测试需显式启用，一项 Docker 集成测试需运行中的 daemon；本地跳过这三项。
- 自动批准不会启用不可用能力，也不会绕过命令硬限制、操作系统权限或沙箱隔离。

## 0.9.9

### 可恢复的工具输出

- 修复文件读取聚合结果误用子结果窗口元信息，以及缩短正文增加恢复提示时误判预算不足的问题。
- 工具结果总展示预算默认从 8192 提高为 16384 tokens，单条仍为 2048。
  需要旧预算时显式设置 8192；已有 checkpoint 保存的策略保持不变。
- 每条结果先保留状态、摘录和恢复提示，再分配剩余预算。展示截断可能保存低于
  256 KiB 阈值的文本。需要恢复时显式启用 `tool.read_file` 并允许读取结果目录；
  SDK 不自动扩大能力和边界。
- shell 改为有界内存采集，默认共用 64 MiB 可配置上限；超限继续执行并标明记录不完整。
  `read_file` 新增字符窗口，`grep`、`list_files` 新增条目分页。
- 保留元信息、正文引用、规划观察和摘要索引新增可选字段。新 SDK 支持原有 v4 checkpoint，
  不保证旧 SDK 能读取新字段。内部内置工具处理器改为返回 `ToolOutput`；公开 capability ID
  和结构化值形状不变。模型可见结果及观察文本格式是有意变更。
- 文本保存失败告警继续，不改变执行成功状态；必需值或产物保存失败阻止依赖执行。
  保存原文会增加磁盘占用，可能保留敏感输出；工作区生命周期由宿主负责。
  详见[工具结果恢复](tool-result-recovery.md)及离线示例。

### 上下文默认窗口与 DeepSeek 模型识别

- 未显式配置且无法发现模型上限时，SDK 默认窗口从 32,768 调整为 131,072 tokens（128K）。
  如需保持原上限，请显式设置 `context_window_tokens=32768`。已保存 checkpoint 的窗口不变。
- DeepSeek 官网 V4 Flash、Pro、Flash Vision Exp 模型按 2026-09-07 核对的官方文档，
  使用 1,048,576-token 窗口。`/models` 不返回长度，因此采用官网端点与模型 ID 匹配。
  第三方端点和未知模型不套用这些上限。
- 显式上限优先，但不能超过已知模型最大值。DeepSeek 自动计数采用启发式估算；显式选择
  vLLM 计数会报错。Context usage 新增可选的 `model_context_window_tokens`，记录官方模型
  上限；token 估算精度与模型上限识别相互独立。

### 验证与已知限制

- 发布验证覆盖完整 Python 测试以及 wheel/sdist 元数据检查。
- 真实 MiniMax 集成测试需显式启用；Docker 集成需运行中的 daemon。本地跳过这三项测试。
- 恢复依赖已保存的工作区和允许读取的文件工具；MCP 远端在 SDK 接收前已丢弃的数据无法恢复。
  磁盘配额、保留期限和清理由宿主负责；shell 采集上限按单次调用计算。

## 0.9.8

### 破坏性变更：扁平化 Provider reasoning 配置

- Python 中请将 `reasoning={"effort": "high", "capture": "field_and_tags"}` 改为
  `reasoning_effort="high"` 与 `reasoning_capture="field_and_tags"`；YAML 使用对应的
  两个扁平字段。旧嵌套 `reasoning` 对象会被拒绝，不提供兼容别名。
- `reasoning_effort` 控制模型生成，并映射到 Chat `reasoning_effort` 或 Responses
  `reasoning.effort`；`reasoning_capture` 只控制响应解析，默认值为 `field_and_tags`。
- `ContextPolicy.reasoning_replay` 不变，仍独立控制已保存 reasoning 的上下文回放。

### 验证与已知限制

- 发布验证覆盖完整 Python 测试、WebUI 测试与生产构建，以及 wheel/sdist 元数据检查。
- effort 级别是否生效仍取决于实际模型；私有 vLLM endpoint 必须暴露所选 reasoning
  能力，`reasoning_effort` 才会生效。

## 0.9.7

### 破坏性变更：统一私有 vLLM 模型上下文

- 内置 `Provider` 现在通过统一内部 request/response contract 支持私有 vLLM Chat
  Completions 与 Responses；SDK 中所有模型调用点都走这条路径。已有 custom
  `ChatProvider` 由明确的 Chat adapter 继续支持；公开类名 `Provider` 和
  `OpenAICompatibleProvider` 不变。
- `Provider.protocol` 可选 `auto`、`chat_completions` 或 `responses`。自动模式探测
  `/openapi.json` 和 `/version`，能力等价时优先 Responses；只有探测无结论时才 warning
  并使用 Chat。显式协议绝不跨协议 fallback，包括 POST 已失败之后。
- Responses 调用无状态：`store=False`，不使用 `previous_response_id`、encrypted
  reasoning content，也不持久化 provider item ID。
- 删除 `ReasoningConfig.enabled`，请从 Python/YAML 配置中移除。`effort` 现在类型化为
  `none|minimal|low|medium|high|xhigh|max`。同时删除 `budget_tokens`，现在会直接拒绝；
  只使用 `effort`。
- 删除 `ContextPolicy.keep_recent_turns`。请改用
  `reasoning_replay="none|active_run|all_runs"`，默认 `active_run`。压缩完全由 token
  驱动，并保留当前输入、未闭合工具链和最新步骤。
- `token_counting="auto|vllm|heuristic"` 控制 vLLM `/tokenize` 精确计数。
  `context_window_tokens=None` 使用探测到的 `max_model_len`；显式值覆盖自动值，但不能
  超过它。无法探测时 fallback 仍为 32,768。
- 删除 `output_reserve_tokens`。改用可选的 `max_output_tokens`，它既减少输入容量，也会
  作为真实生成上限发送。这不是一对一改名；留空表示不发送输出限制。
- 上下文压缩默认在可用输入容量的 80% 触发，以最近 16% 历史为保留目标，摘要最多
  8,192 tokens，并独立使用 `compaction_reasoning_effort="low"`。
- 新 checkpoint 使用 schema V8、RunState V5 和 ConversationState V4。旧 checkpoint
  会被拒绝，不提供转换或兼容 shim。升级前应完成 pending review。

wire 示例与完整选择/回放策略见[模型上下文与推理](model-context-and-reasoning.md)。

### 验证与已知限制

- 发布验证覆盖完整 Python 测试、WebUI 测试与生产构建，以及 wheel/sdist 元数据检查。
- 自动能力与上下文窗口探测依赖私有 vLLM 暴露 `/openapi.json`、`/version` 和
  `/tokenize`。无法探测时，会采用文档说明的 warning、协议选择、token estimator 与
  32,768-token 上下文 fallback。

## 0.9.6

### 破坏性变更：由 Agent 拥有单一执行上限

- `ToolAgent`、`AutoAgent` 和 `DagAgent` 现在统一只暴露一个 `max_steps` 字段，字面默认值
  为 `888`。`ToolAgent` 统计本地 tool-loop iterations，`DagAgent` 统计 dynamic DAG
  cycles，`AutoAgent` 把该值应用到 router 实际选择的执行引擎。Provider 重试、validation
  重试和 context compaction 不消耗 agent steps。
- 将 `DagAgent(max_cycles=n)` 改为 `DagAgent(max_steps=n)`。删除
  `AutoAgent.max_cycles`；其已有 `max_steps` 现在也会限制 dynamic DAG route。这是有意的
  公开 API 破坏，不提供 alias。
- `Runner.run(...)` 和 `Runner.stream(...)` 不再接受 `limits=`；`ExecutionLimits` 和
  `ExecutionLimitExceeded` 不再公开导出。请删除相关 import，并把局部执行上限移到目标
  agent。静态 `Dag`/`DAGSpec` run 没有 root-wide operation limit；Map 和 Loop 的结构
  上限保持不变。
- `agent.*` capability 只接受 `prompt` 和 `reference_content`，不再接受调用级
  `max_steps`。请改为配置已注册的 `ToolAgent.max_steps`。旧持久化 DAG node arguments
  仍可读取和执行，其中的旧 `max_steps` 会被忽略并发出 `DeprecationWarning`。
- `ExecutionUsage` 继续作为 model turns 和 capability calls 的累计 telemetry。Review
  resume 会恢复并继续累计，新 conversation run 从零开始，但这些计数不再执行 budget。
- 新 checkpoint 使用 schema V6，并为 agent run 保存单一 `max_steps`；静态 DAG plan 不保存
  root step 值。V4/V5 checkpoint 仍可读取和恢复：其中的全局 limits 会被忽略并发出
  `DeprecationWarning`；tool 的 `max_tool_steps` 或 dynamic DAG 的 `max_dag_cycles` 会映射为
  有效局部上限；成功 resume 后输出 V6。
- 如果 V4/V5 checkpoint 中已注册的子 agent 使用了原来的默认
  `ToolAgent.max_steps=8`，则该 run 剩余的每次 resume 都必须把这个子 agent 显式固定为
  `max_steps=8`。升级后省略该值意味着 `888`；Runner 会返回明确的迁移错误，而不会静默
  改变执行语义。新 run 可以使用默认值 `888`。
- 内置 API 和 WebUI 继续在可复用子 agent preset 上保留 `max_steps`，新建 preset 的默认值
  改为 `888`；agent-node capability 表单不再提供调用级步数覆盖。

### 新增：活跃根 ToolAgent run 的协作式 steer

- `await Runner.steer(run_id, input)` 可以为活跃根 `ToolAgent` loop 排队文本指令，并返回
  `SteerReceipt`。`run`、`stream`、`resume` 或 `resume_stream` 正在执行时都支持同样行为。
- `AutoAgent` 仅在 route 解析为 `tool` 后支持 steer。静态/动态 DAG、validation 阶段和
  awaiting-review 阶段都会拒绝 steer；在 review 门上仍应使用 review feedback。
- 类型化 stream 新增 `steer.queued`、`steer.applied` 和 `steer.discarded`。队列按 FIFO
  处理，上限为 32 条。已经开始的模型/capability 调用不会被中断；尚未开始的同批工具调用
  会被跳过。
- Steer 本身没有给 `RunState` 或 `RunCheckpoint` 增加字段。Host 如需暴露 steer，必须持有
  同一个进程内 `Runner`；排队消息有意保持临时状态，不会写入 checkpoint。本 Unreleased
  章节中单独说明的 V6 checkpoint 迁移仍然适用。

## 0.9.5

### 变更：可观察的 DAG 设计 provider 流

- `Runner.design_dag(...)` 新增可选的同步 `on_event` callback。传入时会消费 provider 的
  真实流，并通过现有 `RunStreamEvent` 报告 response 和 validation 事件。结构化候选 JSON
  不会作为 content delta 暴露，等待返回的 `DAGDesignResult` 仍是唯一终态值。不传 callback
  时保留 0.9.4 的 `provider.chat` transport 行为。
- 省略 `agent` 时，设计现在使用专用内置 `dag_design` profile，不再使用面向执行的
  `dag_agent` profile。如需保留旧 prompt，可传
  `DagAgent(planner_profile="dag_agent")`；也可传显式自定义 profile。
- 返回的设计 conversation 现在把自然 summary、answer 或确定性失败说明保存为可见
  assistant content，不再保存 provider 原始结构化 JSON。不需要 schema 或持久化迁移；
  已有 conversation 值仍可作为合法输入。
- 设计专用 `dag_design` profile 仍可由 `Runner.design_dag(...)` 加载，但内置 host 不会
  将它作为可执行的 `agent.dag_design` capability 发布或接受。

## 0.9.4

### 新增：中立的非执行型 DAG 设计

- `Runner.design_dag(...)` 现在可以根据自然语言创建、修改、检查或解释完整的类型化
  `DAGSpec` 候选。带 tag 的结果变体包括 `DAGDesignProposal`、`DAGDesignNoChange`、
  `DAGDesignAnswer` 和 `DAGDesignFailure`。
- `DAGDesignSelection` 携带可选的选中 node ids。每种结果都包含可继续使用的
  `ConversationState`、provider 可用时的 `ModelTokenUsage`、请求 `ContextUsage`，以及
  结构化 `DAGDiagnostic`。
- `inspect_dag_spec(...)` 提供确定性 diagnostics，同时保持现有
  `validate_dag_spec(...)` 异常 contract 不变。

### 行为和兼容性

- 设计调用使用正常的 Runner catalog 和可选 `DagAgent` scope。候选中的 capability kind、
  risk 和 boundary 始终由 catalog 值覆盖；未知、disabled 或超出 scope 的 id 会 fail closed。
- 设计调用只调用 chat provider。它不会创建 Run、review、checkpoint、workspace artifact
  或 capability result，也绝不会调用 capability handler。现有 `Runner.run(...)` 行为不变。
- 修改会返回完整候选；语义未变时保留稳定的 node 和 invocation id，并保持未改边的字段与
  顺序。`DAGEdge` 不增加 id 或 layout 字段。
- 不需要数据或配置迁移。持久化、revision、semantic diff、部分采纳、layout、policy 和
  audit 仍由 host 负责。

### 变更：已批准越界路径可在同一 run 内复用

- 可审核的 boundary violation 现在包含规范化后的 `payload.boundary_paths`。批准后只会授权
  这些已报告路径供同一 run 的后续 tool-agent 调用使用，因此 invocation id 改变不会让同一路径
  重复审核。
- 不同路径仍需审核；该授权不会成为 user、project 或跨 run 策略，硬性 boundary 拦截仍不可放行。
- `RunState` 和 `RunCheckpoint` schema version 不变。新 checkpoint 通过既有 invocation
  boundary 携带授权；不含 `boundary_paths` 的旧 checkpoint 继续保持单 invocation 批准语义。

### 变更：不绑定项目的静态编排运行

- 内置 API/WebUI 现在把已保存静态 DAG 视为可复用定义，而不是 project 或 conversation
  资源。每次调用 `POST /saved-dags/{dag_id}/run/stream` 都会创建新的 run id 和隔离的
  `.dagent/projects/_runs/<run_id>/workspace`。
- 新静态 run 不获取 conversation lock；run 记录中的 `project_id`、`conversation_id` 均为
  null，历史仍按 `saved_dag_id` 分组。
- 归档 saved DAG 会删除其分组运行历史和隔离的 run workspace；存在 queued/running run
  时返回 `409`，需等待运行结束。
- 静态 review 通过 `POST /reviews/{review_id}/resume` 恢复，使用已持久化的
  `RunCheckpoint` 和该 run 的专属 workspace；API 或 `Runner` 重启后语义保持确定。

### 本地 API 与存储兼容性

- `POST /saved-dags` 不再接受 `project_id`，saved-DAG 响应也不再包含该字段；
  `GET /saved-dags` 不再按项目过滤。
- `POST /saved-dags/{dag_id}/run/stream` 不再接受 `project_id` 或 `conversation_id`，只发送
  可选的 `graph_input`。
- SQLite migration version 2 会把旧 `saved_dags.project_id` 列设为 null，从而解除已有定义
  的项目绑定；新数据库不再创建该列。删除项目也不再删除 saved DAG 定义或其上传输入。
- 已存在的、基于 conversation 的静态 run 和 pending review 仍可读取，并可通过原来的
  conversation/project 路由恢复。该兼容路径只服务已持久化 run，不用于新静态 run。
- 这些是内置本地 API/WebUI contract 的变化；公开 Python SDK、`DAGSpec`、`RunState` 和
  `RunCheckpoint` schema/version 均不受本次修改影响。

### 迁移步骤

- 从 saved-DAG 创建请求中移除 `project_id`。
- 从 saved-DAG 运行请求中移除 `project_id` 和 `conversation_id`；通过
  `GET /saved-dags/{dag_id}/runs` 获取该定义的运行历史，而不是按 conversation 分组。
- 新静态 run 的 review 使用无项目 review endpoint 恢复；不要为新运行创建静态
  conversation 或 orchestration session。

## 0.9.3

### 新增

- 静态 DAG 输入 artifact 现在暴露 `artifact.files`：它是从当前 run 的
  `artifact_uploads` 物化出的、确定顺序且 JSON-safe 的 `ArtifactFileRef` 列表。条目带有
  相对 workspace 的 `path`、`name`、`size` 和调用方可选提供的 `media_type`。
- `ArtifactFileRef` 和 `ArtifactFileManifest` 成为公开 SDK contract。
  `MapNode(over=artifact.files, ...)` 可直接通过 `dagent.item` 处理当前文件条目。

### 行为和兼容性

- 该列表是上传时快照，不是 workspace 扫描。空的可选输入解析为 `[]`；checkpoint resume
  时，之后写入的文件或其他 run 的文件不会出现。
- 物化会拒绝不安全文件名、目录穿越、重复目标、经 symlink 的上传路径、超过 256 个文件、
  单文件超过 25 MiB 或总量超过 100 MiB。现有 `artifact.path`、`artifact.paths` 和绝对
  artifact expression 语义不变。

### Checkpoint 版本与兼容性

- 新 Run 生成 `RunState` V4，以及 `ResolvedRunPlan` / `RunCheckpoint` V5，以持久化权威的
  输入文件快照。
- 包含 V3 `RunState` 的既有 V4 checkpoint 仍可恢复。它们显式拥有空输入文件清单；resume
  不会扫描 workspace，也不会从 workspace 推断文件。一次成功恢复后的结果会生成新的 V5
  checkpoint。
- 其它版本组合仍然无效。特别是 V3 state 不能声称包含输入文件清单，SDK 也不会为旧
  checkpoint 透明地制造清单。

### 迁移步骤

- Host 可以继续恢复已持久化的 V4 checkpoint。成功 resume 后应持久化返回的 V5 checkpoint；
  所有新 Run 均使用 V5。
- 对文件输入，声明目录 artifact（例如 `inputs/workflow_input_files/`），并调用
  `Runner.run(..., artifact_uploads={artifact_id: [ArtifactUpload(...)]})`。消费
  `artifact.files`、如 `artifact.files[0].path` 的条目字段，或对列表使用 map。不要扫描
  run workspace 来重建该 contract。

### 验证与已知限制

- `uv run --extra dev pytest tests/test_artifact_file_manifests.py`
- `uv run --extra dev pytest`
- `artifact.files` 适用于接受 `artifact_uploads` 的静态 `Dag` 和 `DAGSpec` run；它不会新增
  workflow-start protocol，也不会改变 `StartNodePayload`。

## 0.9.2

### 新增

- 静态 DAG 中顶层、直接的 `Node(..., target=ToolAgent(...))` 现在会对其内部工具调用复用
  既有的 `ToolAgent` 审核和恢复流程。`review="careful"` 会让中、高风险内部工具暂停等待
  审核；任何策略下，boundary 越界都可以暂停，以请求仅针对该 invocation 的 boundary override。
- 静态 DAG Agent 审核 checkpoint 会持久化挂起的节点 invocation 和内部 tool-agent state，
  可由兼容的新 `Runner` 恢复。直接 Agent 的配置会写入 fingerprint，因此 profile、限制、
  策略、skill scope 或内部工具范围变更时，不会悄然改变恢复后的运行语义。
- WebUI 现在会显示这类静态 DAG 审核，在作出决定前保持 run 为 `awaiting_review`，并可在没有
  独立 conversation-state record 的情况下恢复已保存的静态 DAG。
- `dev` extra 现在包含 `pip`，所以 `uv sync --extra dev` 和 `uv run --extra dev` 会为开发流程
  提供 `python -m pip`。

### 行为与兼容性

- 普通静态 capability node（包括高风险 node）仍由 DAG 作者直接授权，不会新增审核弹窗。
- 只支持顶层直接 Agent capability node。`MapNode`、`Subgraph` 或 `LoopNode` 内的 Agent，
  以及会暴露另一 Agent 的已注册 Agent，都会在执行前被拒绝，因为其嵌套进度尚不能安全恢复。
- 批准和拒绝会继续同一个内部 `ToolAgent` conversation；拒绝不会执行待审工具，而是作为反馈
  返回给模型。

### 破坏性变化

- 无。

### 迁移步骤

- 将 `dagent-ai` 从 `0.9.1` 升级到 `0.9.2`；不需要迁移数据或配置。
- 需要在项目环境中运行 `pip` 的贡献者应执行 `uv sync --extra dev` 来刷新环境。

### 验证与已知限制

- `uv run --extra dev --extra mcp --frozen pytest`
- `npm --prefix web test`
- `npm --prefix web run build`
- `uv build`
- `uv run --with twine python -m twine check dist/*`
- `git diff --check`
- 静态 Agent 审核有意暂不支持 `MapNode`、`Subgraph` 或 `LoopNode` continuation，也不会改变
  dynamic DAG 语义。

## 0.9.1

### 变更

- Tool-loop system prompt 现在会为最终解析出的 skill scope 注入确定性的路由元数据。
  用户显式指定或与 description 明确匹配的技能会通过 `skill.view` 加载；完整
  `SKILL.md` 正文仍按需读取。
- 完整名称和 description 条目使用 8,000 字符预算；之后的仅名称条目使用独立的
  2,000 字符预算。必要时会报告省略数量，并以 `skill.list` 作为完整目录回退。
- Skill 路由条目使用紧凑 JSON array：完整条目为 `[qualified_name, description]`，
  仅名称回退为 `[qualified_name]`。

### 行为与兼容性

- `skills=None`、`skills=[]` 和显式 skill filter 保持已发布的可见性语义；request、
  checkpoint、配置和 capability id shape 均未改变。
- Qualified name 使用稳定排序；会话中选择范围和 skill metadata 不变时，system prompt
  也保持不变。
- 索引应用于 tool loop 和绑定技能的子 agent；dynamic DAG planner prompt 保持不变。

### 破坏性变化

- 无。

### 迁移步骤

- 将 `dagent-ai` 从 `0.9.0` 升级到 `0.9.1`；不需要迁移数据或配置。
- 对 tool-loop system message 做精确快照的 host，需要在最终解析出的 skill scope 非空时，
  更新快照以包含确定性的 `Available Skills` 区块。

### 验证与已知限制

- `uv run --extra dev --extra mcp --frozen pytest`
- `uv run --extra dev --frozen ruff check dagent api tests`
- `uv build`
- `uv run --with twine python -m twine check dist/*`
- `git diff --check`
- Dynamic DAG planner prompt 有意不接收业务 skill 索引；绑定 skill 的 tool 子 agent 会在
  执行时收到自己最终解析出的索引。

## 0.9.0

### 新增

- 静态 DAG 和动态 planner 生成的 DAG 现在可以使用一等 `ConditionNode` 和 `Case`
  builder contract，实现有序、互斥的 IF/ELIF/ELSE 路由。
- `DAGEdge.branch` 把条件节点声明的 branch 连接到下游节点。一个选中 branch 可以 fan out
  到多个目标；选中但未连线的 branch 会正常结束该路径。
- `all_of`、`any_of` 和 `not_` 提供结构化、短路求值的布尔 value expressions，不引入
  script evaluation。
- Condition 执行会把 `{"branch": ...}` 记为节点 value，并把 `selected_branch` 写入
  trace node。
- Typed planner、builder-source planner、本地 FastAPI saved-DAG contract，以及 WebUI
  静态/动态编辑器都支持 condition node 和 branch edge。

### 变更

- `when` 继续作为普通边的简单独立 gate，不再用它模拟互斥分支选择。
- Condition 节点的出边必须声明该节点已有的 branch。其他 source 不能使用 `branch`，同一
  edge 也不能同时声明 `branch` 和 `when`。
- 本地 API 继续接受已发布的、没有 `type` 的 capability node request shape；新序列化的
  saved DAG 会写入规范的 `type: "capability"` discriminator。

### 行为与兼容性

- 现有 `Node`、`MapNode`、`LoopNode` 和 `add_edge(..., when=...)` workflow 保持原行为。
- Condition cases 按声明顺序检查，只选择一个 branch id；没有 case 匹配时使用必填的
  `default_branch`。
- Case 内的 node-output reference 仍要求显式上游 edge；branch 声明不会推断依赖。

### 破坏性变化

- 没有删除现有 Python builder call。使用穷举 JSON union decoder 的 host 在消费 0.9.0
  产生的 DAG 前，必须支持 `payload.type == "condition"`、可选 `DAGEdge.branch` 和可选的
  trace-node `selected_branch`。

### 迁移步骤

- 将 `dagent-ai` 从 `0.8.x` 升级到 `0.9.0`。
- 依赖上限低于 0.9 的 Enterprise host 需要更新范围，例如
  `dagent-ai>=0.9.0,<0.10.0`。
- Workflow UI 应从 condition node 声明的 handle 创建 branch edge；`when` 只保留为现有
  普通边 gate。

### 验证与已知限制

- `uv run --extra dev pytest`
- `npm --prefix web test`
- `npm --prefix web run build`
- `git diff --check`
- Condition node 有意只支持结构化表达式，不支持任意 script。
- 本版本不新增独立的 LLM、HTTP request 或 human-input node contract。

## 0.8.7

### 新增

- 本地 FastAPI backend 的 `UserDAG` 请求 contract 现在接受 JSON `output` value 或
  expression，并通过公开 `Dag.output` builder contract 传入 SDK。直接或已保存的静态
  DAG run 因此可以通过 `RunResult.output_value` 返回解析后的结构。
- Saved DAG 的创建、读取和更新流程会在现有 `spec_json` 文档中保留声明的 output。

### 变更

- `Runner(...)` 和 `Runner.from_config(...)` 现在默认使用
  `workspace=Path.home() / ".dagent"` 和 `runtime_directory=".runtime"`。
- 显式传入的值保持原有行为。`runtime_directory` 仍必须是 runner 或 run workspace 内的
  安全相对路径。

### 行为与兼容性

- 没有 `output` 的现有 saved DAG 文档会以 `output=None` 加载；不需要 API 数据库迁移或
  stored-spec 转换。
- 已显式传入运行路径的 host 会保留完全相同的存储布局。本地 FastAPI backend 继续显式
  传入自己的路径。
- `output_text` 和非静态 result 行为保持不变。持久化的 `run.finished` event 包含
  `output_value`；run summary 仍只直接暴露 `output_text`。

### 破坏性变化

- 无。

### 迁移步骤

- 将 `dagent-ai` 从 `0.8.6` 升级到 `0.8.7`。不需要迁移数据或配置。
- 希望由 SDK 管理本地存储的应用可以省略其中任意一个或两个运行路径参数。

### 验证与已知限制

- `uv run --extra dev --extra mcp --frozen pytest`
- `uv run --extra dev --frozen ruff check dagent api tests`
- `uv build`
- `uv run --with twine python -m twine check dist/*`
- `git diff --check`
- 本地 WebUI 尚未提供声明静态 DAG output expression 的编辑器，run summary 也未直接投影
  `output_value`。

## 0.8.6

### 修复

- 使用 Pydantic 生成的 alias schema 验证 graph input 时，现在会按字段 alias dump
  Pydantic model。合法的 aliased model instance 不再在静态 run 前被错误拒绝。
- Subgraph 的 resolved input 以及 loop body 的每次迭代 input，现在都会在执行 child
  capability 前依据内嵌 `DAGSpec.input_schema` 验证。
- `RunStreamEvent.model_validate(...)` 现在根据 event envelope type 选择精确的 data
  model。即使 `response.started`/`response.finished` 或 capability completed/failed
  具有相同 payload shape，也会 round-trip 为正确的公开类型。

### 行为与兼容性

- 内嵌 input 验证失败继续使用现有 `DAGInputValidationError` contract；所属静态 DAG
  node 会失败，child capability 不会执行。
- Input validation 仍不会修改 value 或应用 JSON Schema default。`RunResult`、event
  envelope、checkpoint 和 review 行为保持不变。

### 破坏性变化

- 无。

### 迁移步骤

- 将 `dagent-ai` 从 `0.8.5` 升级到 `0.8.6`。不需要迁移数据或配置。

### 验证与已知限制

- `uv run --extra dev --extra mcp --frozen pytest`
- `uv run --extra dev --frozen ruff check dagent tests`
- `uv build`
- `uv run --with twine python -m twine check dist/*`
- `git diff --check`

## 0.8.5

### 新增

- `validate_dag_spec(...)` 现在会检查每个 `DAGSpec.input_schema` 是否为有效且
  self-contained 的 JSON Schema Draft 2020-12 文档。
- `validate_dag_input(spec_or_schema, graph_input)` 会在静态执行前验证实例。实例不合法时
  抛出公开的 `DAGInputValidationError`，其中包含实例路径和 schema 路径。
- `RunResult.output_value` 暴露静态 `DAGSpec.output` 的精确解析值，包括 scalar、list 和
  object。序列化 result 与 `run.finished` event 都包含该字段。

### 行为与兼容性

- 无效静态 graph input 会在创建 workspace、执行 capability 或发送 `run.started` 之前被
  拒绝。验证不会修改输入，也不会应用 JSON Schema default。
- SDK schema 不限制顶层必须是 object，也不限制只能使用某一种 local reference 写法。
  只要引用资源内嵌在同一文档中，任意 Draft 2020-12 schema 都可以使用。
- `output_text` 的格式保持不变。非静态 run 的 `output_value` 为 `None`；静态 checkpoint
  仍通过 run trace 携带解析值。

### 破坏性变化

- 无。

### 迁移步骤

- 将 `dagent-ai` 依赖升级到 `0.8.5`。
- 需要结构化静态输出的 consumer 可以读取 `result.output_value`；现有 consumer 可以继续
  原样读取 `result.output_text`。

### 验证与已知限制

- `uv run --extra dev pytest`
- `git diff --check`
- JSON Schema reference 必须能从 schema 内嵌资源中解析；SDK 在验证期间不会获取外部
  schema。

## 0.8.4

### 修复

- 内置 `conversation` profile 不再介绍 `dag_agent`，也不再包含 DAG orchestration
  指令。它现在只保留 bounded tool loop 所需的通用直接回答与 tool selection 规则。

### 行为与兼容性

- `AutoAgent` 仍默认使用 `profile="conversation"` 与
  `planner_profile="dag_agent"`。独立 router prompt 继续选择 tool 或 DAG 路径；
  `ToolAgent` 和 `DagAgent` 的执行语义不变。
- 这是仅修改提示词的 SDK 修复，没有 API、schema、capability id 或配置 shape 变化。
- 现有 V4 checkpoint 仍可恢复，并继续使用其中冻结的原始 profile。升级后需要启动新 run
  才会使用修订后的内置 profile。

### 破坏性变化

- 无。

### 迁移步骤

- 将 `dagent-ai` 依赖升级到 `0.8.4`。不需要数据转换或 host 侧配置变更。
- 下游 host 应消费已发布的 SDK profile，不应复制私有替代版本。

### 验证与已知限制

- `uv run --extra dev --extra mcp --frozen pytest`
- `uv run --extra dev --frozen ruff check dagent tests`
- `uv build`
- `uv run --with twine python -m twine check dist/*`
- `git diff --check`
- 此变更仅适用于内置 `conversation` profile。自定义 profile 以及已冻结 profile 的
  checkpoint 保持不变。

## 0.8.3

### 新增

- `Runner(extra_system_prompt=...)` 可以在 Agent Profile 和 Runtime Context 之后、
  动态 tool、capability catalog 与 DAG schema 内容之前，统一追加一段字面指令。
- 该提示词适用于 `ToolAgent`、AutoAgent 实际选择的 Tool 或 DAG 路径、DAG 初始规划
  与 replan，以及 registered agent。
- `ResolvedRunPlan` 和 `RunCheckpoint` 会冻结当前 run 的初始提示词，因此 review
  续跑不受 Runner 后续配置变化影响。

### 行为、兼容性与迁移

- `None` 会保持原有模型提示不变。对于 resolved plan 尚无此可选字段的现有 V4
  checkpoint，fingerprint 保持兼容，仍可直接恢复。
- 配置值必须是去除空白后仍非空、且不超过 16,384 个字符的字符串。SDK 按字面注入，
  不执行 Jinja、targets 或模板展开。
- 该提示词只影响模型指令，不会改变 capability 可见性、boundary、review 要求或
  workspace 权限。
- `ValidatorAgent`、`FeedbackLearnerAgent` 和 AutoAgent 的路由分类器不会收到该提示词。
- 此 patch release 没有 breaking API 或 schema 变化，也不需要迁移动作。

### 验证与已知限制

- `uv run --extra dev --extra mcp --frozen pytest`
- `uv run --extra dev ruff check dagent tests/test_agent_sdk_public_api.py tests/test_prompt_builder.py tests/test_run_checkpoint_budget.py`
- `uv build`
- `uv run --with twine python -m twine check dist/*`
- `git diff --check`
- 静态 DAG 执行没有 planner prompt；但静态 DAG 中的 registered-agent 节点仍会收到
  Runner 提示词。

## 0.8.2

### 修复

- Dynamic DAG review continuation 在执行失败并重规划到下一个审核边界时，现在会推进
  `ConversationState.revision`，即使可见 conversation items 未改变。
  `RunResult`、`RunState` 和 `RunCheckpoint` 会暴露同一个替换 conversation 快照。
- Planner model-thread revision 现在从前一个状态版本递增，不再根据 item 数量生成。

### 兼容性与迁移

- 此 patch release 没有 breaking API 或 schema 变化。
- Host 应继续执行严格的 revision compare-and-swap 及 duplicate/stale rejection，不要为
  0.8.1 增加 equality fallback。
- 现有 V4 review checkpoint 和 V3 conversation 可在 0.8.2 上直接恢复，无需转换。

### 验证

- `uv run --extra dev --extra mcp --frozen pytest`
- `uv build`
- `uv run --with twine python -m twine check dist/*`
- `git diff --check`

## 0.8.1

### 破坏性变更

- `Runner(...)` 和 `Runner.from_config(...)` 现在必须显式接收 `workspace` 和
  `runtime_directory` 关键字参数。SDK 不再隐式选择或创建 cwd-relative `.dagent`
  workspace。
- `runtime_directory` 是 runner 或 run workspace 内的安全相对路径。绝对路径、带 drive
  的路径、空路径、`.` 和 `..` 段都会被拒绝。
- 删除 `ResultStoragePolicy.internal_directory`。该 policy 现在只控制
  `max_inline_bytes`；所有 SDK 私有路径由 runner 统一拥有。
- `ResolvedRunPlan` 和 `RunCheckpoint` 升级到 schema version 4，并冻结
  `runtime_directory`。V3 checkpoint 会直接拒绝，不提供转换。
  `ConversationState`、`ContentReference` 和 `RunState` 仍为 schema version 3。

### 存储布局与模型上下文

- conversation backing resource 位于
  `<workspace>/<runtime_directory>/conversations`；
- 外置 tool/MCP 结果位于 `<run-workspace>/<runtime_directory>/results`；恢复到新 run
  的资源位于 `<run-workspace>/<runtime_directory>/history`；
- 这些私有目录按需创建。构造 runner、纯文本轮次和小型内联结果不会创建它们；
- continuation 会先校验并复用当前 workspace 相对路径下仍可访问的资源，只有路径缺失时
  才从 conversation backing store 恢复；
- 模型输入会包含经过预算限制和去重的外置 content、value 与 MCP artifact 引用。引用
  包含完整相对路径、媒体类型、字节数和摘要，并计入 tool-result token budget；不会暴露
  绝对路径或 conversation backing-store 路径。

### 迁移

由 host 选择两个位置，并在每个 runner 上显式传入：

```python
runner = dagent.Runner(
    workspace="agent-workspace",
    runtime_directory=".runtime",
    provider=provider,
)

runner = dagent.Runner.from_config(
    "config.yaml",
    workspace="agent-workspace",
    runtime_directory=".runtime",
)
```

把旧的结果目录选择从 `ResultStoragePolicy` 移到 runner：

```python
# 0.8.0
policy = dagent.ResultStoragePolicy(
    max_inline_bytes=64 * 1024,
    internal_directory=".dagent/results",
)

# 0.8.1
runner = dagent.Runner(
    workspace="agent-workspace",
    runtime_directory=".dagent",
    provider=provider,
    result_storage_policy=dagent.ResultStoragePolicy(
        max_inline_bytes=64 * 1024,
    ),
)
```

若要精确复现旧 cwd 布局，使用
`workspace=".dagent", runtime_directory=".dagent"`。目录迁移由 host 负责，SDK 不会
自动移动文件。升级前应完成、拒绝或取消仍在等待的 V3 review。只要引用文件或 runner 的
conversation backing resource 仍可访问，V3 conversation 可以继续使用。

如果私有 runtime 数据只需驻留内存，请把所选 workspace 或 runtime 子树挂载到 tmpfs。
SDK 不会另行维护第二套内存存储实现。

### 验证

- `uv run --extra dev pytest`
- `uv build`
- `git diff --check`

## 0.8.0

### 修复

- 内置 API 和 WebUI 已使用 0.8 `input`/`ConversationState` contract，完整持久化
  review checkpoint，并通过原子 claim 防止重复 resume。
- conversation 保留的附件以及外置 tool/MCP 结果，在下一轮使用新的 run workspace
  时仍然可访问。
- compactor 输出严格遵守 token budget；审核后的工具失败保持 failed 状态；只有带类型
  provenance 的外置结果才会被解释为 `ContentReference`。
- SQLite 升级会显式标记 pre-V3 conversation，并以 HTTP 409 拒绝，而不是尝试解析旧
  run state。
- OpenAI-compatible 流式 usage metadata 改为显式启用，使拒绝 `stream_options` 的
  endpoint 继续可用。
- API/Web model record 会保留每个模型的 context window 和 output reserve；review
  checkpoint 在多次审核门之间继续使用冻结限制。
- 静态 DAG map 输出在父 trace 中保持外置，DAG trace 会保留 value 和诊断字段标准化
  后的类型化引用。
- capability handler 异常会记录为 failed 工具结果和 failed trace node。

### 破坏性变更

- Agent run 现在接收 `input="..."` 和可选的有类型
  `conversation=ConversationState`；原始 `messages=` 参数已删除。
- 普通跨 run continuation 不再接收 `state=` 或 `checkpoint=`。下一轮应传入
  `result.conversation`。
- 审核 continuation 必须使用
  `resume(decision, checkpoint=result.checkpoint)`；state-only resume 和内存
  fallback 已删除。
- `RunState`、`RunCheckpoint` 和 `ResolvedRunPlan` 使用 schema version 3。
  V1/V2 payload 会被拒绝，runtime 不提供转换层。
- 删除 `RunResult.messages`、`RunState.internal_messages` 和
  `RunState.input_message_count`。
- 删除 `Provider.strip_thinking`。推理捕获由 `reasoning.capture` 控制，并与可见回答
  分开保存。
- OpenAI-compatible provider 返回非法 JSON 或非对象 tool-call arguments 时会明确
  失败，不再静默转换为空参数对象。

### 新增

- 与 provider 无关的 `ConversationState`、`UserMessage`、`AssistantMessage`、
  `ToolResultMessage`、`ToolCallItem`、`Attachment`、`ContextSummary` 和
  `ContentReference`。
- tool agent、DAG planner、router、validator 和注册子 agent 共用统一上下文组装器；
  每次调用前统一计算 system prompt、schema、历史、摘要和工具结果预算。
- 模型摘要及明确的确定性 fallback、单个/总工具结果限制、调用前
  `ContextWindowExceeded`、类型化 context usage 和压缩流事件。
- assistant 审计 item 上的 reasoning 和 provider token usage；reasoning 永不回放。
- 大型文本和二进制工具/MCP 结果会原子写入 run workspace，并使用 SHA-256 引用。
- review checkpoint 会冻结 capability definition 指纹，并在执行获批 tool/MCP call
  前完成校验。

### 迁移

```python
# 0.7
messages = [{"role": "user", "content": "记住蓝色。"}]
first = await runner.run(agent, messages=messages)
messages += first.messages
messages.append({"role": "user", "content": "什么颜色？"})
second = await runner.run(agent, messages=messages, state=first.state)

# 0.8
first = await runner.run(agent, input="记住蓝色。")
second = await runner.run(
    agent,
    input="什么颜色？",
    conversation=first.conversation,
)
```

Host 必须为待审核 run 持久化完整 V3 checkpoint，并为聊天 continuation 持久化完整的
有界 `ConversationState`。参见 [0.8 Host 迁移](host-migration-0.8.md)。

## 0.7.6

### 新增

- Profile-backed 模型调用的 system prompt 现在会收到动态 `Runtime Context` 段，
  其中包含解析后的 workspace root，并要求相对文件路径从该目录解析。`Runner` 会把
  run workspace 传给 tool agent、动态 DAG planner、注册到 DAG 的子 agent 和结果
  validator，同时不修改 Profile Markdown。
- 底层 `ProfiledAgent`、`ValidatorAgent` 和 `FeedbackLearnerAgent` 调用新增可选
  `workspace_path`，用于生成相同的 prompt context。

### 改变

- 注册到 DAG 的子 agent 改为使用共享 PromptBuilder 的 workspace context，不再在
  DAG context 中维护单独的 workspace 行。Profile 内容保持不可变，也不会被当作模板。

### 迁移

- `Runner` 管理的 agent 无需迁移。显式传入的
  `Runner.run(..., workspace_path=...)` 会按原值注入；省略时，runner 会注入解析后的
  managed run workspace。
- 直接调用 `FeedbackLearnerAgent` 时，如果该底层 helper 需要 workspace context，
  可以传入 `workspace_path`。
- 此 patch release 没有 breaking change。

### 已知限制

- `FeedbackLearnerAgent` 不归 `Runner` 管理，因此未传 `workspace_path` 的直接调用
  不会收到 workspace 段。

### 验证

- `uv run --extra dev --extra mcp --frozen pytest`
- `uv build`
- `uv run --with twine python -m twine check <distributions>`
- `git diff --check`

## 0.7.5

### 新增

- 静态和动态 DAG 的 agent capability 调用新增可选参数 `reference_content`。非空内容
  会作为 task data 放入独立的 user-message 区块；内容为空时不改变组装后的 prompt。
  schema 驱动的 WebUI 会展示该参数，并支持绑定 graph input、artifacts 或上游节点输出。
- Web 静态 DAG 的字符串参数现在会识别 `{{ variable }}` 模板。模板编辑器可以在光标位置
  插入并直接绑定选中的变量；手动输入的占位符必须通过选择器显式绑定。编辑器仍持久化现有
  的结构化 `format` expression，因此 SDK 和 API request shape 不变。无法通过可视化语法
  无损往返的已有 format expression 会保持原样并以只读方式展示。
- Web DAG 画布现在会区分条件边并显示简短的条件标签。静态 DAG 边检查器可通过受作用域
  限制的变量选择器编辑真值判断和比较条件；不支持的表达式保持只读并原样保留。

### 改变

- Internal `typed_spec` planner response 现在只包含可执行意图。Graph name/description、
  node title 和 edge reason 不再由模型生成；host 负责补齐 canonical graph identity，纯展示
  字段的变化也不会再让已完成 DAG 结果失效。
- 默认 `typed_spec` planner contract 现在只接受 capability node；模型侧的 Map、Subgraph、
  Loop 和 item expression 构图继续由 `sdk_builder` 提供，public static-DAG SDK 也保持完整
  支持。Canonical `DAGSpec` 执行能力不变。
- Structured planner call 现在统一使用一条传输路径：完整 compact schema 注入 system
  prompt，内置 OpenAI-compatible provider 请求 `response_format.type="json_object"`。
  SDK、YAML、API 和 WebUI 中的 `structured_output_mode` 设置已删除。

### 迁移

- 现有 agent 节点无需修改，因为 `reference_content` 默认是空字符串。
- 返回 `typed_spec` planner fixture 的 deterministic provider 需要删除上述展示字段。
  Map、Subgraph 或 Loop proposal 需要改写为 capability-node graph；如果模型必须生成复杂
  控制流，请改用 `sdk_builder`。Canonical `DAGSpec` 和公开 static-DAG SDK shape 保持不变。
- 从 Provider 构造、配置文件和模型管理 payload 中删除 `structured_output_mode`。

### 验证

- `uv run --extra dev --extra mcp --frozen pytest`
- `npm --prefix web test`
- `npm --prefix web run build`
- `uv build`
- `uv run --with twine python -m twine check dist/*`
- `git diff --check`

## 0.7.4

### 新增

- `Runner(..., mcp_stdio_stderr="inherit")` 允许负责进程监管的 host 显式把
  stdio MCP server stderr 转发到 host 进程。`Runner.from_config(...)` 接受同一个
  显式 host-policy 参数；派生 runner 默认继承父 runner 的设置，除非调用方覆盖。

### 改变

- stdio MCP server stderr 现在默认丢弃。SDK 不再创建或追加
  `~/.dagent/logs/mcp-stderr.log`，因为 server stderr 可能包含凭据或其他敏感值。

### 迁移

- 以前读取 SDK MCP stderr 文件的 host，必须改为显式设置
  `mcp_stdio_stderr="inherit"`，并在自己的进程监管边界进行有界、脱敏的 stderr
  捕获。不需要 MCP stderr 的 host 无需改动。

### 验证

- `uv run --extra dev --extra mcp --frozen pytest`
- `git diff --check`

## 0.7.3

### 新增

- Dynamic DAG planning 现在使用 internal strict JSON Schema contract，并显式区分
  `propose_plan`、`no_change` 和 `final_answer`。
- 类型化 dynamic plan 支持 capability/agent、map、subgraph、bounded loop、条件边、
  artifacts、graph output 和递归 value expressions；review/执行前统一规范化为 canonical
  `DAGSpec`。
- `RunState.dag_spec` 和 `PendingReview.proposed_dag_spec` 会在 SDK checkpoint 和 review
  continuation 中保留 canonical dynamic spec。
- `dagent.providers.StructuredOutputFormat` 是 provider-neutral structured response
  contract；`ChatResponse.refusal` 用于携带 provider refusal。
- `Runner(..., planner_frontend="sdk_builder")` 及对应 YAML 顶层设置新增 optional
  restricted SDK Builder planner。它支持初始规划和 full-spec replan，且不会执行模型生成的
  Python。
- 新 V2 checkpoint 会记录 `planner_frontend`；Builder plan 会冻结 versioned
  `generate-dag` skill 内容和 digest，以便确定性 resume。

### 改变

- Dynamic planner 直接引用稳定 capability id；kind、defaults、risk、boundaries 和
  invocation identity 由 host 补齐。
- Full-spec replan 会保留未变 invocation id，修改已完成 node 时要求 `rerun_nodes`，并按
  实际变化让下游结果失效。待审核 DAG 会持久化 `rerun_nodes`，artifact 定义变化也会参与
  review 和结果失效判断。
- `OpenAICompatibleProvider` 会在 stream 和 non-stream 调用中把 planner schema 映射为
  Chat Completions `response_format.type="json_schema"`。
- 本地 API 把 `planner_frontend` 作为 service-wide Runner setting；request payload 和
  WebUI 不提供 per-request frontend selector。
- WebUI 对长会话只渲染最近一段消息，并支持逐步加载更早消息；会话历史区域也会复用稳定
  结果，减少无关状态更新引起的重复渲染。

### 修复

- `Runner.cancel(run_id)` 现在会把取消信号传递到 active runtime work、async
  capability、MCP call 和内置 shell process group。WebUI 停止按钮会调用后端取消接口，
  不再只是关闭本地 event stream。
- 已拒绝或已经结束的 review request 在重新打开历史会话时不会再次恢复为 pending review
  对话框。
- Typed planner schema 现在会保留 required planner fields，并使用 provider 支持的 strict
  structured-output union。Replan 会正确处理 artifact revision、review checkpoint 中的
  explicit rerun、变更后的 artifact state，以及没有 schema 的 nested input。
- Builder replan 会保留与 host field 同名的用户 argument key，支持校验 composite
  subgraph output path，并始终把完整 canonical DAGSpec 作为权威 replan context。

### 破坏性改变

- Free-form PlanSpec DSL 及其 parser/compiler types 已移除。Dynamic planner 只接受 JSON，
  没有 legacy fallback。
- Custom `ChatProvider` 的 `chat(...)` 和 `stream_chat(...)` 必须接受 keyword-only
  `response_format`，并在 dynamic DAG planning 中遵守该 contract。
- 旧 PlanSpec path 创建的 review checkpoint 不含 canonical proposed spec，不能作为 typed
  DAG review 恢复。

### 迁移步骤

- 把 deterministic provider 和 test fixture 从 PlanSpec 文本或裸 `NO_CHANGE`/final text
  改为 schema-valid planner JSON。
- Custom provider 应传递 `StructuredOutputFormat`、返回符合 schema 的 JSON，并用
  `ChatResponse.refusal` 暴露 structured-output refusal。
- 在持久化新 checkpoint 前，用当前版本重新创建 pending dynamic DAG review；不要隐式转换
  旧 PlanSpec review state。
- 现有 V1 checkpoint 无需迁移；它们继续可读并使用 `typed_spec`。持久化新 V2 checkpoint
  时，不要删除 frontend 或冻结的 planner-skill fields。

### 验证

- `uv run --extra dev --frozen pytest`
- `npm --prefix web test`
- `npm --prefix web run build`
- `uv build`
- `uv run --with twine python -m twine check dist/*`
- `git diff --check`

### 已知限制

- 第一阶段使用完整 typed graph replan；atomic typed patch 延后。
- `typed_spec` 仍是默认值。`sdk_builder` 只接受文档定义的 straight-line AST subset，
  不是通用 Python authoring environment。
- Atomic typed/Builder patch operation 仍延后；两个 frontend 都使用完整 graph replan。

## 0.7.2

### 改变

- 内置 `conversation` profile 现在显示为“通用智能体”，并更明确地在简单任务中优先使用
  能直接完成请求的可用工具，同时只为复杂编排使用 `dag_agent`。

### 修复

- `tool.shell` 现在会在专用进程组中启动命令，并在超时时终止整个进程组，包括管道中的
  子进程。即使逃逸进程仍持有继承的输出管道，超时清理也有明确时限；已经捕获的输出会保留
  在终态超时错误中。

### 破坏性改变

- 无。

### 迁移步骤

- 此补丁版本不需要迁移动作。必须调用特定工具的工作流仍应使用专用自定义 profile；内置
  profile 的工具选择仍由模型自主决定。

### 验证

- `uv run --extra dev --frozen pytest`
- `uv build`
- `uv run --with twine python -m twine check dist/*`
- `git diff --check`

### 已知限制

- 通用智能体对直接工具的偏好属于 prompt 指引，不保证强制调用。

## 0.7.1

### 新增

- `ResolvedRunPlan` 记录 SDK 已解析的目标专属 profiles、局部 loop limits、精确的
  capability/agent/skill scope、validation settings 和 run-wide limits。它不包含
  handlers、provider secrets、connections 或 host policy。
- `RunCheckpoint` 组合 `RunState`、`ResolvedRunPlan` 和累计 `ExecutionUsage`。
  SDK 生成的 result 通过 `result.checkpoint` 暴露它；
  `Runner.run_checkpoint(run_id)` 返回最新的内存或 terminal checkpoint。
- `ExecutionLimits` 提供互相独立的 total-operation、model-turn 和
  capability-call 上限。Root agents、DAG work、validation、retries、并发 branches 和
  subagents 共享同一个预留对象。
- `ExecutionLimitExceeded` 会在某次操作越过限制之前失败。

### 改变

- 跨进程 review continuation 现在使用 `Runner.resume(..., checkpoint=...)` 或
  `Runner.resume_stream(..., checkpoint=...)`。Resume 会校验精确 scope，重建目标专属
  derived runtime，并在应用 review decision 前恢复 usage。
- `Runner.run(..., checkpoint=...)` 会为普通跨进程 continuation 恢复 usage 和原始
  limits。同一个 Runner 上的 `state=...` continuation 使用匹配的 checkpoint cache，
  并拒绝过期 state。
- Resolved profile snapshots 现在深层冻结。每个 plan 都携带 canonical SHA-256
  fingerprint；checkpoint hydration 会拒绝不一致的 pending capability review，以及
  resolved scope 外的 invocation。
- Checkpoint review decision 在一个 `Runner` 内只能消费一次。Resume 失败会记录 terminal
  checkpoint；budget exception 通过 `error.checkpoint` 和 `error.usage` 暴露它和更新后的
  usage。
- SDK 生成的 `RunState.capability_scope` 现在记录已解析的 canonical skill IDs 和精确
  capability IDs，而不是未解析声明。
- `RunResult.model_dump(...)` 保持原有 `state` 和 `output_text` payload shape。
  Portable review continuation 应单独持久化 `result.checkpoint`。

### 破坏性改变

- 当不存在匹配的内存 checkpoint 时，`Runner.resume(..., state=...)` 和
  `resume_stream(..., state=...)` 已弃用并会产生 `DeprecationWarning`。它们在 v0.7.1 中
  仍作为显式 legacy path 保留，但无法恢复目标专属执行语义。
- 当所需 capability 或 skill 不可用时，checkpoint resume 不会回退到 base runtime，
  而是 fail closed。
- 恢复的 limits 不能替换或扩大。Durable multi-process host 必须在执行前原子认领
  review ID，避免跨进程 stale-checkpoint replay。

### 迁移步骤

- 对等待 review 的 Run 持久化 `result.checkpoint.model_dump_json()`。
- 使用 `RunCheckpoint.model_validate_json(...)` 恢复，构造兼容的 `Runner`，并把
  checkpoint 传给 `Runner.resume(...)`。
- 后端重启后的普通 bounded continuation 应把恢复的 checkpoint 传给
  `Runner.run(...)`，而不只是传 state。
- 如有需要，可把 host 级 step policy 映射到
  `ExecutionLimits.max_total_operations`。不要改写 `ToolAgent.max_steps` 或
  `DagAgent.max_cycles`；它们仍是局部 loop controls。
- Checkpoint storage、tenant authorization、retention，以及兼容 capability/provider 的
  构造继续由 host 负责。

### 验证

- `uv run --extra dev pytest`
- `uv build`
- `git diff --check`

### 已知限制

- Checkpoint 描述执行语义，不包含可执行 handlers 或 provider connections。恢复它的
  host 必须构造兼容的 `Runner`。
- Plan fingerprint 用于发现意外修改，不是签名；checkpoint authenticity 仍由 host 负责。
- 静态 DAG result 现在可通过 `Runner.resume(..., checkpoint=...)` 恢复受支持的直接
  Agent 节点工具审核。`MapNode`、`Subgraph` 和 `LoopNode` 中的 Agent 组合会被明确拒绝；
  通用静态 DAG crash continuation 仍不受支持。

## 0.7.0

### 新增

- `Runner.derive(...)` 可以通过 `inherit_local_tools=True` 继承本地
  `CapabilityBinding` registrations，并通过 `exclude_local_tool_ids` 排除调用方管理的
  tool IDs。
- `Runner.run(...)` 和 `Runner.stream(...)` 接受调用方提供的 Run ID；同一个
  `Runner` 上重复的新 Run ID 会被拒绝。
- 带版本的 `RunState` schema v1 支持 JSON round trip，以及通过
  `Runner.resume_stream(...)` 在同一个 `Runner` 或调用方恢复状态后显式继续。
- Capability reference 校验不会修改调用方拥有的 agents、DAGs、profiles 或
  bindings；validation issues 在 hydration 后仍保留类型字段。
- SDK 生成的 MCP snapshots 支持 fail-closed lazy connection，同时保留
  canonical capability identity、当前 filters 和当前 policy。

### 改变

- 达智重新保持为进程内 SDK library。进程生命周期、命令协议、健康检查、持久化、
  凭证、调度和容器生命周期由调用方 host 负责。
- 调用方提供的 Run ID、带版本的 `RunState`、capability reference 校验、MCP
  snapshots、lazy MCP 连接和 `Runner` 清理继续作为公共 library 行为保留。

### 修复

- Lazy MCP registration 现在会在启用的 server 缺少 snapshot 时失败，拒绝非
  canonical snapshot identity，并重新应用当前 filters 和 policy。
- 并发的首次 MCP 调用现在只会进行一次串行化 server startup。
- 同一个 `Runner` 上不同的新 Run 不能重复使用调用方提供的 Run ID。
- `CapabilityBinding` 冲突和 hydration 后的 `ValidationIssue` 会保留机器可读字段。
- Stream cancellation 会等待 SDK-owned execution task 完成清理。

### 破坏性改变

- 删除 `RuntimeRunSpec`、`RuntimeFrame`、runtime transport schemas 和
  `python -m dagent.worker`。历史 v0.6.9 tag 保持不变。
- 这是一次有意的 pre-1.0 删除。项目目前不知道有 v0.6.9 process API 使用者，
  但使用该 API 的调用方必须迁移。

### 迁移步骤

- 在 host 进程内构造 `Runner`，并用 `Runner.stream(...)` 启动新执行。
- 使用 `Runner.resume_stream(...)` 继续待审核 Run；调用方管理恢复时传入显式
  `RunState`。
- 进程命令、凭证、持久化、重试、健康检查和容器生命周期留在 host。
- 需要 fail-closed lazy MCP registration 的 host 应持久化 SDK 生成的 MCP
  snapshots，不要在 SDK 外部重建 MCP capability IDs。

### 验证

- `uv run --extra dev pytest`
- `uv build`
- `git diff --check`

### 已知限制

- 达智不提供 process host、service loop、durable store 或活跃 Run 的透明恢复。

## 0.6.8

### 新增

- `dagent.capabilities.python_tools` 现在提供 SDK-owned helpers，用于从显式
  path、managed 或 module 条目加载配置化的 `@dagent.tool` Python sources。
- `Runner.reload_python_tool_sources(...)` 会加载配置化 Python tool sources，并返回稳定的
  registration result，不暴露可执行 bindings。
- `Runner.derive(...)` 可以基于显式 provider、workspace、MCP servers、Python tools、
  agents、profiles、sandbox 和 validation overlays 创建独立 runner。
- `Runner.mcp_server_snapshot(...)`、
  `Runner.list_mcp_server_snapshots()`、
  `Runner.reload_mcp_servers_with_snapshots(...)` 和
  `Runner.catalog_view(...)` 提供 runner-owned capability 与 MCP 注册状态的只读视图，
  不暴露 handler 或 catalog 内部对象。

### 改变

- 本地 API/WebUI backend 现在使用 SDK-owned Python tool loading helpers，不再维护单独的
  loader 实现。
- 架构约束现在明确禁止为了旧测试写兼容代码、重复实现、过宽兜底行为，以及把企业侧关注点放入
  installable SDK。

### 修复

- architecture boundary 测试不再因为 persistence 测试名里的过时 `tool_review` wording 失败。

### 破坏性改变

- 公共 Python SDK 无破坏性改变。

### 迁移步骤

- 现有 SDK 用户不需要改代码。
- 之前自行加载配置化 Python tools 或读取 MCP/catalog 内部状态的 host，应迁移到新的 `Runner`
  方法；RBAC、redaction、persistence 和 effective-configuration composition 仍保留在 host 层。

### 验证

- `uv run --extra dev pytest`
- `uv build`
- `git diff --check`

### 已知限制

- `Runner.catalog_view(...)` 是 runtime registration view，不是面向用户的授权视图。host
  在向用户返回 catalog data 前，仍需负责 RBAC、redaction 和 policy filtering。

## 0.6.7

### 新增

- 无。

### 改变

- Tool-agent 和动态 DAG 的 LLM 调用现在会在 provider 瞬态失败或请求超时时按递增等待重试，
  然后才进入原有失败路径。
- 默认 LLM 重试等待仍为 `1`、`2`、`5`、`10` 和 `30` 秒。

### 修复

- 永久性 LLM provider 失败，例如无效请求参数或不可重试的客户端错误，不再被重试。
- 流式 LLM 调用在已经输出 response token 后不再重试，避免重复输出部分 stream 内容。

### 破坏性改变

- 公共 Python SDK 无破坏性改变。

### 迁移步骤

- SDK 用户不需要迁移动作。

### 验证

- `uv run --extra dev pytest`
- `uv build`
- `git diff --check`

### 已知限制

- LLM 重试分类会保持保守。自定义 provider 需要抛出 timeout、connection error、
  可重试 status code，或 provider 特定的瞬态异常名，才会自动重试。

## 0.6.6

### 新增

- 本地 WebUI 现在可以在对应编辑开关启用时，通过 ONLYOFFICE 编辑项目文件和运行 artifact
  中的 Office 文档。
- 动态和静态编排 workspace 现在会持久化 run history，支持查看历史运行，并可删除已存储的
  run history 条目。
- Chat 和动态 DAG conversation 现在会持久化可见 message timeline，API 重启后可以直接恢复
  conversation。
- `examples/local_test_mcp.py` 提供本地 stdio MCP server，用于 registration 和工具调用
  timeout 诊断。

### 改变

- MCP 工具调用现在默认使用 `300` 秒超时，本地 WebUI MCP 表单也支持配置工具超时。
- 项目文件和运行 artifact 元数据现在包含文件 `version`，Office 预览可以在底层文件变化时刷新。

### 修复

- MCP 连接和工具调用超时现在会返回明确的 timeout 文案，不再是空错误文本。
- 动态、静态、独立和项目作用域流程中的编排 run history 行、hydration、run summary 和
  workspace 隔离都进一步收紧。
- interrupted chat 和持久化动态 DAG 历史 hydration 对已完成 trace 与可见 turn 的处理更稳定。

### 破坏性改变

- 公共 Python SDK 无破坏性改变。

### 迁移步骤

- SDK 用户不需要迁移动作。
- 如果 MCP 用户依赖之前较短的隐式工具调用截止时间，可以在 MCP server config 里显式设置
  `tool_timeout`。
- 如果现有本地 WebUI SQLite storage 来自不兼容的预发布 schema，可能会被重建。

### 验证

- `uv run --extra dev pytest`
- `npm --prefix web test`
- `npm --prefix web run build`

### 已知限制

- 当前本地存储后端是 SQLite 加本地文件系统 workspace。云端或多 worker 部署仍需要后续计划中的
  Postgres、对象存储和 worker execution 后端。

## 0.6.5

### 新增

- 本地 API/WebUI 的项目文件浏览器现在可以请求递归项目文件树，并为嵌套条目返回预览和下载
  元数据，同时跳过不安全的 workspace escape。
- WebUI 现在会汇总已完成 chat 的过程 timeline，使最终回答保持可见，同时仍可检查 reasoning、
  validation 和 capability 活动。

### 改变

- MCP server 注册和工具调用现在使用统一的显式默认 timeout：stdio 与 Streamable HTTP server 的
  `connect_timeout` 默认 `60` 秒，`tool_timeout` 默认 `90` 秒。
- WebUI 的项目 workspace、静态 DAG workspace、chat drafts、运行设置和已完成运行 trace
  展示经过打磨，导航更紧凑，布局更稳定。

### 修复

- 持久化 chat trace hydration 现在会通过与 live stream 相同的 dispatcher 回放已存储的
  stream envelopes，避免刷新后已完成 trace 缺失或状态不一致。
- 本地 API workspace file URI 现在使用平台感知的 file URI 处理，修复 Windows workspace
  路径。
- 项目文件树 listing 会跳过逃逸 workspace 的 symlink，并避免目录循环。

### 破坏性改变

- 公共 Python SDK 无破坏性改变。

### 迁移步骤

- SDK 用户不需要迁移动作。
- 如果 MCP 用户依赖之前较短的隐式工具调用截止时间，可以在 MCP server config 里显式设置
  `tool_timeout`。

### 验证

- `uv run --extra dev pytest`
- `npm --prefix web test`
- `npm --prefix web run build`

### 已知限制

- 当前本地存储后端是 SQLite 加本地文件系统 workspace。云端或多 worker 部署仍需要后续计划中的
  Postgres、对象存储和 worker execution 后端。

## 0.6.4

### 新增

- 本地 API/WebUI 现在会持久化动态和静态 DAG 编排 session，包括 draft DAG 状态、
  selected-node UI 状态、保存的静态 DAG 关联、运行事件历史和运行状态快照。
- 保存的静态 DAG 现在会保留 saved record 元数据、revision、project 归属、编辑器 layout，
  以及可跨 API 进程重启保留的 artifact uploads。
- 静态编排 run timeline 可以在运行完成后从持久化 run events 恢复。

### 改变

- 本地 API/WebUI store 现在按 kind 隔离普通 chat、动态 DAG、静态 DAG conversation；
  普通 chat stream 会拒绝编排 conversation。
- 静态编排 UI 在名称编辑、刷新和运行完成后，会保持保存 DAG 的显示名称和可见 revision
  状态稳定。
- WebUI 进入 chat workspace 时默认打开空会话，不再自动选中已有会话。有 artifact 时，
  artifact 面板仍可默认展开，但不会自动选中文件预览。
- 已删除非公开遗留本地 API route `/dags/{dag_id}/run/stream`。持久化静态 DAG run 使用
  `/saved-dags/{dag_id}/run/stream`。

### 修复

- 动态编排页面现在会把自己的历史和运行 workspace 与项目分离。项目范围的 DAG
  conversation 仍保留在智能工作台项目流程中。
- 静态编排运行完成后，运行事件和最终 timeline 不再消失。
- 静态编排 hydration 不再在保存或刷新 conversation 后，用保存的 DAG 状态覆盖当前编辑器和
  已完成运行结果。
- 并发触发静态 run 时，如果另一个请求刚创建了同一个 conversation session，不再静默丢失
  orchestration session 创建。

### 破坏性改变

- 公共 Python SDK 无破坏性改变。

### 迁移步骤

- SDK 用户不需要迁移动作。
- 检测到不兼容的未发布本地 SQLite API 旧库时会直接重建数据库，不做迁移。这不影响公开
  Python SDK。

### 验证

- `uv run --extra dev pytest`
- `npm --prefix web test`
- `npm --prefix web run build`

### 已知限制

- 当前本地存储后端是 SQLite 加本地文件系统 workspace。云端或多 worker 部署仍需要后续计划中的
  Postgres、对象存储和 worker execution 后端。

## 0.6.3

### 新增

- 本地 API 现在会在 API 存储层持久化项目、无项目会话、项目会话、运行状态快照、运行事件历史和
  review 记录；公共 SDK 不接触持久化，也不需要改动。
- WebUI 现在将无项目会话和项目分层展示。项目可以展开查看项目会话，并提供项目详情工作区，
  支持文件管理、目录浏览、上传、重命名、删除、下载、预览，以及文档配置。
- 持久化 chat stream 可以从存储的 `RunState` 快照恢复，包括 pending review、artifact
  manifest、trace，以及 API 进程重启后的项目会话状态。
- 无项目会话现在使用 `.dagent/projects/_conversations/<conversation_id>/workspace`
  下的持久 workspace；项目会话共享 `.dagent/projects/<project_id>/workspace` 下的项目
  workspace。

### 改变

- 持久化会话按 conversation 做单写者保护。API 使用带租约的会话锁，避免同一个会话被多个
  stream 并发驱动。
- 删除无项目会话会同时删除数据库记录和该会话根目录。删除项目会话会删除会话和运行记录，
  但保留共享的项目 workspace。
- 删除项目会在确认项目会话没有活跃 stream 后，同时删除项目数据库记录和本地项目根目录。
- WebUI 系统设置里的 OnlyOffice 配置已重命名为文档配置。

### 破坏性改变

- 公共 Python SDK 无破坏性改变。

### 迁移步骤

- SDK 用户不需要迁移动作。
- 已存在的本地一次性 runs、静态编排 runs、动态编排 runs 仍保留原有 run workspace 语义。
  新的持久化 chat conversations 会使用 `.dagent/projects/...` workspace 布局。
- 如果你测试过 0.6.3 的未发布开发分支，可以手动删除
  `.dagent/projects/_conversations` 下由早期版本残留的空目录。

### 验证

- `uv run --extra dev pytest`
- `npm --prefix web test`
- `npm --prefix web run build`

### 已知限制

- 静态 DAG runs 和动态编排工作区仍使用现有 run workspace 模型，除非显式传入 workspace root；
  它们尚未并入项目/会话持久化。
- 当前本地存储后端是 SQLite 加本地文件系统 workspace。云端或多 worker 部署仍需要后续计划中的
  Postgres、对象存储和 worker execution 后端。

## 0.6.2

### 新增

- WebUI 现在支持更多 artifact 类型的浏览器预览，包括 Office 文档和 PPTX artifacts。
- 本地 API 和 WebUI 暴露 OnlyOffice 配置；配置 OnlyOffice server 后，可以使用更丰富的
  文档预览能力。
- 通过 OnlyOffice 打开的 DOCX、XLSX 和 PPTX 现在可以分别为项目文件和运行产物开启
  edit mode。edit mode 会关闭 autosave，并且只有用户点击 Save 时才会写回原文件。
- 运行产物和项目文件元数据现在包含 `version` 字段；它由文件大小和纳秒级 mtime 生成，
  用于精确地让预览缓存失效。
- view-only 的 ONLYOFFICE 预览会在浏览器侧保留少量最近打开的编辑器实例，加快未变化
  文档之间的切换。
- 聊天 workbench uploads 现在可以附加到消息，并 materialize 到 run workspace，方便
  agent 检查用户提供的文件。
- WebUI 扩展了静态 DAG output binding 和 schema argument 编辑能力。
- WebUI 中 tools 和 MCP resources 现在使用更丰富的树形导航。

### 改变

- 优化了 artifact preview chrome、artifact tree 交互，以及折叠 artifact rail 的表现，
  便于更高密度地使用 workspace。
- Workbench upload 处理会更严格地校验文件名和 workspace 边界。
- OnlyOffice preview URLs 现在使用带签名的 file tokens，并在 token 中携带当前预览会话
  是否允许保存编辑。callback handler 只会在用户触发 force-save 时覆盖文件。

### 破坏性改变

- 无。

### 迁移步骤

- 此 patch release 不需要迁移动作。
- 如需使用 Office 文档预览或编辑，请在 WebUI 系统设置中配置 OnlyOffice document
  server。编辑能力默认关闭，需要显式开启项目文件或运行产物编辑开关。

### 验证

- `uv run --extra dev pytest`
- `source ~/.nvm/nvm.sh && npm --prefix web test`
- `source ~/.nvm/nvm.sh && npm --prefix web run build`

### 已知限制

- Office previews 需要外部 OnlyOffice document server。
- 编辑运行产物会修改 run workspace 中的文件，但不会重写已保存的 trace 历史。
- Workbench uploads 会 materialize 到本地 run workspace；如果运行在 ephemeral container
  storage 中，需要持久卷才能跨容器保留。

## 0.6.1

### 新增

- 本地 WebUI 现在会通过用户配置文件持久化用户管理的模型 providers、当前活动模型、
  用户 MCP servers，以及显式导入的 Python tool sources。
- WebUI 可以从本地路径或上传的 `.py` 文件导入 Python tools，并管理启用状态、验证、
  reload，以及删除上传后的 managed 文件。
- Python tool 导入对话框现在会识别带 `@tool` 或 `@dagent.tool` 装饰器的顶层函数，
  并自动填充函数名列表；用户仍然可以手动编辑该列表。
- WebUI 会在 MCP 服务视图中展示 MCP servers，但不再把 MCP capabilities 列入通用工具
  视图。

### 改变

- Capability definitions 现在把稳定 id 和调用名分开。`id` 仍是执行身份；
  `name` 是 LLM/PlanSpec 函数名；`display_name` 只用于 UI 展示。
- Runner.add_tools 现在是原子的：批量中的任一 binding 无法注册时，runner 会保持
  catalog 不变。重复注册完全相同的已有 binding 仍保持幂等。
- 本地 WebUI Python tool 条目使用 `source: "module"` 时，不再 reload 已存在于
  `sys.modules` 的 module。需要类似 reload 的开发体验时，请使用 `path` 或上传后的
  `managed` source。
- `/python-tools/reload` 现在只 reload 导入的 Python-tool capabilities。它不再重启整个
  runner，也不会重连无关 MCP servers；引用了已删除 Python tools 的 presets 会报告为
  agent errors。

### 破坏性改变

- `@dagent.tool` 仍不接收 `id=`。Python function tools 一律从函数名派生
  capability id，格式为 `tool.<function_name>`。`name=` 重新可用，但它只控制
  LLM/PlanSpec 函数名，不改变 capability id。
- `CapabilityDefinition.name` 和 `CapabilityDefinition.display_name` 是公开字段。
  省略时，`name` 默认为 capability id 把点替换为下划线，`display_name` 默认为
  `name`。
- Raw `CapabilityDefinition.id` 必须是以 `tool`、`agent`、`mcp`、`skill` 或
  `memory` 开头的 dotted capability id。每个 segment 只能包含字母、数字和下划线；
  至少需要两个 segment。
- LLM 可见的 PlanSpec 和 tool-call function names 现在使用
  `CapabilityDefinition.name`。如果设置了自定义 name，请同步更新已保存的 dynamic
  DAG PlanSpec 文本和 deterministic provider fixtures。

### 迁移步骤

- 如果使用了自定义 capability `name`，请同步更新已保存的 dynamic DAG PlanSpec 文本和
  deterministic provider fixtures，让它们调用这些名字。
- 检查 raw capability definitions 和已保存的 allowlists，确认 dotted capability ids
  以 `tool`、`agent`、`mcp`、`skill` 或 `memory` 开头。
- 将 WebUI 管理的 profiles、agent presets 和用户 MCP server keys 中的 dash 或其他非
  字母、数字、下划线字符改名。
- 需要本地开发时类似 reload 的体验，请使用 `path` 或上传后的 `managed` Python tool
  sources；`module` sources 会复用已经 import 的 modules。

### 验证

- `uv run --extra dev pytest tests/test_api.py tests/test_python_tool_imports.py -q`
- `source ~/.nvm/nvm.sh && npm --prefix web test`
- `source ~/.nvm/nvm.sh && npm --prefix web run build`

### 已知限制

- Python tool 自动识别支持字面量 `@tool` 和 `@dagent.tool` 装饰器。如果源码通过 alias
  导入这些名称，请手动输入函数名。
- 无效的旧 WebUI agent preset 文件会被报告为错误，不会自动迁移。

## 0.6.0

### 新增

- 单层子 agent 委派成为公开 SDK 能力。`Runner.add_agent(...)` 和
  `Runner.add_agents(...)` 会把叶子 `ToolAgent` 配置注册为 `agent.<name>`
  capabilities。
- 顶层 `ToolAgent`、`AutoAgent` 和 `DagAgent` run 可以通过
  `agents=["agent.<name>"]`、直接传入 `ToolAgent` 对象，或使用
  `agents="registered"` 暴露 runner 上注册的全部子 agent。
- Python 静态 `Dag` 节点可以直接 target `ToolAgent` 对象。本地 API/WebUI 管理的
  agent presets 会暴露为 `agent.<name>` capabilities，并把选择的 tools、MCP
  capabilities 和 skills 映射到公开 `ToolAgent` 字段。
- 新增 `examples/agent_delegation.py` 示例，演示如何注册叶子子 agent 并暴露给顶层
  run。

### 改变

- LLM 可见函数名现在统一由稳定 capability id 派生，把点替换为下划线。例如
  `tool.search` 会变成 `tool_search(...)`，`agent.helper` 会变成
  `agent_helper(...)`。
- Runner capability 注册现在会在 tools、MCP servers、raw capabilities 和 skill
  visibility 变化时，让已注册子 agent 的运行时 scope 保持同步。
- 本地 API agent preset payloads 现在使用公开 `ToolAgent` 字段名，并执行和 SDK
  相同的叶子子 agent 约束。

### 破坏性改变

- `@dagent.tool` 不再接收 `id=` 或 `name=`。Python function
  tools 一律从函数名派生 capability id，格式为 `tool.<function_name>`。需要改变公开
  id 时，请重命名函数，或用另一个函数名包一层实现。
- `CapabilityDefinition.name` 已删除。Raw capability definitions 现在只用 `id`
  作为稳定公开标识；LLM 可见函数名由该 id 派生。
- Raw `CapabilityDefinition.id` 必须使用受支持的 dotted capability id forms：
  `tool.<name>`、`agent.<name>`、`mcp.<server>.<tool>`、`skill.<name>` 或
  `memory.<name>`。每个 segment 只能包含字母、数字和下划线；首尾空白会被拒绝。
- LLM 可见的 PlanSpec 和 tool-call function names 现在由 capability id 派生，把点
  替换为下划线。例如使用 `tool_search(...)`、`tool_shell(...)` 和
  `agent_helper(...)`，不再使用 `search(...)`、`shell(...)` 或 `helper(...)`
  这类短名。请同步更新已保存的 dynamic DAG PlanSpec 文本和 deterministic provider
  fixtures。
- MCP capability ids 现在会对不符合 id segment 规则的原始 MCP server 或 tool 名称生成
  稳定 canonical key。例如 `mock-server` 不再映射为 `mock_server`；请查看已注册
  capability definitions，并更新已保存的 capability allowlists 或 DAG specs。
- 本地 API 管理的 profile 和 agent preset 名称现在只能包含字母、数字和下划线。创建新的
  managed profiles 或 agent presets 前，请把 dash 替换为 underscore。
- 本地 API MCP server name 是严格的 workspace key，现在只能包含字母、数字和下划线。
  这不限制第三方 MCP tool 原始名称；原始名称仍保存在 capability config 中。
- 本地 API agent preset JSON 现在使用 `ToolAgent` 字段名。请将 `capability_ids`
  改为 `capabilities`；已注册 preset 的 `agents` 必须为空，`review` 必须为
  `"fast"`。旧 preset 文件会作为错误报告，不会自动迁移。

## 0.5.2

- Breaking change：`Runner(...)` 和 `Runner.from_config(...)` 的默认 workspace
  现在是 `.dagent`，每次 run 默认记录在 `.dagent/runs/<run_id>` 下，除非显式设置
  `workspace` 或 `workspace_root`。
- Breaking change：内置 file 和 shell tools 现在会从当前 ToolAgent 或 DagAgent
  message run workspace 解析相对路径，而不是从 runner workspace root 解析。普通
  agent run 中的 `tool_write_file(path="notes.txt", ...)` 现在会写到
  `.dagent/runs/<run_id>/notes.txt`，不再写到 `.dagent/notes.txt`。如果代码需要把
  文件放在 runner workspace 下，请传入绝对路径，或把共享输入复制到每次运行的
  workspace 中。静态 DAG artifact path 仍使用已有 artifact 映射；内置 path-aware
  tools 继续传入 `artifact.path`。
- Breaking change：`Boundary` 现在只声明 `allowed_paths`。请从 SDK 代码、已保存的
  DAG specs 和 API payloads 中移除 `mode=` 与 `allowed_commands=`。Shell command
  safety checks 由内置 shell tool 负责，不再通过每个 node 的 `allowed_commands`
  配置。
- MCP 配置现在支持通过显式 `transport: "http"`、`url` 和可选 `headers` 接入
  Streamable HTTP servers。Header 值会在连接时展开 `${ENV_NAME}`。可选 MCP extra
  现在要求 `mcp>=1.27.1,<2`。

## 0.5.1

- 此 patch release 不需要迁移动作。它增加了 WebUI model provider 管理和 API key
  redaction 改进，不改变已文档化的公开 SDK contracts。

## 0.5.0

- Sandbox 执行现在会对不支持的 targets 和 capabilities fail closed。只有内置 tool
  capabilities 会在 `execution="sandbox"` 中执行。Python function tools、raw registered
  capabilities、MCP、skills、memory、agents、DAG、`DAGSpec` 和 `DagAgent` 在获得 sandbox
  支持前都必须使用 `execution="local"`；当 sandbox run 处于活动状态时，它们不再回退到
  host 执行。

## 0.4.2

- 内置 shell 命令 capability 现在是 `tool.shell`，DAG DSL 调用写作
  `tool_shell(command="...", cwd=".")`。升级前请把已保存的 `tool.run_command`
  capability ids 和 `run_command(...)` plan calls 改成新名字。不会注册旧名
  兼容别名。

## 公开 Surface 预期

以下行为视为已发布行为：

- package install name: `dagent-ai`
- Python import name: `dagent`
- [Python SDK 参考地图](python-sdk.md)中列出的 public exports
- Python tool capability ids 使用 `tool.<name>`
- MCP capability ids 使用 `mcp.<server>.<tool>`
- 显式 `Runner(...)` inputs
- 通过 `Runner.from_config(...)` 加载配置文件
- 静态 DAG 显式 dependency 要求
- 通过 `Runner.resume(...)` 进行 review-safe continuation

## Capability Ids

Python function tools 使用 `tool.<name>`。不要依赖旧的或内部的 capability id prefix 作为
兼容别名。

## Runner 配置

`Runner(...)` 使用显式 SDK inputs，不会隐式读取 `config.yaml`。加载 provider settings、
MCP servers、validation 或 profile directories 时，使用 `Runner.from_config(...)`。

## Profiles

内置 profiles 是 `dagent/resources/profiles/<name>.md` 下的打包 Markdown 资源。用户
profile directories 必须通过 `profile_root` 显式传入。

## 静态 DAG Dataflow

静态 DAG 要求显式 dependencies。像 `node.output.title` 这样的 value reference 不会创建
edge。请使用 `dag.add_edge(...)` 添加依赖。

## 未来条目

未来 release 改变已文档化的公开行为时，请添加：

- affected version
- old behavior
- new behavior
- migration steps
- related examples or docs

# 版本说明

## 0.11.8：技能编写与独立沉淀

使用 `pip install --upgrade 'dagent-ai==0.11.8'` 安装。技能编写与自动沉淀仍需显式配置开启。

新增按需目录保存、自定义 Store、检索过滤、原生办公资源、技能图片预览和交互选项说明。
内置 creator 元技能与 distiller profile 支持知识、流程及可复用模板。显式/批量沉淀与
任务完成后的可选后台触发共用一个执行器，任务 ID、会话、统计、取消控制和结果独立；
宿主可通过回调委派外部队列。

修复 Markdown 安装写入前的限额校验，保留默认 ZIP 限制和点开头技能的发现能力，派生
Runner 保留自定义技能存储。来源文件导入遵循各原任务冻结的运行目录；沉淀图片和外置
输出保留在 Runner 运行存储中，结果提供资源位置，供宿主归档。

升级影响：skill.list/ui_select 定义扩展会使相关待审核 checkpoint 失效，需用旧 SDK
完成或重新运行；二进制读取方改用 content_kind。既有 roots、文本读取和默认关闭的
编写/沉淀行为保持不变。后台任务在进程内执行，短脚本退出前需等待。
参见[迁移说明](migration.md#0118)、离线
[模板与保存示例](../../examples/skill_templates_and_save.py)及
[后台沉淀示例](../../examples/skill_auto_distillation.py)。

验证：完整 Python 套件（含 dev/MCP）2,949 项通过，两项需显式启用的真实 MiniMax
测试跳过；技能、公开 SDK、文档、元数据和示例专项检查全部 147 项通过。保留全部
136 项 0.11.7 公开导出，新增 19 项，包版本与锁文件一致。wheel/源码包构建、Twine
元数据校验、内置资源及隔离安装 wheel 后的两个离线示例均通过。全部 128 项 Web 测试、
生产构建、发布文档链接和 `git diff --check` 通过。未进行真实模型推理。


## 0.11.7：移除 structured output 能力拦截

使用 `pip install --upgrade 'dagent-ai==0.11.7'` 安装。公开签名、配置形状和
持久化 schema 保持不变。

即使 OpenAPI 未声明 structured output，也会发送请求指定的结构化输出格式。
能力报告保留 `structured_output`，但它不再拦截生成请求或影响协议选择。
其他能力检查和规划器原有的返回结果校验继续执行。

行为变化：`auto` 不再因缺少 structured output 声明而从 Responses 切换到 Chat。
端点需要 Chat 时，显式设置 `protocol="chat_completions"`。服务端错误直接返回，
不换协议重试。参见[迁移说明](migration.md#0117)和离线
[reasoning mapping 示例](../../examples/reasoning_mapping.py)。

验证：完整 Python 套件（含 dev/MCP）2,896 项通过，两项需显式启用的真实 MiniMax
测试跳过；协议、reasoning、元数据、文档和示例专项检查全部 133 项通过。全部 136 项
既有公开导出保留，包版本与锁文件一致。wheel/源码包构建、Twine 元数据校验、隔离
安装 wheel 后的离线示例、发布文档链接及 `git diff --check` 均通过。未进行真实模型推理。

## 0.11.6：运行侧图片派生与视觉预算估算

上传、Python/MCP 工具、read_image、沙箱与 DAG 角色共用原图准入/归一化和缓存的模型
派生流程。工作区原文件与旧不可变历史不变。持久化清单记录实际请求图片的尺寸、长度、
摘要、冻结请求指纹，通过模型调用观察和资源 ACK 保证发送前证据可用。

运行时修复：legacy 视觉请求被渲染拒绝且本地估算超预算时，继续尝试历史压缩；
压缩时限不计持久化 ACK 等待，包括模型调用观察记录；在确认 prepared 调用时取消，
会补记该调用的 cancelled 终态。

`cache_aware`、`chunked`、`legacy` 均优先使用可信完整图片计数，其次模型规则，最后
版本化开源模型包络估算。主请求和摘要不再仅因缺少精确计数中止。估算排除 Base64，
保留安全余量和输出预算，不伪装为精确计数。

图片契约变化：移除固定每图估算配置，启用有界图片转换，视觉格式升级为 Conversation V6、
RunState V7、Plan/Checkpoint V10、batch V3、归档 V2。普通 V5 会话原 ID 导入续接；
旧视觉 review checkpoint 需要先在 0.11.5 完成。纯文本契约和格式不变。
参见[迁移说明](migration.md#0116)和[配置文档](image-processing-and-budgets.md)。
发布后固定使用新不可变构建 `dagent-ai==0.11.6` 并重新部署 Runtime；本源码改动不执行发布。

验证与限制：离线 HTTP 测试覆盖两种协议、流式/非流式、全部上下文策略、实际字节证据、
计数、缓存、review 和损坏失败。完整 Python 套件（dev/MCP）2,867 项通过、2 项真实
MiniMax 测试跳过。独立 wheel 安装通过全部七个图片示例；wheel/源码包构建及
`git diff --check` 通过。未进行真实模型推理，估算不承诺所有模型的通用硬上界。


## 0.11.5：默认注册图片读取

使用 `pip install --upgrade 'dagent-ai==0.11.5'` 安装。本版本包含默认工具列表及
图片工具注册接口的破坏性变更；从 0.11.4 升级时请先完成
[0.11.5 迁移步骤](migration.md#0115)。

将 `tool.read_image` 加入默认内置工具，本地和沙箱执行共用默认注册路径。
使用默认 capability 范围的 Agent 可以直接读取工作区图片；显式 capability 列表继续
控制工具可见性。

破坏性变更：默认模型工具列表增加图片读取，并删除 `Runner.add_image_tools()`，
不保留兼容别名或弃用过渡期。升级时删除该方法的调用。需要禁止图片读取时，显式设置
不包含 `"tool.read_image"` 的 capability 列表。已有 checkpoint 保留已保存的范围及
指纹。参见[迁移说明](migration.md#0115)及更新后的
[工作区图片示例](../../examples/image_reading.py)。

图片读取仍需支持视觉输入的模型和端点。上传文件默认只提供元信息，需显式标记后
才自动作为视觉输入发送；图片限制、文件边界和审核规则继续生效。

验证：完整 Python 套件（含 dev 和 MCP）2,802 项通过、2 项跳过。图片、能力注册、SDK、
文档及元数据专项检查全部 140 项通过；128 项前端测试及前端构建通过。版本和锁文件
一致性、全部 130 项既有包级导出、wheel/sdist 构建及 Twine 元数据校验均通过。
隔离安装 wheel 后，六个图片示例全部通过，包括真实 MCP stdio 图片回传和连续二十轮
图片历史。发布文档链接和 `git diff --check` 均通过。跳过两项需显式启用的真实
MiniMax 测试；未进行真实视觉模型在线推理验证。

## 0.11.4：显式启用图片输入

使用 `pip install --upgrade 'dagent-ai==0.11.4'` 安装。既有 0.11.3 应用可
[直接升级](migration.md#0114)。本版本没有破坏性变更；图片发送需要显式启用。
启用视觉持久化的宿主必须保存 v5 会话记录及其快照资源。

新增 `input_uploads` 的逐文件视觉标记、显式注册的 `tool.read_image`、类型化 Python 图片结果，
以及按 MCP server 启用的图片回传。支持 Chat Completions、Responses、流式请求、图片快照、
视觉压缩和运行恢复。新增 `ImageInputPolicy`；Pillow 作为基础依赖安装。旧上传默认仍为
文件元数据，文本记录和默认请求保持兼容。视觉记录使用会话 v5，需要宿主保存快照资源。
首版不自动缩放，不接入 API/WebUI；严格预算需要明确覆盖图片的可信计数器。

修复动态 DAG 图片结果因验证会话版本错误而跳过验证的问题，验证器使用 v5 会话。
未完成视觉摘要的来源禁止引用兜底，失败时保留原始消息。归档图片路径保存到 JSONL 索引，
模型仅接收长度受控的入口提示；恢复此前的视觉摘要时也会生成索引。

图片 token 覆盖范围未知时仍保留已发现的服务器窗口。legacy 的历史保留和摘要预算计入
视觉 token，并按需分批摘要。图片数量或总字节超限时先压缩可处理的旧历史，再检查最终
请求。即使保守估算超过窗口，也会使用可用的精确图片计数器。摘要后的图片继续保存为
引用，不会自动重新附到后续请求；普通请求的已有前缀保持稳定。

验证：完整 Python 套件（含 dev 和 MCP）2,796 项通过，2 项需显式启用的真实
MiniMax 测试跳过。覆盖真实 Docker 图片传输、视觉预算回归和两种协议的图片请求前缀。
图片、SDK、架构、文档及元数据专项检查全部 220 项通过，保留全部 126 项 0.11.3
公开导出。128 项前端测试、前端构建、版本和锁文件一致性、wheel/sdist 构建及 Twine
元数据校验均通过。隔离安装 wheel 后，六个图片示例全部通过，包括真实 MCP stdio
图片回传和连续二十轮图片历史。文档链接和 `git diff --check` 均通过。
未进行真实视觉模型在线推理验证。
使用方式参见[图片输入](images.md)。

## 0.11.3：显式启用工具并行

使用 `pip install --upgrade 'dagent-ai==0.11.3'` 安装。既有 0.11.2 应用可
[直接升级](migration.md#0113)。本版本没有破坏性变更；现有应用无需修改配置，继续串行执行。

新增 ToolAgent、AutoAgent 的 `max_tool_concurrency=1`、工具的 `parallel_safe` 声明，
以及 MCP 服务端 `_meta["dagent/parallelSafe"]` 和可选连接容量 `max_concurrency=1`。
安全调用可同时执行，独占工具保持屏障；完成事件按完成顺序到达，会话结果按模型顺序保存。
继续支持审核、ACK 门控、取消和旧 checkpoint 指纹。参见[工具并行](parallel-tools.md)及离线示例。

修复最后一个并行调用完成时缓冲 steer 丢失的问题；模型步数耗尽时明确丢弃。
线程中的工具进度回调投递到执行事件循环，普通流和持久化流在 asyncio debug 模式下
也能及时收到进度；取消后继续丢弃迟到回调。

验证：完整 Python 套件（含 dev 和 MCP）2,678 项通过、3 项跳过（两项未启用的真实
MiniMax 测试和一项需要运行中 Docker daemon 的测试）。并行工具、MCP、steer、流式交付、
持久化及用户交互检查全部 225 项通过，包括真实 MCP stdio 双请求并发验收。
发布前另通过 176 项 SDK、并行工具、MCP、架构、文档及元数据检查，以及版本和锁文件
一致性、全部 126 项既有 0.11.2 公开导出、wheel/sdist 构建和 Twine 元数据校验。
隔离安装 wheel 后，使用包内 profile 的离线示例和线程进度回调验证通过。
文档链接和 `git diff --check` 均通过。

并行执行要求工具彼此独立并显式声明安全性；自定义交互工具继续独占执行。
Python 线程和远端副作用无法强制回滚。具体限制参见[工具并行](parallel-tools.md)。

## 0.11.2：完善用户交互工具说明

使用 `pip install --upgrade 'dagent-ai==0.11.2'` 安装。既有 0.11.1 应用可[直接升级](migration.md#0112)。

- 完善 `ui_tools()` 四个工具面向模型的参数和返回值说明，包括选择项的 ID 和标签。
- 明确 `tool.ui_editor` 使用完整初始内容打开交互式编辑器，并返回用户提交的文本。详见[用户交互](user-interactions.md)。

发布验证通过 2605 项 Python 测试（含 dev 和 MCP）和 128 项前端测试。前端构建、
wheel 和 sdist 元数据检查，以及使用构建出的 wheel 运行的离线交互示例均通过。
跳过两项真实 MiniMax 测试和一项 Docker 集成测试。

## 0.11.1：显式启用用户交互

使用 `pip install --upgrade 'dagent-ai==0.11.1'` 安装。本版本新增显式启用的用户交互，
不包含破坏性变更。既有 0.11.0 应用无需迁移；启用新功能请参见
[0.11.1 迁移说明](migration.md#0111)。

- 新增按次 `UserInteractionOptions`、公开宿主应答和终止接口、四个可注册
  `tool.ui_*` 工具，以及异步 Python 工具的 `ToolContext.ui`。
- 类型化应答后继续原 local 根 ToolLoop 调用，区分放弃、False 和空文本；等待时拒绝 steer。
- 不同 Run 隔离，停止、关闭、异常和超时均清理等待。超时及宿主不可用使 Run 失败，
  不转换为普通工具结果。
- 复用原结果存储、长内容引用和持久化 ACK 门。新配置可选，既有默认值、记录和工具集
  保持不变；不启用的应用无需迁移。
- 普通流式调用兼容既有 `run/resume` 重写；独立内层 Run 的交互失败不再连带终止外层 Run。
- 首版仅 local 根 ToolLoop，不支持 DAG、子 Agent 和 sandbox 交互；不跨重启恢复。
- 增加离线公共示例及响应、身份、取消、审核续跑、steer、长结果和持久化顺序回归。
  详见[用户交互](user-interactions.md)。

发布验证：Python 全量测试（dev、MCP）为 2604 passed、3 skipped。用户交互、持久化与
状态保留离线示例、128 项前端测试、前端构建、wheel/sdist 构建、Twine 元数据、
版本一致性、锁文件和差异格式检查均通过。构建的 wheel 通过隔离导入及使用内置 profile
的交互冒烟检查；保留全部 107 项 0.11.0 公开导出。跳过两项未启用的真实 MiniMax 测试和
一项缺少运行中 daemon 的 Docker 测试；真实 provider 和 Docker 验收需要相应环境。

## 0.11.0：ToolLoop 持久化流 V2

使用 `pip install --upgrade 'dagent-ai==0.11.0'` 安装。本版本包含持久化回调、默认工作目录
及文件存储的破坏性变更；依赖这些契约的宿主请先完成 [0.11.0 迁移步骤](migration.md#0110)。
ConversationState V4、RunState V6 和 RunCheckpoint V9 记录仍可读取。

- `stream/resume_stream` 新增可选 StreamPersistenceOptions；一条混合流、显式确认/拒绝和无界有序事件队列。
- 现有 ConversationChangeBatch 补充终态字段和现有审核 checkpoint，不新增 RunSummary 或第二种 checkpoint。
- ToolLoop 和委派 tool agent 不构建 trace，通过公开批次保存错误、用量、未知执行状态和资源引用。
- 新增 checkpoint 公开审核、隔离的剩余工具调用和只读校验入口，上传工具公开于 dagent.artifacts。
- 支持宿主重建上下文；新模式 input=None 重试已保存请求，停用尾部未闭合工具组，不伪造结果、不重放副作用。
- 审核记录 ACK 后释放重状态；普通终态继续服从显式保留策略。
- 修复取消与 ACK 交错时的已确认会话修订号；终态开始交付后 cancel 返回 False，
  审核交付关闭或被拒绝时也释放本地审核状态。
- 持久化 run 的工具内部未传 `persistence` 的 Runner 调用作为独立普通 run 执行，
  不再加入或破坏外层 run 的交付。
- 无限保留时不再记录已用 run id，未保存状态就结束的 run 可再次用原 `run_id` 重试。
- 持久化事件直接入队，不等待读取方、不合并增量，只有事实批次等待宿主 ACK。
  移除草案中的 max_buffer_events、max_buffer_bytes、stall_timeout_seconds 配置、
  溢出处理及队列排空等待；保留 ack_timeout_seconds。
- 审核最终批次确认后即可恢复，无需等待上一条流结束。
- 用户消息之后的响应重试原样重发同一请求，不再插入第二条相邻的用户消息。
- 投递归属绑定生产任务，旧流不再阻碍普通续审取消；过期 ACK 返回 False，不确认终态。
- 持久化上下文及子 agent 失败摘要保留最终纯文本失败回复，丢弃的尝试和失败调用只入审计。
- steer 替代尾部内部重试提示；design_dag 隔离外层作用域；关闭 Runner 时持久化读流正常结束，
  主动取消读取任务仍传播取消异常。
- 使用每次交付的小容量缓存去重已确认、有摘要的资源引用；无摘要/可变资源及新交付仍通知宿主。
- ToolLoop 内部显式传递执行模式，统一清理流的登记；公开接口及序列化记录保持不变。
- 新增可选 ToolAgent.response_retries / AutoAgent.response_retries，默认关闭；开启后流式
  输出视为临时内容，丢弃的回复通过 response.discarded 事件通知宿主。
- 新增可选 Runner(max_retained_runs=...)，释放已结束的根运行状态及其拥有的 DAG 子会话；
  默认仍无限保留。
- 跨模型轮次重复使用 call id 时保留独立工具 trace 节点；同一回复内重复 id 以
  invalid_tool_call 拒绝且不执行工具，包括自定义 provider 返回的回复。
- 减少上下文准备、能力定义复制和归档写入的重复工作，增量提交工具循环消息，保持已发布消息的归属。
- **破坏性变更：工作目录与文件。** 会话内的 run 按 ConversationState.id 共用工作目录，
  静态 DAG 仍按 run 分配。SDK 不再跨目录携带、恢复或校验文件，删除 ConversationResourceError；
  宿主迁移会话时需自行复制文件。
- 工具输出文件改为尽力保存，且仅在模型能读取时写入。ContentReference.sha256、Attachment.sha256
  及冻结展示的恢复引用改为可选；新工具输出、产物和上传引用不带摘要。压缩归档缺失时降级上下文，
  展示文件写入失败时报告存储告警。宿主需接受可选字段并自行执行文件完整性检查。
- ToolAgent 和动态 DAG 中的工具接收普通容器参数的拷贝；通过返回值传递数据，不再依赖修改参数。
- **已明确授权的破坏性变更：** 删除四个入口的 on_conversation_change、专属 Handler/Failure/Error
  及失败事件回调字段；删除 DAG 回调专用钩子。其他默认执行、结果、provider 和 V4/V6/V9
  持久化契约保持，V1 批次仍可读取。参见[迁移说明](migration.md#0110)。

验证覆盖实际 Chat Completions/Responses 请求一致性、公开结果与续聊契约、审核恢复、
重试/压缩、保存失败、慢消费者及内存释放。发布验证：Python 全量测试（dev、MCP）为
2535 passed、3 skipped；离线持久化与状态保留示例均通过。128 项前端测试、前端构建、
wheel/sdist 构建、Twine 元数据、版本一致性、锁文件和差异格式检查均通过。跳过两项未启用的
真实 MiniMax 测试和一项缺少运行中 daemon 的 Docker 测试；真实 provider 和 Docker 验收需要相应环境。

边界：展示增量之外仍交付最终权威消息；V9 审核 checkpoint 保留完整状态及已有重复字段；
不拆帧、不承诺固定帧上限。普通无限保留和防重放 ID 增长仍显式存在。
宿主集成细节参见[持久化指南](conversation-changes.md)。

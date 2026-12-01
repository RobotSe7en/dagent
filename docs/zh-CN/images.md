# 让模型读取图片

**自 0.11.4 起提供。** 普通安装已包含基础依赖 Pillow；需要选择支持视觉输入的
模型与端点。

## 显式上传视觉图片

继续使用现有上传入口，逐张声明需要让模型查看的图片：

```python
from pathlib import Path
import dagent

runner = dagent.Runner(provider=provider, workspace="agent-workspace")
agent = dagent.ToolAgent(profile="conversation", capabilities=[])
result = await runner.run(
    agent,
    input="比较这两张截图。",
    input_uploads=[
        dagent.ArtifactUpload("before.png", Path("before.png").read_bytes(), model_input="image"),
        dagent.ArtifactUpload("after.png", Path("after.png").read_bytes(), model_input="image"),
    ],
)
```

`model_input` 是仅限关键字的可选参数，默认 `None`。未标记的文件保持既有上传行为：
模型只收到文件元数据，即使文件本身是图片。已标记图片位于请求文字之后，顺序与上传列表一致。
支持多图、图片和普通文件混合上传；`Runner.stream` 接受相同参数。纯图片消息使用
`input=""`；`input=None` 仍表示既有的持久化续跑，不能携带新上传。

支持 PNG、JPEG、WebP 和非动画 GIF。SDK 校验真实文件内容；显式声明的 `media_type`
必须匹配。损坏文件、动画和不支持的格式会明确失败。0.11.6 起统一使用运行侧归一化和
确定性的请求派生，详见[图片处理与预算](image-processing-and-budgets.md)。

显式视觉请求中，覆盖 `messages` 或 `input` 仍需保留已选图片及顺序，冲突会在生成前报错。
其他参数覆盖优先级保持不变。

## 让 Agent 按需读取工作区图片

从 0.11.5 起，每个 Runner 默认注册 `tool.read_image`，参见
[迁移说明](migration.md#0115)：

```python
agent = dagent.ToolAgent(profile="conversation")
result = await runner.run(agent, input="读取 uploads/screenshot.png 并描述它。")
```

`tool.read_image(path)` 遵循现有文件边界和审核规则，是可并行的只读工具，并支持内置沙箱
传输。使用新 Runner 恢复 checkpoint 时也会自动注册。如果显式设置 Agent 的
`capabilities`，需要包含 `"tool.read_image"` 才能读取图片；未包含它的显式范围不会开放
此工具。读取图片后，校验过的快照会发送给模型；普通上传文件仍需标记
`model_input="image"`，才会自动作为视觉输入提交。

Python 函数可以直接返回类型化图片：

```python
@dagent.tool
def screenshot() -> dagent.ImageData:
    return dagent.ImageData.from_bytes(capture_png(), media_type="image/png")
```

自定义 capability handler 可以返回 `CapabilityResult.completed(...,
images=[ImageData.from_bytes(...)])`；已有校验快照也可以通过 `ImageReference` 返回。
普通 bytes 和其他 Pydantic 工具返回值保留原有含义。

## 接收 MCP 图片

按 MCP server 显式启用视觉结果：

```python
runner.add_mcp_server("browser", {
    "command": "your-browser-mcp",
    "args": [],
    "image_results_as_input": True,
})
```

该选项默认 `False`，既有图片 artifact 仍会保存，但不自动进入视觉上下文。启用后，图片块
经过校验，快照与 artifact 共用引用。音频及其他 artifact 行为保持不变。图片继续关联原始
工具调用：Responses 使用原生图片工具输出；Chat Completions 在该组工具回复结束后附加
带调用来源的图片数据。

## 在静态 DAG 中使用图片

`artifact_uploads` 保持文件语义。将 artifact 显式声明为 Agent 节点输入，并为该 Agent 配置
`tool.read_image`，节点即可查看边界允许的文件。`model_input="image"` 仅用于
`input_uploads`，在 `artifact_uploads` 中使用会报错。依赖和边仍需显式声明。
参见[静态 DAG 示例](../../examples/static_dag_images.py)。

## 配置限制与上下文预算

```python
runner = dagent.Runner(
    provider=provider,
    image_input_policy=dagent.ImageInputPolicy(
        max_image_bytes=20 * 1024 * 1024,
        max_image_pixels=40_000_000,
        max_images_per_request=16,
        max_total_image_bytes=100 * 1024 * 1024,
    ),
)
```

以上为准入与请求总量默认限制。通用归一化与模型请求约束分别通过
`ImageNormalizationPolicy`、`ImageRequestPolicy` 和
`dagent.providers.ImageModelPolicy` 配置。默认尺寸、编码、透明度和模型 token 规则见
[图片处理与预算](image-processing-and-budgets.md)。

全部策略（包括 `cache_aware`）优先使用可信的完整图片精确计数，否则使用模型规则或
随实际尺寸变化的 SDK 估算。保留输出预算、安全余量和稳定前缀规则，Base64 不计入文本。
`ContextUsage.image_count`、`estimated_image_tokens` 提供视觉估算；请求的
`ModelCallMetadata.image_budget` 记录实际使用的精度。缺少精确计数本身不会终止运行。
估算不代表实际消耗，也不是所有模型的通用硬上界。

图片数量和总字节限制针对实际派生图片。准备阶段先摘要可压缩的旧历史，再检查总量限制。
当前输入和最新完整工具调用与结果仍受保护；确实无法容纳则明确失败。
原始图片的格式、解码和单图限制在准入时检查。

三种压缩策略均将被选中的图片内容发送给摘要模型。视觉摘要成功后保留快照引用；失败时
不会用仅含元数据的兜底摘要替换图片，包括已为 `chunked`、`cache_aware` 启用引用兜底的
情况。如果必须依赖这种兜底才能继续，准备上下文会明确报错并保留原始消息。
后续纯文本历史使用兜底时，先前已总结的图片仍可恢复。
后续请求只接收文字摘要和图片索引提示，归档图片不会自动再次作为视觉输入发送。
参见展示连续二十轮运行的[图片历史示例](../../examples/image_history.py)。

`ContextSummary.image_manifest` 指向归档 `ImageReference` 记录的 JSONL 索引。
模型请求中仅保留一个长度受控的索引提示，不再逐张展开快照路径，避免恢复元数据随图片
历史无限增长。Agent 需要通过 `read_file` 读取索引，再用 `read_image` 查看选中的快照；
两种读取都必须符合文件边界。迁移会话时应同时保留索引资源和图片快照。此前没有索引的
视觉摘要会在准备上下文时自动生成索引。

配置结果验证后，验证器会通过 v6 会话接收动态 DAG 节点返回的图片。
证据快照缺失或损坏时会抛出 `ImageInputError`，不会跳过验证。
参见离线[图片验证示例](../../examples/image_validation.py)。

## 持久化与恢复模型实际看到的内容

上传到工作区的文件仍可修改。每次显式视觉输入保存独立的、按内容寻址的原始字节快照。
修改或删除原路径不会改变历史视觉输入；再次调用 `read_image` 才查看新版本。

`ImageReference` 描述归一化图片，`source` 保留不可变原始字节。消息、工具结果和
checkpoint 保存引用，不包含 Base64。`ModelCallMetadata.request_images` 指向该次请求
实际派生图片的不可变清单，包含尺寸、长度、SHA-256 和冻结请求指纹。
历史请求预览必须以该清单为准。迁移工作区时恢复原图、归一化对象、派生图片、清单和
摘要归档。证据缺失或损坏明确失败，图片错误继承 `ImageInputError`；执行开始后的失败
保留既有失败运行审计。

视觉会话使用 V6、RunState V7、Plan/Checkpoint V10、会话变更 batch V3，纯文本格式不变。
宿主通过 `batch.conversation_schema_version` 重建状态，发送前必须完成资源与 prepared
模型调用观察的持久化 ACK。普通 V5 会话原 ID 导入；旧视觉 review checkpoint 明确拒绝。
参见 [0.11.6 迁移说明](migration.md#0116)与[请求证据](image-processing-and-budgets.md)。

离线接线示例：[上传](../../examples/image_uploads.py)、
[读取工作区文件](../../examples/image_reading.py)、[MCP](../../examples/image_mcp.py)、
[静态 DAG](../../examples/static_dag_images.py)。示例使用确定性的 MockProvider 回复，
实际识图时替换为视觉模型。

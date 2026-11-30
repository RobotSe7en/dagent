# 在运行侧处理图片和预算

**0.11.6 起提供。** 上传、Python 工具、MCP 和工作区读取方式见[图片输入](images.md)。
所有显式入模图片共用同一运行侧流程，不依赖 Enterprise、数据库或控制面处理。
普通文件上传和 MCP 默认仅保存产物的行为不变。

## 配置输入与模型约束

```python
import dagent
from dagent.providers import ImageModelPolicy, ImageTokenRule, Provider

provider = Provider(
    model="your-deployed-vision-model", base_url="http://localhost:8000/v1",
    api_key="your-key", context_window_tokens=32768, max_output_tokens=2048,
    image_policy=ImageModelPolicy(
        request=dagent.ImageRequestPolicy(max_pixels=1_048_576, max_dimension=2048),
        # 仅在符合部署模型实际图片处理器时配置此规则。
        token_rule=ImageTokenRule(kind="grid", id="deployment-grid", version="1",
                                  patch_width=32, patch_height=32, base_tokens=2),
    ),
)
runner = dagent.Runner(provider=provider, workspace="workspace",
    image_input_policy=dagent.ImageInputPolicy())
agent = dagent.ToolAgent(profile="conversation", capabilities=[],
    context=dagent.ContextPolicy(compaction_strategy="cache_aware"))
```

既有配置入口的 `ProviderConfig.image_policy` 接受相同类型。省略 `token_rule` 使用 SDK
估算；省略 `image_policy` 使用 `ImageInputPolicy.request_defaults`。
OpenAI 兼容地址、模型别名或 vLLM 本身不能确定图片处理器，SDK 不会据此猜测精确规则。
公开 API 服务也使用相同配置。

| 阶段 | 默认限制或行为 |
| --- | --- |
| 原始图片准入 | 20 MiB、40,000,000 解码像素、最长边 65,535 |
| 通用归一化 | 16,777,216 像素、最长边 16,384、64 MiB |
| 请求派生版本 | 4,194,304 像素、最长边 8,192、8 MiB |
| 整个模型请求 | 16 张图片、100 MiB 实际编码图片字节 |
| 转换并发 | 每个 Runner 为 2，可配置为 1 至 8 |

这些是 SDK 资源默认值，不代表任何模型的官方限制。通过 `ImageModelPolicy.request`
配置具体模型；`max_width`、`max_height` 可单独限制轴长。整数尺寸允许时保持宽高比，
尺寸向下取整且至少为 1，不放大小图。归一化和请求派生均在将短边限制为 1 像素后
继续确保总像素不超过 `max_pixels`；编码字节超限时继续缩小。张数与总字节限制先尝试压缩可归档历史，
不可再压缩的输入仍明确失败。

## 原图不变，归一化与派生各有缓存

准入校验真实 PNG、JPEG、WebP 或非动画 GIF 字节、声明类型、解码限制并完整解码。
保存原始快照后应用 EXIF 方向、转为 8 位 sRGB、移除元数据并保留透明度。
需要转换时通用归一化使用 PNG；已经合适的 RGB/RGBA 原图可以逐字节复用。
工作区原文件不会被修改。无效 ICC 配置明确失败。

请求准备按模型约束处理归一化图片：依次尝试 PNG、不透明图片的 JPEG 质量 90/85/75，
以及显式允许的无损 WebP。JPEG 使用 4:4:4；合适的既有编码可以直接复用。
透明图片必须使用 PNG/WebP，或先显式配置 RGB `alpha_background` 再编码为 JPEG，
不会悄悄丢弃透明度。所有编码仍超限时，缩小比例为
`min(0.85, sqrt(0.95 * 字节限制 / 最小编码长度))`，直到满足限制，或连 1×1 也无法容纳而失败。

对象、转换映射、请求清单分别位于既有工作区/Runtime 边界的 `images/objects`、
`images/transforms`、`images/requests`。缓存键覆盖原图与归一化摘要、归一化身份、全部
请求参数（包括 `detail`）、算法和 Pillow/编码器版本。相同输入与策略跨请求、重试、
进程重启复用结果。损坏缓存明确失败，不静默覆盖。编码器升级可生成新身份，旧对象和
清单保持不可变。

## 对实际派生图片计数

使用 `Runner.stream()` 且开启 `context_observability=True` 时，legacy 视觉摘要以流式模式
准备和发送请求。

主请求与摘要请求在全部三种压缩策略及流式/非流式路径遵循相同优先级：

1. 冻结请求有可信的完整计数，且明确声明 `exact=True`、`includes_image_tokens=True`，则优先使用。
2. 否则使用模型规则，或 Provider 的同步扩展 `estimate_image_tokens(width, height, policy)`，
   返回 `dagent.providers.ImageTokenEstimate`；返回 `None` 则使用 SDK 规则。
3. 否则使用截至 2026-11-30 评估的 `open_vision_envelope:1`。

覆盖范围不明的计数仍可提供服务端上下文窗口，但不会作为精确视觉计数。
Base64 从文本估算中移除，图片按实际派生尺寸估算，保留既有 `ContextPolicy.token_safety_margin`
与输出预算。估算不会变成精确计数证据，Provider usage 保持实际报告值，也不用于自动学习。
缺少精确计数不会切换 `cache_aware` 或额外触发重试。

SDK 包络是对已审阅开源模型处理方式的保守近似，**不是所有模型的通用硬上界**：

```text
gw = ceil(width / 28); gh = ceil(height / 28)
grid = gh * (gw + 1) + 2
tiles = 256 * (分块数 + (分块数 > 1 时为 1，否则为 0))
estimate = max(grid, tiles, 1120) + 64
```

分块按 InternVL 风格，在乘积不超过 12 的列/行组合中选择最接近的宽高比，参考块边长为
448。候选按块数、列数、行数排序；比例相同时，输入面积超过候选块总面积一半才选择
更大的候选。因此小方图也保留保守下限，估算不只是像素面积的线性函数。

| 实际入模尺寸 | 图片 token 估算 |
| --- | ---: |
| 512 × 512 | 1,184 |
| 768 × 768 | 1,344 |
| 1,024 × 1,024 | 2,624 |
| 2,048 × 2,048 | 5,616 |
| 8,192 × 512 | 5,652 |

没有每图固定 8,192 token 的兜底。已知模型应配置实际规则与约束；公共规则支持固定预算
和 patch 网格，复杂分块模型可使用 Provider 扩展。缩小图片通常降低估算，但固定预算项
仍有下限。即使估算超限，可信完整计数也优先。服务端真实处理可能不同，服务端明确
超限仍按错误处理。

参考依据包括 [Qwen3.8 视觉配置](https://huggingface.co/Qwen/Qwen3.8-Flash-Next-FP8/blob/e48fb5edcf546f63c0d3e55e935d947b67019fad/config.json)
（16 像素 patch、2×2 合并）、[InternVL 预处理实现](https://huggingface.co/OpenGVLab/InternVL3_5-8B/blob/main/README.md)
和 [Gemma 4 图片预算](https://gemma.ai/get-started/capabilities/vision/)。
28 像素网格和 64 token 开销是 SDK 的包络选择，不声称是这些模型的精确计数。
两阶段生命周期参考了 [DeepSeek Harness 附件设计](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/attachment.md)
与[请求图片准备](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/llm/llm-deepseek/src/images.ts)的职责划分。

## 持久化实际入模证据

`ImageReference.reference`、`width`、`height` 描述归一化图片，`source` 描述原始快照，
不能单独证明某次模型实际收到的图片。读取 `ModelCallMetadata.request_images` 指向的
V1 `ModelImageManifest`：包含来源消息/工具关联、实际派生图片路径、尺寸、编码长度、
SHA-256、转换身份与估算，以及冻结请求指纹。`image_budget` 记录精度、输入/输出预算和
窗口。展示某次请求的图片时使用清单的 `images[].variant.image`，不能假定归一化图片就是入模版本。

持久化 ToolLoop 视觉流使用 V3 batch，增加 `observations[].type="model_call"`，覆盖准备、开始与
终止状态。资源和 prepared observation 必须在发送前完成持久化 ACK，摘要失败或取消而
没有助手消息时也有证据。保存原图、归一化对象、派生图片、转换缓存映射、清单及摘要
归档全部资源。转换映射也通过资源/ACK 协议交付，恢复到其他 Runtime 后仍可复用编码。
发送前重新验证证据和冻结请求预算，不允许中途替换图片。

视觉格式为 Conversation V6、RunState V7、Plan/Checkpoint V10、batch V3、视觉压缩归档 V2；
纯文本格式不变。普通 V5 图片会话下次运行原 ID 导入，不原地修改旧记录，也不补造旧请求证据；一次前缀变化
通过 `image_pipeline_upgrade` 报告。新视觉 review checkpoint 冻结图片策略。
旧 V5 视觉 review checkpoint 抛出 `ImageCheckpointUpgradeRequired`，需要先在旧 SDK
完成待审核运行，再继续会话。

图片错误分别为 `ImageDecodeError`、`ImageSnapshotError`、`ImageRequestLimitExceeded`，
均继承 `ImageInputError`；上下文确实无法容纳仍为 `ContextWindowExceeded`。
不新增自动恢复或重试机制。自定义 Provider 必须实现视觉 prepared-call 发送，保留图片
关联、冻结 payload 和共享证据/预算。未经运行侧准备的底层原始图片调用不受支持。
参见[可运行示例](../../examples/image_processing.py)与 [0.11.6 迁移说明](migration.md#0116)。

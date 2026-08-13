# WinOCR 3.0

截图识字 / 离线翻译 / AI 解读 —— 插件化重构版。

**当前版本：3.1.0** | [更新日志](CHANGELOG.md) | [开发经验与架构总结（第一性原理评价）](WinOCR_开发经验与架构总结_第一性原理软件评价.md) | [开发与 AI 复现指南](DOC/WinOCR开发与AI复现指南.md)

> 3.0 是一次从里到外的重构；3.1 把「API 连接」抽成一等公民：
> - 每个平台一个 `[api.<name>]` 连接（地址/密钥/模型/采样/限流），AI 对话、大模型翻译、云端视觉 OCR 只选连接名
> - 3.0 的散落字段（glm_api_key / cloud_* 等）加载时自动迁移成连接，配置零手工改动
> - temperature / top_p 从硬编码移入连接配置，可填写并持久化
> - 单一 TOML 配置（不再执行 `config_local.py`）

## 模型下载与离线安装（克隆后必读）

仓库**不含模型文件**（GitHub 拒收 100MB+ 大文件），克隆后需手动获取离线资源才能完整离线运行：

| 资源 | 内容 | 解压到 |
|---|---|---|
| **OCR 模型包** | PP-OCRv6 tiny 三个 onnx（约 7MB），本地识字用 | `models/v6_tiny/` |
| **Argos 翻译包** | 中英互译离线模型（约 164MB），断网翻译用 | `vendor/argos_packages/` |

获取方式（二选一）：

1. **从 Releases 下载**（推荐）：进本仓库 **Releases** 页 → 下载 `WinOCR_3.1.0_models_vendor_20260813_1409.7z` → 解压到项目根目录（内含 `models/` 与 `vendor/` 两个文件夹，直接合并即可）
2. **不下载也能跑**：OCR 引擎会自动尝试联网加载 RapidOCR 官方模型；翻译回退链会自动跳过 argos、改用在线引擎（glm/hunyuan/bing/mymemory）——只是不再"完全离线"

验证模型就位：`python main.py doctor`，看到 OCR 模型目录 `[存在]`、Argos 包目录有包即成功。

```cmd
:: 一键准备（装依赖 + 自检）
setup.bat
```

## 快速开始

```cmd
setup.bat          :: 创建 .venv、装依赖、自检
run.bat            :: 启动图形界面
```

或手动：

```cmd
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

默认热键：

| 热键 | 功能 |
|------|------|
| `Ctrl+Shift+A` | 框选截图并识别 + 翻译 |
| `Ctrl+Shift+X` | 识别剪贴板中的图片/文字 |
| `Ctrl+Shift+T` | 翻译原文框当前内容 |
| `Ctrl+Shift+E` | 循环切换翻译引擎 |
| `Ctrl+Shift+Q` | 退出整个程序（**全局闸门，永久存在**） |

- **`Esc` / 关闭按钮**：只隐藏当前窗口，程序继续在后台常驻（托盘态），下次识别自动弹出。截图框选途中按 `Esc` 还会直接取消本次框选。
- **`Ctrl+Shift+Q`**：退出的最后逃生口，是「全局闸门、永久存在」——即便在设置里关掉了全局热键（`[hotkey] enabled = false`），它仍会注册并退出整个程序；即便缺少 `keyboard` 库，只要主窗口有焦点，应用内兜底绑定也能触发退出。其余热键则正常受 `enabled` 开关控制。

## 命令行入口

```cmd
python main.py                  # 启动图形界面（默认）
python main.py console          # 无界面模式
python main.py doctor           # 自检：哪些插件可用、缺什么依赖
python main.py models           # 查看 OCR / Argos 模型资源
python main.py config --init    # 生成默认配置
python main.py ocr 图片.png -t zh-CN   # 命令行识别并翻译
```

## 插件架构

```
winocr/services/
├── capture/        # 截图、剪贴板、文件选择
├── ocr/            # 文字识别引擎
├── translate/      # 翻译引擎（自动回退链）
├── ai/             # AI 对话提供方
├── attach/         # 图片/PDF/Word/Excel 解析
└── persistence/    # 历史记录
```

扩展任意一轴：新建一个 `.py` 文件，继承对应基类（如 `OcrEngine`、`TranslateEngine`），注册表会自动发现。无需改 `App.build()`。

示例：在 `winocr/services/ocr/` 下新增 `my_ocr.py`：

```python
from winocr.services.ocr.base import OcrEngine
from winocr.core.types import OcrResult

class MyOcr(OcrEngine):
    name = "my_ocr"
    display_name = "我的 OCR"
    def recognize(self, image): ...
    def available(self): ...
```

下一次 `python main.py doctor` 就能看到新引擎。

## AI 对话

展开「AI 对话」面板后，可直接对识别结果提问，或粘贴/拖拽图片、PDF、Word、Excel 让 AI 解读。

- 有图片附件 → 走视觉模型
- 只有文本/文档 → 走文本模型
- 勾选「带上识别原文」可把最近一次 OCR 结果作为上下文

**任意 OpenAI 兼容接口都可用**：除了智谱官方，还支持 SiliconFlow、OneAPI、自建 vLLM 等。
在「API 与引擎设置 → AI / 密钥」里，每个平台配一个**连接**（Base URL / API Key /
文本模型 / 视觉模型 / 采样与限流参数一次定义），AI 对话、大模型翻译、云端视觉 OCR
都从连接列表里选，不再各处重复填 Key。

- 内置两个连接：`glm`（智谱，留空回落官方默认）、`hunyuan`（混元，翻译回退用）
- 可「＋ 新建连接」加任意 OpenAI 兼容平台（如 `siliconflow`）
- AI 带图对话、大模型翻译、云端 OCR 各自选连接；翻译/视觉连接里没填的字段
  自动继承 AI 文本连接，实现「对话用强模型、翻译用快模型」的分离

留空则回落智谱官方默认（`glm-4-flash` / `glm-4v-flash`）。
带图对话自动路由到视觉模型、纯文本自动路由到文本模型，无需手动切换。

## 翻译引擎

| 引擎 | 联网 | 需 Key | 说明 |
|------|------|--------|------|
| `argos` | **否** | 否 | 本地神经翻译，断网最后保障 |
| `bing` | 是 | 否 | 国内直连 |
| `glm` | 是 | 是 | 大模型翻译，默认走智谱，可改任意 OpenAI 兼容接口 |
| `hunyuan` | 是 | 是 | 腾讯混元 |
| `mymemory` | 是 | 否 | 匿名兜底 |
| `auto` | — | — | 按回退链逐个尝试 |

默认回退链：`argos → glm → hunyuan → bing → mymemory`

按 `Ctrl+Shift+E` 在 `auto → argos → glm → hunyuan → bing → mymemory` 间循环。

## 配置

单一文件：`~/.winocr/config.toml`（便携模式放项目根 `config.toml`）。

```toml
[ocr]
engine = "rapidocr"
preprocess = true
model_type = "tiny"
# 云端视觉 OCR：引用下面 [api.*] 里的连接；留空 = 关闭云端 OCR
cloud_connection = ""
cloud_max_output_tokens = 4096

[translate]
engine = "auto"
target = "en"
auto_translate = true
fallback_order = ["argos", "glm", "hunyuan", "bing", "mymemory"]
# 大模型翻译用哪个连接；留空 = 跟随 [ai] 的 text_connection
llm_connection = ""
llm_max_output_tokens = 1024

[ai]
provider = "glm"
text_connection = "glm"      # AI 文本对话用哪个连接
vision_connection = ""       # 带图对话用哪个连接；留空 = 跟随文本连接

# 连接：每个平台一条，地址/密钥/模型/参数只在这里定义一次
[api]
default_connection = "glm"

[api.glm]
base_url = ""                # 留空 = 智谱官方
api_key = ""
text_model = ""              # 留空 = glm-4-flash
vision_model = ""            # 留空 = glm-4v-flash
temperature = 0.7
top_p = 0.9
max_output_tokens = 2048
max_context_tokens = 32768
max_turns = 12
timeout = 60
retry_attempts = 3

[api.hunyuan]
api_key = ""                 # 混元仅作翻译回退，留空即可

[hotkey]
snap_extract = "ctrl+shift+a"
extract = "ctrl+shift+x"
translate = "ctrl+shift+t"
switch_engine = "ctrl+shift+e"
quit = "ctrl+shift+q"
enabled = true

[ui]
mode = "simple"
theme = "light"
font_size = 10
window_size = "820x600"
```

> 3.0 的旧字段（`glm_api_key` / `cloud_base_url` / `glm_vision_model` 等）在加载时
> 自动迁移成连接，无需手工改配置；保存一次后即持久化为上面的新格式。
> 也可通过环境变量临时覆盖：`GLM_API_KEY`（覆盖 glm 连接密钥，免落盘）、`WINOCR_MODEL_TYPE`。

## 离线部署

3.0 已内置：
- OCR 模型：`models/v6_tiny/`（约 7MB）
- Argos 离线翻译包：`vendor/argos_packages/`（约 164MB）

只要装好 Python 依赖，无外网也能完整运行。`pip install` 阶段若没网，可在联网机器 `pip download` 后拷 `vendor/*.whl` 到目标机离线安装。

## 常见问题

**Q: 热键无效？**  
`keyboard` 全局热键需要管理员权限；失败时窗口内按钮仍可直接操作，并在状态栏提示原因。
（3.1.0 起窗口内 Alt+字母 快捷键已整体移除：Windows 粘滞键/输入法会让裸按字母误带 Alt 修饰，
曾造成「按 A 关闭 AI 对话面板」等误触，全部功能改用工具栏按钮。）

**Q: 首次识别慢？**  
后台会自动预热 ONNX 模型，通常无感知。仍慢可换 `model_type = "tiny"`。

**Q: 完全离线能用吗？**  
能。OCR 模型已内置，翻译用 `argos` 引擎，无需任何网络。

**Q: API Key 安全吗？**  
存在本地 `config.toml` 明文。环境变量可临时覆盖，避免写盘。

**Q: 中文原文先「译英」，再点「译中」没反应？**  
3.0 已修：用户明确点击「译中 / 译英」时，目标语言不会再被程序偷偷改成别的方向。
若原文已经是目标语种，系统会自动改翻译文区（回译）。

**Q: 译文区为什么是可编辑的？**  
OCR 难免有错字、机翻难免有生硬处，让人当场修改后再复制，比「只读 → 粘到别处改」顺手。
译文区支持 `Ctrl+A` 全选、右键菜单、撤销历史；修改后仍可用「译中 / 译英」再次翻译。

**Q: 双击 `.bat` 中文乱码？**  
本项目的批处理统一为 **GBK 编码 + CRLF 行尾 + `chcp 936`**，这是中文 Windows 上唯一稳妥的组合。
`cmd.exe` 按当前代码页逐行解码批处理，把 `.bat` 存成 UTF-8 必然乱码，写 `chcp 65001` 也救不了 ——
那一行生效前解析器已经在按 936 读了。若你编辑过 `.bat`，用编辑器另存为 ANSI/GBK，或直接跑：

```cmd
python tools\fix_bat_encoding.py          :: 一键修正编码与行尾
python tools\fix_bat_encoding.py --check  :: 只检查（可挂 CI）
```

Python 侧的中文输出由 `main.py` 的 `_init_console()` 处理，它区分两条完全不同的路：

| 输出去向 | Python 底层行为 | 策略 |
|---|---|---|
| 真控制台 | `_WindowsConsoleIO` 把 UTF-8 字节转宽字符走 `WriteConsoleW`，天生 Unicode 安全 | **不动 encoding**，只放宽 `errors` |
| 管道 / 重定向到文件 | 按自身默认编码写字节，而 `cmd`、`type` 按代码页解码 | 对齐 `GetConsoleOutputCP()` |

用同一套策略去套两条路一定有一边翻车：给真控制台强设 `cp936`，文本层吐 GBK
字节而底层仍按 UTF-8 解，反而制造出乱码。936 与 65001 均已实测通过
（`tests/test_console_encoding.py` 锁死这条不变量）。
遇到当前编码表示不了的字符降级为 `?`，而不是抛 `UnicodeEncodeError` 打断安装脚本。
CLI 状态标记一律用 ASCII 的 `[+] / [-]`，GUI 内的 emoji 不受影响（Tk 内部是 Unicode）。

## 项目结构

```
WinOCR3.0/
├── main.py                       # 多命令 CLI 入口
├── setup.bat                     # 一键安装
├── run.bat                       # 一键启动
├── requirements.txt              # 依赖
├── pyproject.toml                # 打包/安装元信息
├── winocr/
│   ├── core/                     # 组合根、事件总线、配置、管线、类型、路径
│   ├── services/                 # 六轴插件
│   │   ├── capture/
│   │   ├── ocr/
│   │   ├── translate/
│   │   ├── ai/
│   │   ├── attach/
│   │   └── persistence/
│   ├── ui/                       # UI 适配器
│   │   ├── base.py
│   │   ├── console.py            # 无界面演示
│   │   └── tk/                   # Tkinter 实现
│   │       ├── app.py            # UI 适配器实现
│   │       ├── main_window.py    # 主窗口
│   │       ├── chat_panel.py     # AI 对话面板
│   │       ├── dialogs.py        # 设置对话框
│   │       └── theme.py          # 视觉常量
│   └── version.py
├── models/v6_tiny/               # 内置 OCR 模型
├── vendor/argos_packages/        # 内置离线翻译包
└── tests/                        # 冒烟测试
```

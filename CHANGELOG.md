# WinOCR 更新日志

## 3.1.0 — 连接抽象（2026-08-13）

### 核心：API 连接抽象，消灭字段散落
- 新增 `[api.<name>]` 连接：每个平台（智谱 / 混元 / SiliconFlow / 自建 vLLM…）
  一个连接，Base URL / API Key / 文本模型 / 视觉模型 / 采样与限流参数只定义一次。
- `[ai]` 精简为 `text_connection` / `vision_connection`（引用连接名，视觉留空跟随文本）。
- `[translate]` 的 `glm_base_url / glm_model / glm_api_key` 合并为 `llm_connection`
  （留空跟随 AI 文本连接）；限流覆盖参数改名 `llm_max_output_tokens` 等。
- `[ocr]` 的 `cloud_*` 字段合并为 `cloud_connection`（留空 = 关闭云端 OCR）。
- **旧配置自动迁移**：3.0 散落字段（`glm_api_key` / `cloud_base_url` 等）加载时
  自动生成 `glm` / `glm-vision` / `glm-translate` / `cloud-ocr` / `hunyuan` 连接，
  引用自动接上；迁移不覆盖新配置显式写的值，且不会自动改写原文件。
- 连接字段级继承：翻译 / 视觉连接没填的字符串字段自动继承主连接
  （`ApiConfig.merged`），「只覆盖模型名、URL 与 Key 跟随」开箱即用。

### 采样参数可配置
- `temperature` / `top_p` 从 `glm_chat.py` 硬编码 0.7/0.9 移入连接配置，
  「API 与引擎设置 → AI / 密钥」可直接填写并持久化。

### UI
- 「API 与引擎设置」重写为连接编辑版：连接选择 / 新建 / 删除（带引用保护）、
  地址 / 密钥 / 双模型 / 采样 / 限流一页编辑；翻译页与 OCR 页改为连接下拉选择。
- 删除独立的「限流」页签：AI 限流参数并入连接编辑区，翻译 / OCR 覆盖参数留在各自页。
- 「测试文本 / 视觉 / 翻译 / OCR 连接」适配连接参数。

### 兼容性
- 3.0 配置文件无需任何手工改动，首次保存后自动转为新格式。
- `GLM_API_KEY` / `WINOCR_GLM_API_KEY` 环境变量改为覆盖 glm 连接密钥。
- 测试全部更新并通过（55 个用例，含新增旧配置迁移测试）。

---

## 3.0.0 — 插件化重构（2026-08-11）

### 架构升级
- 引入六轴插件化架构：capture / ocr / translate / ai / attach / persistence。
  往 `winocr/services/<轴>/` 下丢一个 `.py` 即可扩展，无需修改 `App`。
- 事件总线取代全局锁：UI 与业务通过 `EventBus` 通信，后台任务不直接碰界面，
  彻底解决 2.0 的 `_chatting` 状态机死锁与偶发卡死。
- 组合根依赖注入：`App.build()` 是唯一的「接线」处，所有服务实例由它装配，
  配置修改 `app.apply_config()` 一次生效，不再出现「改了配置没重载」。
- UI 适配器契约：新增 `winocr/ui/base.py`，把 UI 与业务完全拆开。
  当前 Tkinter 实现在 `winocr/ui/tk/`，未来可替换为 Web/托盘/Qt，核心层不动。
- 单一 TOML 配置：`~/.winocr/config.toml` 取代 2.0 的 `config_local.py` /
  `config_v6.yaml` / `api_settings.py` / `hotkey_settings.py`，
  不再执行配置文件，更安全、更易迁移。

### 核心层
- `core/config.py`: `AppConfig` 强类型 schema，缺字段自动回默认，支持环境变量覆盖。
- `core/paths.py`: 全应用路径唯一真相来源，支持便携模式/常规模式、`WINOCR_HOME` 覆盖。
- `core/event_bus.py`: 线程安全，订阅返回取消函数，支持一次性订阅。
- `core/pipeline.py`: 捕获 → OCR → 翻译 → AI → 持久化，所有异步步骤统一走 `run_async`。
- `core/types.py`: `Capture` / `OcrResult` / `TranslateResult` / `Attachment` / `ChatMessage` 显式契约。

### 插件移植
- OCR：`rapidocr.py` 完整保留 v6_tiny 模型加载、72 字节占位校验、按 Y 聚类分行、
  代码截图智能预处理。
- 翻译：`argos` / `bing` / `glm` / `hunyuan` / `mymemory` 全部从 2.0 移植，
  自动回退链由 `dispatcher.py` 统一调度。
- AI：`glm_chat.py` 改进为历史不保留 base64 图片，自动缩图到 1600px，避免多轮后请求体膨胀。
- 附件：新增 attach 轴，`image` / `pdf` / `office` / `plaintext` 插件化，
  替代 2.0 的 `file_attach.py` 巨型 if-else。
- 持久化：`json_history.py` 原子写、最大 500 条、支持导出 Markdown/纯文本。

### GUI 重写
- `ui/tk/main_window.py`: 顶部信息栏、操作栏、简洁/高级双模式、Alt 快捷键、状态栏。
- `ui/tk/chat_panel.py`: WorkBuddy 风格气泡面板、多模态附件（Ctrl+V / 拖拽 / 文件选择）、
  附件解析放后台线程、上下文来源显式可控。
- `ui/tk/dialogs.py`: 热键设置（按键录制、冲突检测）、API/引擎设置（测试连接）、关于对话框。
- 线程安全：所有非主线程 UI 回写统一走 `TkUi.post()`，即 `root.after(0, ...)`。
- 剪贴板不再强依赖 `pyperclip`，自动回退到 Win32 API / Tk 剪贴板。
- 译文区可编辑：从 `state=DISABLED` 改为可编辑，支持撤销历史、右键菜单、`Ctrl+A` 全选。
- 修复「中文原文 → 译英 → 点译中没反应」：显式按钮不再自动纠正目标语言；
  原文已是目标语言时改翻译文区（回译）；新增选中片段翻译。
- AI 支持任意 OpenAI 兼容接口：新增可自定义 Base URL；
  模型名、API Key、接口地址全部开放填写，兼容智谱/SiliconFlow/OneAPI/vLLM 等。
- 修复 API 设置对话框测试连接时报 `name 'glm_tm' is not defined` 的错误。
- 翻译页新增独立大模型接口覆盖：可在「API 与引擎设置 → 翻译」里单独指定 glm 的
  Base URL / 模型名 / API Key；留空自动继承「AI / 密钥」页，
  实现「对话用强模型、翻译用快模型」的分离。
- AI 模型名开放填写：新增 `glm_text_model` / `glm_vision_model` 配置项，
  「API 与引擎设置」中可自由填任意智谱基座（如 `GLM-4.7-Flash`），
  留空回落内置默认；测试连接显示实际生效的模型名。

### 命令行
- `main.py` 支持多子命令：`gui` / `console` / `doctor` / `models` / `config` / `ocr`。
- `doctor` 一键输出插件可用性、依赖状态、模型资源位置。

### 资源
- 内置 OCR 模型 `models/v6_tiny/`（约 7MB）。
- 内置 Argos 离线翻译包 `vendor/argos_packages/`（约 164MB）。
- 提供 `setup.bat`、`run.bat` 一键安装/启动。

### 移除
- 不再支持 Win7。
- 不再使用 `pyperclip` 作为必需依赖。
- 不再使用 `config_local.py` 等可执行配置文件。

---

## 2.x（历史）

2.x 系列完成了 OCR 统一为 RapidOCR、Argos 无 torch 独立实现、AI 对话、热键设置等能力。
详见 `WinOCR2.0/CHANGELOG.md`。

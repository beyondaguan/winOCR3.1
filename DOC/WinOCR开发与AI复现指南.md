# WinOCR 开发与 AI 复现指南

> 目标读者：**下一个接手这个项目的 AI 编程会话**。读完本文 + 项目源码，应能在 30 分钟内
> 理解架构、跑通测试、复现任何功能。版本锚点：3.1.0（连接抽象版，2026-08-13）。
> 配套文档：`WinOCR_开发经验与架构总结_第一性原理软件评价.md`（项目根目录）。

---

## 1. 项目是什么

Windows 桌面工具：**截图识字（OCR）→ 翻译 → AI 解读**。纯 Python + Tkinter，无框架。

| 项 | 值 |
|---|---|
| 语言/UI | Python 3.10+ / Tkinter（`winocr/ui/tk/`，可整体替换） |
| 架构 | 六轴插件化 + 组合根依赖注入 + 事件总线 |
| 配置 | 单一 TOML（`~/.winocr/config.toml` 或便携模式项目根 `config.toml`） |
| 核心依赖 | Pillow / rapidocr / onnxruntime / ctranslate2 / sentencepiece（其余可选） |
| 离线能力 | 内置 OCR 模型（models/v6_tiny，约 7MB）+ Argos 中英互译包（vendor/argos_packages，约 164MB） |
| 测试 | pytest，55 用例全过 |
| 入口 | `main.py`（gui / console / doctor / models / config / ocr 六个子命令） |

**30 秒架构速览**：`main.py` 只做参数解析 → `App().build()`（唯一接线处）→ `attach_ui(TkUi())` → `run()`。
UI 与业务完全解耦：换界面只改 `attach_ui` 那一行。

---

## 2. 从零复现（30 分钟内跑起来）

```cmd
:: 1. 准备环境（Windows 10/11，Python 3.10~3.14）
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

:: 2. 自检：看六轴插件哪些可用、缺什么依赖
.venv\Scripts\python.exe main.py doctor

:: 3. 生成配置 + 启动
.venv\Scripts\python.exe main.py config --init
run.bat                        :: 或 .venv\Scripts\python.exe main.py
```

**注意**：依赖是分层的——Pillow 是唯一必需项；`numpy/onnxruntime/rapidocr` 只服务 OCR 轴，
`ctranslate2/sentencepiece` 只服务 argos 轴，缺哪个只有那一轴不可用，程序照常启动。
`doctor` 子命令就是为验证这一点设计的。

**模型文件已内置在仓库**，不需要联网下载：

| 资源 | 位置 | 内容 |
|---|---|---|
| OCR 模型 | `models/v6_tiny/` | PP-OCRv6 tiny 三个 onnx（det 1.8MB / rec 4.5MB / cls 0.6MB） |
| Argos 翻译包 | `vendor/argos_packages/` | `translate-zh_en-1_9/`、`translate-en_zh-1_9/`（双向中英） |

> 若未来仓库瘦身删掉了模型，见第 3.3 / 4.3 节的下载来源。

---

## 3. OCR 引擎：模型来源 + 管线对接

### 3.1 引擎契约（新增引擎看这里）

`winocr/services/ocr/base.py`：

```python
class OcrEngine(ABC):
    name: str = ""          # 插件注册键，配置 [ocr].engine 用它选引擎
    display_name: str = ""
    offline: bool = True
    def recognize(self, image) -> OcrResult: ...   # 输入 PIL.Image
    def available(self) -> bool: ...                # doctor 自检用，不抛异常
    def configure(self, **kwargs) -> None: ...      # 组合根注入配置
    def warmup(self) -> bool: ...                   # 可选预热
```

新增引擎 = 在 `winocr/services/ocr/` 放一个 `.py`（继承 `OcrEngine` + 给 `name`），
`App.build()` 通过 `PluginRegistry` 自动发现，**核心代码零改动**。
重依赖必须**方法内惰性导入**（不能放模块顶部），否则"列出引擎"会强制装齐所有引擎的依赖。

### 3.2 本地引擎 rapidocr：实现细节

`winocr/services/ocr/rapidocr.py`，四个关键点（都是踩坑换来的，别改坏）：

| 点 | 实现 |
|---|---|
| 模型加载 | `_local_models()` 读 `models/v6_tiny/` 下的 `PP-OCRv6_tiny_{det,rec,cls}_infer.onnx`，det/rec 缺一即不可用（cls 可选） |
| 体积校验 | `_MIN_VALID_MODEL_SIZE = 100KB`——仓库曾出现 72 字节占位 .onnx，不挡掉会报难懂的 protobuf 错误 |
| 参数构造 | rapidocr 3.x 的 `EngineType/OCRVersion/ModelType` **必须传枚举**，传字符串被拒；本地模型路径通过 `Det.model_path / Rec.model_path / Cls.model_path` 注入，实现零联网 |
| 返回兼容 | 3.x 返回 `RapidOCROutput`（有 `.txts/.boxes/.scores`），1.x 返回 `(result, elapse)` 元组——按属性探测自适应，不靠版本号判断 |

识别后处理：`_group_by_lines()` 按 **Y 坐标聚类分行（阈值 12px）、行内按 X 排序**，还原真实排版；
`_preprocess_image()` 小图放大（<600px 放大 1.5~2 倍），并区分「代码截图」（只锐化，保留高亮色）与
「普通照片」（灰度 + 对比度 1.3 + 锐化）——代码截图灰度化会毁掉符号。

### 3.3 模型文件从哪来（若需重新获取）

- **来源**：RapidOCR 官方发布的 PP-OCRv6 tiny 模型（GitHub `RapidAI/RapidOCR` releases / ModelScope）。
  三个文件：`PP-OCRv6_tiny_det_infer.onnx`、`PP-OCRv6_tiny_rec_infer.onnx`、`PP-OCRv6_tiny_cls_infer.onnx`。
- **放哪**：`models/v6_tiny/`。
- **版本约束**：PP-OCRv6 需要 ONNX IR version 10 → `onnxruntime>=1.23.2`（requirements.txt 已注明）。

### 3.4 云端 OCR 引擎 vision_ocr：对接管线

`winocr/services/ocr/vision_ocr.py` —— 把图片发给视觉大模型（OpenAI 兼容接口）识别。

- 参数**从配置连接解析**，与注入共用唯一真相来源：
  `app.py::_cloud_ocr_kwargs()` → `config.api.merged(cloud_connection, "")` 取 `api_key/base_url/vision_model/限流`。
- `[ocr].cloud_connection` 留空 = 关闭云端 OCR（默认关闭，本地引擎为主）。
- 视觉模型路由：AI 带图对话与云端 OCR 共用连接里的 `vision_model`。
- **调试提示**：UI「测试视觉 OCR 连接」按钮必须走 `_cloud_ocr_kwargs()` 解析，不能传空串
  （曾修过"永远报请先填 Key"的假报错）。

---

## 4. 翻译引擎：如何实现 + 文件从哪来

### 4.1 架构：调度器 + 引擎表

`winocr/services/translate/`：

| 文件 | 职责 |
|---|---|
| `base.py` | `TranslateEngine` 契约：`translate(text, source, target)` / `available()` / `warmup()` / `set_config(**kw)` |
| `dispatcher.py` | `TranslateDispatcher`：持有引擎实例表 + `fallback_order` 回退链，调度器**不认识任何具体引擎** |
| `argos.py` | 离线神经翻译（ctranslate2，无 torch） |
| `glm.py` / `hunyuan.py` | 大模型翻译（OpenAI 兼容，走 `services/openai_compatible/client.py`） |
| `bing.py` / `mymemory.py` | 免费在线翻译，仅标准库 urllib，无额外依赖 |

**回退链**（配置 `[translate].fallback_order`，默认）：`argos → glm → hunyuan → bing → mymemory`。
auto 模式逐个尝试、首个成功即返回；**用户显式选了单引擎则失败就报错，不静默回退**。

**语言方向检测**（`dispatcher.detect`，踩坑点）：
- `explicit=False`（一键翻译/热键）：含中文 → 中译外，否则外译中，自动躲开"中文翻中文"空转；
- `explicit=True`（用户点了「译中」「译英」）：**只推断 source，绝不动 target**——
  早期无条件纠正导致"中文原文点译中被偷偷改成译英、看起来像按钮没反应"，已修。

### 4.2 离线引擎 argos：无 torch 独立实现（重点）

`argos.py` 直接驱动 **CTranslate2 + SentencePiece**，不依赖 `argostranslate/stanza/spacy`，
体积从 ~1.2GB 降到 ~200MB，推理参数与 argostranslate 1.11 对齐（保证输出逐字一致）：

```text
beam_size=4, length_penalty=0.2, batch=32(tokens), compute_type=auto, intra_threads=min(cpu,4)
句切分：中文按 。！？； 拉丁按 .!?; 后跟空白
```

**模型包结构**（兼容 argos 标准）：

```
vendor/argos_packages/translate-zh_en-1_9/
├── metadata.json            # {"from_code":"zh","to_code":"en",...} ← 识别语言方向
├── sentencepiece.model      # 分词器
├── model/
│   ├── model.bin            # CTranslate2 模型（约 82MB）
│   ├── shared_vocabulary.json
│   └── config.json
└── README.md / stanza/      # stanza 目录可忽略（本实现不用）
```

**搜索目录顺序**（`core/paths.py::argos_search_dirs`）：环境变量 `ARGOS_PACKAGES_DIR` →
用户目录 `~/.winocr/models/argos` → 项目 `vendor/argos_packages` → argos 官方默认位置。先找到先用。

### 4.3 Argos 包从哪来（若需重新获取）

- **来源**：Argos Translate 官方语言包（argosopentech），下载 `translate-zh_en`、`translate-en_zh`
  的 `.argosmodel` 包，解压后按上述结构放入 `vendor/argos_packages/`；
  或装 `argos-translate` 后用 `argospm install translate-zh_en` 下载。
- **版本**：仓库内置为 1.9（`metadata.json` 里 `argos_version: 1.9.0`）。

### 4.4 大模型翻译 glm/hunyuan：OpenAI 兼容客户端

`services/openai_compatible/client.py` 是统一 HTTP 客户端（urllib，无 SDK 依赖），
glm / hunyuan / vision_ocr / glm_chat 全部复用它。注入参数由 `app._translate_llm_kwargs()` 解析：
**翻译连接（`llm_connection`）填了就优先，没填跟随 AI 文本连接；混元用独立 `hunyuan` 连接密钥**。

---

## 5. 数据流与管线

`winocr/core/pipeline.py` —— 把所有步骤串成可组合、可单测的服务调用：

```text
Capture(截图/剪贴板/文件)
  → pipeline.ocr()        OcrEngine.recognize() → OcrResult
  → pipeline.translate()  TranslateDispatcher → TranslateResult
  → pipeline.chat()       AiProvider.chat() → str（可选，AI 解读）
  → pipeline.record()     json_history 持久化（原子写，上限 500 条）
UI 调用 pipeline.extract_and_translate(capture) 一条链完成「OCR → 翻译 → 记历史」
```

**异步铁律**：长任务一律 `pipeline.run_async(fn, ..., on_done, on_error)` 丢后台线程；
异常统一转事件（`Events.ERROR` + `Events.STATUS`），**绝不静默吞掉**；
非主线程回写 UI 必须走 `TkUi.post()` = `root.after(0, ...)`。

事件总线（`core/event_bus.py`）：线程安全、订阅返回取消函数、支持一次性订阅。
事件表：`OCR_START/DONE`、`TRANSLATE_START/DONE`、`CHAT_START/DONE`、`ERROR`、`STATUS`、`CONFIG_CHANGED`。

---

## 6. 配置系统与连接抽象（3.1 核心）

`winocr/core/config.py`：

| 概念 | 说明 |
|---|---|
| `AppConfig` | dataclass 强 schema，五个 section（ocr/translate/ai/hotkey/ui）+ `api` 连接表；缺字段自动回默认，解析失败不崩 |
| `[api.<name>]` | 一个平台一条连接（base_url/api_key/text_model/vision_model/temperature/top_p/限流），**只定义一次** |
| 功能引用 | `[ai].text_connection/vision_connection`、`[translate].llm_connection`、`[ocr].cloud_connection` 都只填连接名 |
| `merged()` | 字段级继承：翻译/视觉连接里**空字符串字段**继承主连接（只覆盖模型名、URL/Key 跟随），"对话用强模型、翻译用快模型"开箱即用 |
| 旧配置迁移 | 3.0 的 `glm_api_key`/`cloud_*` 等散落字段加载时自动转成 `glm`/`glm-vision`/`glm-translate`/`cloud-ocr`/`hunyuan` 连接；**只补空缺不覆盖新值、不自动改写原文件** |
| 环境变量覆盖 | `GLM_API_KEY`（覆盖 glm 连接密钥，免落盘）、`WINOCR_MODEL_TYPE` |

**运行期生效**：`app.apply_config()` 把配置重新注入所有已实例化服务并落盘——
组合根是唯一接线处，杜绝"改了配置没重载"。

**迁移实现的两个坑（勿踩）**：
- `from __future__ import annotations` 下 dataclass 的 `f.type` 是字符串 `'str'` 而非类型对象，
  `f.type is str` 恒 False → 判断字段类型必须用辅助函数 `_is_str_field()`。
- 数字字段用 `None` 标记"旧配置没写"，否则默认值会覆盖 TOML 里的新值。

---

## 7. 关键设计决策速查（为什么这么写）

| 决策 | 动机 | 文件 |
|---|---|---|
| 组合根依赖注入 | 2.0 接线散落各处 →"改了配置没重载"常见 bug；3.0 收敛到 `App.build()` 一处 | `core/app.py` |
| 插件注册表 + 惰性导入 | 加引擎=丢一个 .py；发现阶段不触发重依赖导入 | `core/registry.py` |
| 事件总线 | 2.0 全局 `_chatting` 状态机死锁 → 总线 + 异步回调根治 | `core/event_bus.py` |
| 单一 TOML 配置 | 不再执行 `config_local.py`（可执行配置是安全隐患） | `core/config.py` |
| 连接抽象 | 消灭「同名不同义/同义不同名/留空魔法」三乱 | `[api.*]` + `merged()` |
| 单实例锁 | 多开进程同时响应全局热键 → 窗口堆叠；命名 Mutex 拉起已有窗口 | `main.py::cmd_gui` |
| Alt 快捷键整体移除 | Windows 粘滞键/输入法让裸按字母带 Alt 位 → 误触（按 A 关面板）；全改按钮 | `ui/tk/main_window.py` |
| 控制台编码双轨 | 真控制台走 WriteConsoleW 天生 Unicode 安全只调 errors；管道才对齐代码页；.bat 必须 GBK+CRLF | `main.py::_init_console` |
| 忙标志超时恢复 | `_busy` 会被未触发的回调永久占住 → `_busy_since` + 120s 自动清零 | `ui/tk/chat_panel.py` |

---

## 8. 测试体系

```cmd
.venv\Scripts\python.exe -m pytest tests/ -q        # 55 用例全过
```

| 测试文件 | 覆盖 |
|---|---|
| `test_smoke.py` | 插件发现、管线冒烟 |
| `test_openai_compatible.py` | OpenAI 兼容客户端、AI 注入、配置往返 |
| `test_translate_llm_config.py` | 连接语义、旧配置迁移、翻译连接继承 |
| `test_translate_direction.py` | 语言方向检测（含 explicit 语义） |
| `test_console_encoding.py` | 控制台编码不变量（936/65001 矩阵） |
| `test_hotkey_gate.py` | 退出热键闸门 |
| `test_ai_base_url.py` | AI Base URL 注入 |
| `test_gui_smoke.py` | Tk 气泡/附件冒烟 |

**改代码后必跑**：相关测试 + `python main.py doctor`。测试里要显式 `os.environ.pop("GLM_API_KEY")`
防环境变量污染断言。

---

## 9. 常见坑速查表（给 AI 编程的避雷清单）

| 坑 | 正确做法 |
|---|---|
| Tkinter 只读可复制 Text | 不要 `state=DISABLED`（连选择都禁）；绑 `<KeyPress>` 且 `event.state & 0x4`（Ctrl）放行、方向键放行、其它 `return "break"`。**不要绑 `<Key>`**（不区分 modifier，会拦 Ctrl+C） |
| Text 无 wraplength | 用外层 Frame + `fill=X + expand=True` 自适应；**不要固定 width + pack_propagate(False)**（窄画布下气泡被裁到画布外） |
| Tk 拖放文件 | 原生 WM_DROPFILES 不工作；必须 `tkinterdnd2` 且根窗口是 `TkinterDnD.Tk()`（`ui/tk/app.py::run` 已兼容两者） |
| dataclass f.type | `from __future__ import annotations` 下是字符串，判断类型用辅助函数 |
| rapidocr 参数 | `EngineType/OCRVersion/ModelType` 必须传枚举；模型 onnx 低于 100KB 视为占位文件 |
| 硅基流动免费档 | POST 冷启动 60~97s 偶发（非配置错）；诊断三步：GET /v1/models → 直接 POST → `App().build()` 内部 `ai.chat()`；连接超时建议 120s |
| openpyxl | 3.1.5 `cell.fill = None` 抛 TypeError；`PatternFill(patternType=..., fgColor=...)` 必须关键字 |
| openpyxl 环境坑 | Write 工具写「项目根目录」新文件在 escalation 后 Bash 不可见，写 `winocr/` 子目录稳定可见——临时脚本放 winocr/ 下执行 |
| 全局热键 | `keyboard` 需管理员权限；失败时窗口内按钮仍可用 |

---

## 10. 版本历史脉络

| 版本 | 核心变化 |
|---|---|
| 2.x | OCR 统一 RapidOCR、Argos 无 torch 实现、AI 对话雏形、热键设置；全局状态机易死锁 |
| 3.0.0（2026-08-11） | **六轴插件化 + 组合根 + 事件总线**：根治死锁；单一 TOML 配置；UI 契约化；内置离线模型；移除 Win7/pyperclip/config_local.py |
| 3.1.0（2026-08-13） | **API 连接抽象**：`[api.*]` 连接表 + 功能引用连接名 + 旧配置自动迁移 + 字段级继承；temperature/top_p 可配置；设置界面重写为连接编辑版；Alt 快捷键整体移除；单实例锁；tkinterdnd2 拖放 |

---

## 11. 待办（第一性原理评价结论，未实施）

- **P0**：砍云端视觉 OCR、PDF/Word/Excel 附件解析（或降为可选依赖）
- **P1**：API Key DPAPI 加密、AI 对话历史跨会话持久化
- **P2**：流式输出（SSE）、必要时换 WebView（UI 契约已铺路）

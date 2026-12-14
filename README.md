# ComfyUI 实时画布网关 (ComfyUI Live Canvas Gateway)

[简体中文](#简体中文) | [English](#english)

---

<a name="简体中文"></a>
## 简体中文

### 项目简介

**ComfyUI 实时画布网关 (ComfyUI Live Canvas Gateway)** 是一款轻量级本地 API 网关工具，能够将浏览器中正在运行的 ComfyUI 网页画布直接转换为兼容标准 OpenAI 生图（`/v1/images/generations`）与对话（`/v1/chat/completions`）协议的后端服务。

与传统 ComfyUI API 调用方式不同，本项目**无需导出或维护 API 格式的 JSON 工作流文件**，也**无需修改原有工作流的连线结构**。通过非破坏性的节点标题标签机制，外部前端或局域网内的其他设备可直接驱动当前浏览器画布实时执行生成任务，实现“所见即所得”的工作流调度。

---

### 核心特性

- **零导出、零结构侵入**：直接对接浏览器实时画布状态。在 ComfyUI 网页端调整连线、切换模型或增减节点后，外部调用即时生效。
- **基于节点标签的精准制导**：只需在节点标题（Title）前添加英文标签即可接管对应参数或输出，网关顶部面板提供实时识别状态检测与一键复制功能。
- **双模式自适应切换（`[BYPASS]`）**：支持自动识别外部请求是否携带自定义分辨率。当外部传入宽高参数时，网关自动将标记了 `[BYPASS]` 的分辨率/比例选择器临时设为绕过（Bypass），参数注入并提交排队后瞬间恢复启用，不影响本地网页端手动生图。
- **内置 ComfyUI 前端插件管理器**：内置轻量级前端扩展脚本，支持在网关 GUI 内一键安装、覆盖更新与卸载插件，自动完成目录部署与端口配置同步。
- **高可用队列与任务熔断**：内置异步串行任务锁，防止并发请求冲突；支持自动感知 ComfyUI 网页端手动取消任务并释放队列，提供一键强制重置队列功能。
- **高级采样器控制（可选）**：支持在设置中开启「采样器调整」及「多采样器（测试模块）」，可对单层或多层（2~6 个）KSampler 独立配置 `Steps`、`CFG`、`Denoise` 与 `Seed`。
- **侧边图片储备预览窗**：内置图像预览面板，支持原图双击查看与单张导出，提供「临时储备（退出自动清理）/ 永久储备 / 纯透传」三种存储策略。

---

### 节点标签规范

在 ComfyUI 网页画布中，右键点击目标节点 $\rightarrow$ 选择 **改名（Title）**，在原有标题前添加以下标签：

| 标签 | 级别 | 适用节点类型 | 功能说明 |
| :--- | :--- | :--- | :--- |
| `[POS]` | **必填** | 正向提示词文本框 | 接收外部请求或网关直传的正向提示词内容。 |
| `[OUT]` | **建议** | 最终成品保存/预览节点 | 精准锁定最终输出图像（如高清修复/二采后的输出节点），忽略中间过程图；未标记时默认抓取最后生成的图像。 |
| `[NEG]` | 选填 | 负向提示词文本框 | 接收负向提示词；若外部请求未包含负向词，则保留画布原有内容。 |
| `[SIZE]` | 选填 | `EmptyLatentImage`（空 Latent） | 允许外部请求动态覆盖出图宽度（`width`）与高度（`height`）。 |
| `[BYPASS]` | 选填 | 比例/分辨率选择器节点 | 当外部请求自带自定义尺寸时自动临时绕过该节点，提交队列后立即恢复启用。 |
| `[SAMPLER]` | 选填 | `KSampler` 采样器节点 | 需在网关设置中开启「采样器调整」后生效，用于接管步数、CFG、重绘幅度与随机种子。 |
| `[SAMPLER1..N]` | 选填 | `KSampler` 采样器节点 | 需开启「多采样器（测试模块）」后生效，用于对多阶段采样工作流进行分层独立调参。 |

---

### 快速开始

> **网络前提提示**：若通过局域网内的其他设备调用本网关，**请务必确保两台设备处于同一个局域网下（连接同一 Wi-Fi 或同一台路由器，且未启用 AP 隔离）**，并在首次启动时允许 Windows 防火墙放行网络访问。

#### 方式一：使用绿色发布包（推荐）

1. 前往本仓库右侧 **[Releases](../../releases)** 下载最新压缩包并解压至任意目录。
2. 双击运行 `ComfyUI_实时网关.exe`。
3. 点击网关顶部 **「🧩 安装插件」** 按钮，在弹出的目录窗口中选择你的 `ComfyUI` 根目录（或 `custom_nodes` 文件夹）。
4. 提示部署成功后，**完全重启一次 ComfyUI 后台**并打开网页画布。当网关状态栏显示绿灯 `● 已连接 ComfyUI 网页画布（就绪）` 时，即表示连接建立。
5. 按照上表为画布节点添加对应标签，点击网关顶部 **「复制地址」**，将 API 地址（格式为 `http://<局域网IP>:8000/v1`）填入兼容 OpenAI 协议的前端即可使用。

#### 方式二：从源码运行

**环境要求**：Python 3.10 及以上版本。

```bash
# 1. 克隆仓库
git clone [https://github.com/你的用户名/ComfyUI-Live-Canvas-Gateway.git](https://github.com/你的用户名/ComfyUI-Live-Canvas-Gateway.git)
cd ComfyUI-Live-Canvas-Gateway

# 2. 安装依赖
pip install fastapi uvicorn pydantic pillow

# 3. 启动网关
python ComfyOP_Studio.py

```

---

### API 接口兼容说明

* **模型列表**：`GET /v1/models`（默认模型 ID：`comfyui-live-canvas`）
* **标准生图接口**：`POST /v1/images/generations`
* 支持参数：`prompt`、`negative_prompt`、`size`（如 `"1024x1024"`）、`width`、`height`、以及可选的 `steps`、`cfg`、`denoise`、`seed`、`samplers`。


* **对话生图接口**：`POST /v1/chat/completions`
* 自动提取最新一条用户消息作为正向提示词，并以 Markdown Base64 图像格式返回生成结果。



---

### 开源协议

本项目基于 [MIT License](https://www.google.com/search?q=LICENSE) 开源。

---

## English

### Overview

**ComfyUI Live Canvas Gateway** is a lightweight local API gateway that turns an active ComfyUI web canvas in your browser into an OpenAI-compatible image generation backend (`/v1/images/generations` and `/v1/chat/completions`).

Unlike traditional ComfyUI API integrations, this project **requires no API-format JSON exports** and **no structural modifications to your existing workflows**. By using non-destructive node title tags, external frontends or other devices on your local network can directly drive your live ComfyUI canvas in real time—achieving true WYSIWYG (What You See Is What You Get) workflow orchestration.

---

### Key Features

* **Zero Export & Non-Destructive**: Connects directly to the live browser canvas. Any node adjustments, LoRA swaps, or wiring changes made in the ComfyUI web UI take effect immediately on subsequent API calls.
* **Tag-Based Node Targeting**: Control specific workflow nodes simply by prefixing their titles with standardized tags. The gateway top bar provides real-time tag detection and one-click copy buttons.
* **Smart Dual-Mode Switching (`[BYPASS]`)**: When an external request specifies custom dimensions, nodes tagged with `[BYPASS]` (such as aspect-ratio selectors) are temporarily bypassed during prompt injection and immediately restored once queued—leaving local manual generation unaffected.
* **Built-In ComfyUI Extension Manager**: Bundles the frontend JavaScript extension inside the standalone executable, supporting one-click installation, updates, uninstallation, and automatic port synchronization.
* **Serial Queue Lock & Cancellation Sync**: Prevents concurrent request collisions via an async queue lock, automatically detects manual task cancellations in the ComfyUI web UI within seconds, and provides a manual queue reset control.
* **Optional Sampler Overrides**: Includes toggleable single-sampler and experimental multi-sampler (`2–6` stages) controls for `Steps`, `CFG`, `Denoise`, and `Seed`.
* **Image Cache & Preview Sidebar**: Features real-time thumbnail previews, double-click full-resolution inspection, single-image export, and three storage modes (`Temporary`, `Permanent`, or `Disabled`).

---

### Node Tag Reference

In the ComfyUI web canvas, right-click the target node $\rightarrow$ select **Title**, and prepend one of the following tags:

| Tag | Requirement | Target Node | Description |
| --- | --- | --- | --- |
| `[POS]` | **Required** | Positive Prompt Text Node | Receives the positive prompt from external clients or the gateway's direct input panel. |
| `[OUT]` | **Recommended** | Final Save/Preview Image Node | Locks onto the final output image (e.g., after upscaling/second pass), ignoring intermediate previews. Defaults to the last generated image if omitted. |
| `[NEG]` | Optional | Negative Prompt Text Node | Receives the negative prompt; preserves the canvas's existing text if omitted by the client. |
| `[SIZE]` | Optional | `EmptyLatentImage` Node | Dynamically overrides output `width` and `height` from incoming requests. |
| `[BYPASS]` | Optional | Resolution/Ratio Selector Node | Temporarily bypassed when custom dimensions are passed externally, then immediately re-enabled. |
| `[SAMPLER]` | Optional | `KSampler` Node | Active when **Sampler Adjustment** is enabled in Settings; overrides `Steps`, `CFG`, `Denoise`, and `Seed`. |
| `[SAMPLER1..N]` | Optional | `KSampler` Node | Active when **Multi-Sampler (Experimental)** is enabled; independently configures multi-pass sampling stages. |

---

### Quick Start

> **Network Prerequisite**: When connecting from other devices on your local network, **ensure both devices are connected to the same LAN (same Wi-Fi / router, with AP isolation disabled)**, and allow the application through Windows Firewall on first launch.

#### Option 1: Standalone Release Package (Recommended)

1. Download the latest archive from **[suspicious link removed]** and extract it.
2. Run `ComfyUI_实时网关.exe`.
3. Click **Install Plugin (`🧩 安装插件`)** in the top bar and select your `ComfyUI` root directory (or `custom_nodes` folder).
4. **Fully restart ComfyUI** and open the web UI. Once the gateway status indicator turns green, the bridge is ready.
5. Tag your canvas nodes according to the table above, copy the gateway API URL (`http://<LAN-IP>:8000/v1`), and paste it into any OpenAI-compatible frontend.

#### Option 2: Run from Source

**Requirements**: Python 3.10+

```bash
# 1. Clone the repository
git clone [https://github.com/your-username/ComfyUI-Live-Canvas-Gateway.git](https://github.com/your-username/ComfyUI-Live-Canvas-Gateway.git)
cd ComfyUI-Live-Canvas-Gateway

# 2. Install dependencies
pip install fastapi uvicorn pydantic pillow

# 3. Launch the gateway
python ComfyOP_Studio.py

```

---

### Supported Endpoints

* **List Models**: `GET /v1/models` (Model ID: `comfyui-live-canvas`)
* **Image Generations**: `POST /v1/images/generations`
* Accepts `prompt`, `negative_prompt`, `size` (e.g., `"1024x1024"`), `width`, `height`, and optional `steps`, `cfg`, `denoise`, `seed`, and `samplers`.


* **Chat Completions**: `POST /v1/chat/completions`
* Extracts the latest user message as the positive prompt and returns the generated image as a Base64 Markdown image payload.



---

### License

This project is licensed under the [MIT License](https://www.google.com/search?q=LICENSE).

```

```

import asyncio, base64, io, json, os, random, re, shutil, socket, sys, threading, time, urllib.request, uuid
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# ================= 内嵌 ComfyUI 前端插件代码（单文件分发核心） =================
PLUGIN_DIR_NAME = "ComfyUI-OP-LiveSync"

EMBEDDED_INIT_PY = '''NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
WEB_DIRECTORY = "./js"
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
'''

EMBEDDED_REMOTE_SYNC_JS = r'''import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

app.registerExtension({
    name: "OP.LiveWebBackend",
    async setup() {
        const GATEWAY = "http://127.0.0.1:__GATEWAY_PORT__";
        const DRY_RUN = false;
        let isDispatching = false;

        function setNodeText(node, text) {
            if (!node || !node.widgets) return false;
            const w = node.widgets.find(w =>
                w.type === "customtext" ||
                w.name === "文本输入" ||
                w.name === "text" ||
                w.name === "string" ||
                (w.inputEl && w.inputEl.tagName === "TEXTAREA")
            );
            if (!w) return false;
            w.value = text;
            if (w.inputEl) w.inputEl.value = text;
            if (w.callback) w.callback(text);
            return true;
        }

        function setNodeSize(node, width, height) {
            if (!node || !node.widgets || !width || !height) return;
            const wWidget = node.widgets.find(w => w.name === "width" || w.name === "宽度");
            const hWidget = node.widgets.find(w => w.name === "height" || w.name === "高度");
            if (wWidget) {
                wWidget.value = width;
                if (wWidget.callback) wWidget.callback(width);
            }
            if (hWidget) {
                hWidget.value = height;
                if (hWidget.callback) hWidget.callback(height);
            }
        }

        function setNodeSampler(node, steps, cfg, seed, denoise) {
            if (!node || !node.widgets) return;
            if (steps !== null && steps !== undefined && steps > 0) {
                const w = node.widgets.find(w => w.name === "steps" || w.name === "步数");
                if (w) {
                    w.value = parseInt(steps, 10);
                    if (w.callback) w.callback(w.value);
                }
            }
            if (cfg !== null && cfg !== undefined && cfg > 0) {
                const w = node.widgets.find(w => w.name === "cfg" || w.name === "cfg_scale" || w.name === "提示词引导系数");
                if (w) {
                    w.value = parseFloat(cfg);
                    if (w.callback) w.callback(w.value);
                }
            }
            if (denoise !== null && denoise !== undefined && denoise >= 0 && denoise <= 1) {
                const w = node.widgets.find(w => w.name === "denoise" || w.name === "降噪" || w.name === "重绘幅度");
                if (w) {
                    w.value = parseFloat(denoise);
                    if (w.callback) w.callback(w.value);
                }
            }
            if (seed !== null && seed !== undefined) {
                const w = node.widgets.find(w => w.name === "seed" || w.name === "noise_seed" || w.name === "种子" || w.name === "随机种");
                if (w) {
                    w.value = parseInt(seed, 10);
                    if (w.callback) w.callback(w.value);
                }
            }
        }

        function scanTags() {
            const nodes = (app.graph && app.graph._nodes) ? app.graph._nodes : [];
            const isActive = (n) => n.mode === 0 || n.mode === undefined;

            const multiSet = new Set();
            for (const n of nodes) {
                if (!n.title || !isActive(n)) continue;
                const matches = n.title.matchAll(/\[SAMPLER(\d+)\]/g);
                for (const m of matches) {
                    multiSet.add(m[1]);
                }
            }

            return {
                pos: nodes.some(n => n.title && n.title.includes("[POS]") && isActive(n)) ? 1 : 0,
                neg: nodes.some(n => n.title && n.title.includes("[NEG]") && isActive(n)) ? 1 : 0,
                size: nodes.some(n => n.title && n.title.includes("[SIZE]") && isActive(n)) ? 1 : 0,
                out: nodes.some(n => n.title && n.title.includes("[OUT]") && isActive(n)) ? 1 : 0,
                bypass: nodes.some(n => n.title && n.title.includes("[BYPASS]")) ? 1 : 0,
                sampler: nodes.some(n => n.title && n.title.includes("[SAMPLER]") && isActive(n)) ? 1 : 0,
                s_active: Array.from(multiSet).sort((a, b) => Number(a) - Number(b)).join(",")
            };
        }

        async function pollLoop() {
            while (true) {
                try {
                    const t = scanTags();
                    const resp = await fetch(
                        `${GATEWAY}/api/poll?pos=${t.pos}&neg=${t.neg}&size=${t.size}&out=${t.out}&bypass=${t.bypass}&sampler=${t.sampler}&s_active=${encodeURIComponent(t.s_active)}`
                    );
                    if (resp.ok) {
                        const msg = await resp.json();
                        if (msg.action === "run" && !isDispatching) {
                            isDispatching = true;
                            const nodes = app.graph._nodes || [];
                            const isActive = (n) => n.mode === 0 || n.mode === undefined;
                            const posNode = nodes.find(n => n.title && n.title.includes("[POS]") && isActive(n));
                            const negNode = nodes.find(n => n.title && n.title.includes("[NEG]") && isActive(n));
                            const sizeNode = nodes.find(n => n.title && n.title.includes("[SIZE]") && isActive(n));
                            const outNode = nodes.find(n => n.title && n.title.includes("[OUT]") && isActive(n));
                            const bypassNodes = nodes.filter(n => n.title && n.title.includes("[BYPASS]"));
                            const outNodeId = outNode ? String(outNode.id) : "";

                            const prevModes = bypassNodes.map(n => ({ node: n, mode: n.mode }));
                            const needBypass = msg.width > 0 && msg.height > 0 && bypassNodes.length > 0;
                            if (needBypass) {
                                bypassNodes.forEach(n => { n.mode = 4; });
                            }

                            if (posNode) setNodeText(posNode, msg.pos);
                            if (negNode && msg.neg && msg.neg.trim() !== "") setNodeText(negNode, msg.neg);
                            if (sizeNode && msg.width > 0 && msg.height > 0) {
                                setNodeSize(sizeNode, msg.width, msg.height);
                            }

                            if (msg.sampler_enabled) {
                                if (msg.multi_sampler && Array.isArray(msg.samplers)) {
                                    for (const sp of msg.samplers) {
                                        const tag = `[SAMPLER${sp.index}]`;
                                        const targets = nodes.filter(n => n.title && n.title.includes(tag) && isActive(n));
                                        targets.forEach(n => setNodeSampler(n, sp.steps, sp.cfg, sp.seed, sp.denoise));
                                    }
                                } else {
                                    const samplerNodes = nodes.filter(n => n.title && n.title.includes("[SAMPLER]") && isActive(n));
                                    samplerNodes.forEach(n => setNodeSampler(n, msg.steps, msg.cfg, msg.seed, msg.denoise));
                                }
                            }

                            app.graph.setDirtyCanvas(true, true);

                            const origQueuePrompt = api.queuePrompt.bind(api);
                            try {
                                if (!DRY_RUN) {
                                    api.queuePrompt = async function (number, data) {
                                        try {
                                            const res = await origQueuePrompt(number, data);
                                            if (res && res.prompt_id) {
                                                fetch(`${GATEWAY}/api/report`, {
                                                    method: "POST",
                                                    headers: { "Content-Type": "application/json" },
                                                    body: JSON.stringify({
                                                        task_id: msg.task_id,
                                                        prompt_id: res.prompt_id,
                                                        out_node_id: outNodeId
                                                    })
                                                }).catch(() => {});
                                            }
                                            return res;
                                        } finally {
                                            api.queuePrompt = origQueuePrompt;
                                        }
                                    };
                                    await app.queuePrompt(0, 1);
                                }
                            } finally {
                                api.queuePrompt = origQueuePrompt;
                                if (needBypass) {
                                    prevModes.forEach(item => { item.node.mode = item.mode; });
                                    app.graph.setDirtyCanvas(true, true);
                                }
                                isDispatching = false;
                            }
                        }
                    }
                } catch (e) {
                    isDispatching = false;
                }
                await new Promise(r => setTimeout(r, 600));
            }
        }
        pollLoop();
    }
});
'''

# ================= 基础路径与持久化配置 =================
BASE_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "gateway_config.json")
TEMP_CACHE_DIR = os.path.join(BASE_DIR, "temp_cache")
DEFAULT_SAVE_DIR = os.path.join(BASE_DIR, "saved_images")

DEFAULT_CONFIG = {
    "cache_mode": "temp",          # "temp" 临时储备 | "permanent" 永久储备 | "off" 关闭
    "save_dir": DEFAULT_SAVE_DIR,  # 永久储备保存目录
    "auto_ip": True,               # 自动适配局域网 IP
    "custom_ip": "",               # 手动 IP
    "port": 8000,                  # 网关监听端口
    "comfy_url": "http://127.0.0.1:8188",
    "js_path": "",                 # remote_sync.js 路径（改端口时自动联动）
    "confirm_on_close": True,      # 关闭窗口时二次确认防误关
    "enable_sampler": False,       # 采样器调整开关（默认关闭）
    "multi_sampler": False,        # 多采样器开关（测试模块，默认关闭）
    "sampler_count": 2             # 多采样器数量（2~6）
}

def load_config() -> dict:
    cfg = DEFAULT_CONFIG.copy()
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    cfg.update(data)
        except Exception:
            pass
    try:
        cfg["sampler_count"] = max(2, min(6, int(cfg.get("sampler_count", 2))))
    except Exception:
        cfg["sampler_count"] = 2
    return cfg

def save_config(cfg: dict):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def resolve_custom_nodes_dir(selected_dir: str) -> str | None:
    """智能识别用户选择的是 ComfyUI 根目录、秋叶启动器目录还是 custom_nodes 目录"""
    if not selected_dir or not os.path.isdir(selected_dir):
        return None
    norm = os.path.abspath(selected_dir)
    if os.path.basename(norm).lower() == "custom_nodes":
        return norm
    direct_cn = os.path.join(norm, "custom_nodes")
    if os.path.isdir(direct_cn):
        return direct_cn
    nested_cn = os.path.join(norm, "ComfyUI", "custom_nodes")
    if os.path.isdir(nested_cn):
        return nested_cn
    return None

def install_or_update_plugin(selected_dir: str, port: int) -> tuple[bool, str, str]:
    cn_dir = resolve_custom_nodes_dir(selected_dir)
    if not cn_dir:
        return False, "未在所选目录中找到 custom_nodes 文件夹，请重新选择 ComfyUI 根目录或 custom_nodes 目录。", ""
    try:
        plugin_root = os.path.join(cn_dir, PLUGIN_DIR_NAME)
        js_dir = os.path.join(plugin_root, "js")
        os.makedirs(js_dir, exist_ok=True)

        init_path = os.path.join(plugin_root, "__init__.py")
        js_path = os.path.join(js_dir, "remote_sync.js")

        with open(init_path, "w", encoding="utf-8") as f:
            f.write(EMBEDDED_INIT_PY)

        js_code = EMBEDDED_REMOTE_SYNC_JS.replace("__GATEWAY_PORT__", str(port))
        with open(js_path, "w", encoding="utf-8") as f:
            f.write(js_code)

        return True, f"插件已成功部署至：\n{plugin_root}", js_path
    except Exception as e:
        return False, f"写入插件文件失败：{e}", ""

def uninstall_plugin_by_js(js_path: str) -> tuple[bool, str]:
    if not js_path:
        return False, "当前未记录插件安装路径。"
    # js_path 形如 .../custom_nodes/ComfyUI-OP-LiveSync/js/remote_sync.js
    js_dir = os.path.dirname(os.path.abspath(js_path))
    plugin_root = os.path.dirname(js_dir)
    if os.path.basename(plugin_root) != PLUGIN_DIR_NAME or not os.path.isdir(plugin_root):
        return False, "未找到已安装的 ComfyUI-OP-LiveSync 插件目录。"
    try:
        shutil.rmtree(plugin_root)
        return True, f"已彻底卸载并移除目录：\n{plugin_root}"
    except Exception as e:
        return False, f"卸载失败：{e}"

def sync_port_to_js(js_path: str, new_port: int) -> tuple[bool, str]:
    if not js_path or not os.path.isfile(js_path):
        return False, "未配置或找不到 remote_sync.js"
    try:
        with open(js_path, "r", encoding="utf-8") as f:
            content = f.read()
        pattern = r'(const\s+GATEWAY\s*=\s*"http://127\.0\.0\.1:)\d+(";)'
        new_content, count = re.subn(pattern, rf'\g<1>{new_port}\g<2>', content)
        if count == 0:
            return False, "JS 中未匹配到 GATEWAY 端口定义"
        with open(js_path, "w", encoding="utf-8") as f:
            f.write(new_content)
        return True, f"已同步更新 remote_sync.js 端口为 {new_port}"
    except Exception as e:
        return False, f"写入 JS 失败: {e}"

config = load_config()

# ================= 核心网关服务 =================
api_app = FastAPI()
api_app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)

local_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

last_heartbeat = 0.0
is_connected = False
last_tags: dict | None = None
task_queue: list[dict] = []
pending_tasks: dict[str, asyncio.Future] = {}
generation_lock: asyncio.Lock | None = None
active_jobs = 0
reset_epoch = 0
gui_callback = None

ui_sampler_params: dict[str, int | float | None] = {
    "steps": None,
    "cfg": None,
    "denoise": None,
    "seed": None
}
ui_multi_sampler_params: dict[int, dict[str, int | float | None]] = {
    i: {"steps": None, "cfg": None, "denoise": None, "seed": None} for i in range(1, 7)
}

@api_app.middleware("http")
async def log_all_requests(request: Request, call_next):
    if request.url.path != "/api/poll" and gui_callback:
        gui_callback("log", f"[抓包] {request.method} {request.url.path}")
    return await call_next(request)

class OPImageRequest(BaseModel):
    model: str = "comfyui-live-canvas"
    prompt: str
    negative_prompt: str = ""
    size: str = ""
    width: int = 0
    height: int = 0
    steps: int | None = None
    cfg: float | None = None
    cfg_scale: float | None = None
    denoise: float | None = None
    seed: int | None = None
    samplers: list[dict] | None = None

class ReportRequest(BaseModel):
    task_id: str
    prompt_id: str
    out_node_id: str = ""

def parse_size(size_str: str = "", w: int = 0, h: int = 0) -> tuple[int, int]:
    if size_str and "x" in size_str.lower():
        try:
            parts = size_str.lower().split("x")
            w, h = int(parts[0].strip()), int(parts[1].strip())
        except Exception:
            pass
    if w > 0 and h > 0:
        return (max(64, (w // 8) * 8), max(64, (h // 8) * 8))
    return (0, 0)

def opt_int(val) -> int | None:
    try:
        return int(val) if val is not None and str(val).strip() != "" else None
    except Exception:
        return None

def opt_float(val) -> float | None:
    try:
        return float(val) if val is not None and str(val).strip() != "" else None
    except Exception:
        return None

def fetch_url_bytes(url: str) -> bytes:
    return local_opener.open(url, timeout=15).read()

def save_cached_image(img_data: bytes, used_node: str) -> str:
    mode = config.get("cache_mode", "temp")
    if mode == "off":
        return ""
    target_dir = TEMP_CACHE_DIR if mode == "temp" else (config.get("save_dir") or DEFAULT_SAVE_DIR)
    os.makedirs(target_dir, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    fname = f"{ts}_n{used_node}_{uuid.uuid4().hex[:4]}.png"
    fpath = os.path.join(target_dir, fname)
    with open(fpath, "wb") as f:
        f.write(img_data)
    return fpath

def force_reset_queue():
    global reset_epoch
    reset_epoch += 1
    task_queue.clear()
    for tid, fut in list(pending_tasks.items()):
        if not fut.done():
            try:
                fut.get_loop().call_soon_threadsafe(fut.cancel)
            except Exception:
                pass
    pending_tasks.clear()

@api_app.get("/api/poll")
async def browser_poll(
    pos: int = 0,
    neg: int = 0,
    size: int = 0,
    out: int = 0,
    bypass: int = 0,
    sampler: int = 0,
    s_active: str = ""
):
    global last_heartbeat, is_connected, last_tags
    last_heartbeat = time.time()
    active_set = {x.strip() for x in s_active.split(",") if x.strip().isdigit()}
    cur_tags = {
        "pos": bool(pos),
        "neg": bool(neg),
        "size": bool(size),
        "out": bool(out),
        "bypass": bool(bypass),
        "sampler": bool(sampler),
        "multi_active": tuple(sorted(active_set, key=int))
    }

    if not is_connected:
        is_connected = True
        last_tags = cur_tags
        if gui_callback:
            gui_callback("status", True)
            gui_callback("tags", cur_tags)
            gui_callback("log", "[系统] ComfyUI 浏览器画布已成功接入！")
    elif cur_tags != last_tags:
        last_tags = cur_tags
        if gui_callback:
            gui_callback("tags", cur_tags)

    if task_queue:
        return task_queue.pop(0)
    return {"action": "idle"}

@api_app.post("/api/report")
async def browser_report(req: ReportRequest):
    fut = pending_tasks.get(req.task_id)
    if fut and not fut.done():
        fut.get_loop().call_soon_threadsafe(fut.set_result, (req.prompt_id, req.out_node_id))
    return {"ok": True}

@api_app.get("/models")
@api_app.get("/v1/models")
@api_app.get("/v1/v1/models")
def list_models():
    return {"object": "list", "data": [{"id": "comfyui-live-canvas", "object": "model"}]}

def resolve_single_sampler(
    req_steps: int | None,
    req_cfg: float | None,
    req_denoise: float | None,
    req_seed: int | None,
    fallback: dict
) -> tuple[dict, str]:
    f_steps = req_steps if (req_steps is not None and req_steps > 0) else fallback.get("steps")
    f_cfg = req_cfg if (req_cfg is not None and req_cfg > 0) else fallback.get("cfg")
    f_denoise = req_denoise if (req_denoise is not None and 0.0 <= req_denoise <= 1.0) else fallback.get("denoise")
    raw_seed = req_seed if (req_seed is not None) else fallback.get("seed")

    f_seed = None
    parts = []
    if f_steps is not None:
        parts.append(f"Steps={f_steps}")
    if f_cfg is not None:
        parts.append(f"CFG={f_cfg}")
    if f_denoise is not None:
        parts.append(f"Denoise={f_denoise}")
    if raw_seed is not None:
        if raw_seed == -1:
            f_seed = random.randint(1, 2**50 - 1)
            parts.append(f"Seed={f_seed}(随机)")
        else:
            f_seed = raw_seed
            parts.append(f"Seed={f_seed}")

    return {"steps": f_steps, "cfg": f_cfg, "denoise": f_denoise, "seed": f_seed}, " ".join(parts)

async def run_comfy_and_get_b64(
    pos: str,
    neg: str = "",
    width: int = 0,
    height: int = 0,
    steps: int | None = None,
    cfg: float | None = None,
    denoise: float | None = None,
    seed: int | None = None,
    samplers: list[dict] | None = None
) -> str:
    global generation_lock, active_jobs
    if generation_lock is None:
        generation_lock = asyncio.Lock()

    if time.time() - last_heartbeat > 5.0:
        if gui_callback:
            gui_callback("log", "[拦截] 收到生图请求，但浏览器未连接 ComfyUI！")
        raise HTTPException(status_code=503, detail="ComfyUI 浏览器未连接")

    my_epoch = reset_epoch
    active_jobs += 1
    if gui_callback:
        gui_callback("queue", active_jobs)
        if active_jobs > 1:
            gui_callback("log", f"[排队] 当前有任务运行中，新请求已自动进入队列（排队数: {active_jobs}）")

    try:
        async with generation_lock:
            if reset_epoch != my_epoch:
                raise HTTPException(status_code=499, detail="任务已被网关手动重置")

            sampler_enabled = bool(config.get("enable_sampler", False))
            multi_enabled = sampler_enabled and bool(config.get("multi_sampler", False))
            sampler_count = max(2, min(6, int(config.get("sampler_count", 2))))

            task_payload = {
                "action": "run",
                "pos": pos,
                "neg": neg,
                "width": width,
                "height": height,
                "sampler_enabled": sampler_enabled,
                "multi_sampler": multi_enabled,
                "steps": None,
                "cfg": None,
                "denoise": None,
                "seed": None,
                "samplers": []
            }
            sampler_log = ""

            if sampler_enabled:
                if multi_enabled:
                    req_map: dict[int, dict] = {}
                    if isinstance(samplers, list):
                        for pos_i, item in enumerate(samplers):
                            if isinstance(item, dict):
                                idx = opt_int(item.get("index") or item.get("id")) or (pos_i + 1)
                                req_map[idx] = item

                    resolved_list = []
                    log_segs = []
                    for i in range(1, sampler_count + 1):
                        r_item = req_map.get(i, {})
                        r_steps = opt_int(r_item.get("steps"))
                        r_cfg = opt_float(r_item.get("cfg") if r_item.get("cfg") is not None else r_item.get("cfg_scale"))
                        r_denoise = opt_float(r_item.get("denoise"))
                        r_seed = opt_int(r_item.get("seed"))
                        if i == 1 and not r_item:
                            r_steps = steps
                            r_cfg = cfg
                            r_denoise = denoise
                            r_seed = seed

                        res_dict, seg_str = resolve_single_sampler(
                            r_steps, r_cfg, r_denoise, r_seed, ui_multi_sampler_params.get(i, {})
                        )
                        if seg_str:
                            res_dict["index"] = i
                            resolved_list.append(res_dict)
                            log_segs.append(f"S{i}({seg_str})")

                    task_payload["samplers"] = resolved_list
                    if log_segs:
                        sampler_log = " | 多采样器: " + " ; ".join(log_segs)
                else:
                    res_dict, seg_str = resolve_single_sampler(steps, cfg, denoise, seed, ui_sampler_params)
                    task_payload.update(res_dict)
                    if seg_str:
                        sampler_log = " | 采样器: " + seg_str

            size_tip = f"{width}x{height}" if (width > 0 and height > 0) else "保持画布默认"
            if gui_callback:
                gui_callback("log", f"[收到指令] 尺寸: {size_tip}{sampler_log} | 正向: {pos[:35]}...")

            task_id = str(uuid.uuid4())
            fut = asyncio.get_running_loop().create_future()
            pending_tasks[task_id] = fut
            task_payload["task_id"] = task_id
            task_queue.append(task_payload)

            try:
                prompt_id, out_node_id = await asyncio.wait_for(fut, timeout=15.0)
                if gui_callback:
                    target_tip = f"锁定节点 #{out_node_id}" if out_node_id else "未标[OUT], 自动取最后一张"
                    gui_callback("log", f"[开始运行] 任务ID: {prompt_id[:8]} | 接收目标: {target_tip}")
            except asyncio.CancelledError:
                raise HTTPException(status_code=499, detail="任务已被网关手动重置")
            except asyncio.TimeoutError:
                if gui_callback:
                    gui_callback("log", "[超时] 等待浏览器提交任务超时，请检查 ComfyUI 网页是否卡住！")
                raise HTTPException(status_code=504, detail="等待 ComfyUI 网页响应超时")
            finally:
                pending_tasks.pop(task_id, None)

            comfy_url = config.get("comfy_url", "http://127.0.0.1:8188").rstrip("/")
            start_ts = time.time()
            missing_checks = 0
            loop_count = 0

            while True:
                if reset_epoch != my_epoch:
                    raise HTTPException(status_code=499, detail="任务已被网关手动重置")
                if time.time() - start_ts > 600:
                    if gui_callback:
                        gui_callback("log", "[超时] 单张生图超过 10 分钟，已触发超时熔断！")
                    raise HTTPException(status_code=504, detail="生图超时熔断")

                await asyncio.sleep(1.0)
                loop_count += 1

                try:
                    raw_hist = await asyncio.to_thread(fetch_url_bytes, f"{comfy_url}/history/{prompt_id}")
                    hist = json.loads(raw_hist)
                except Exception:
                    continue

                if prompt_id in hist:
                    status_str = hist[prompt_id].get("status", {}).get("status_str", "")
                    if status_str == "error":
                        if gui_callback:
                            gui_callback("log", "[报错] ComfyUI 运行工作流时发生错误，已中止等待！")
                        raise HTTPException(status_code=500, detail="ComfyUI 工作流执行出错")

                    outputs = hist[prompt_id].get("outputs", {})
                    target_img = None
                    used_node = out_node_id

                    if out_node_id and out_node_id in outputs and outputs[out_node_id].get("images"):
                        target_img = outputs[out_node_id]["images"][0]
                    else:
                        for nid, node_out in outputs.items():
                            imgs = node_out.get("images")
                            if imgs:
                                for im in imgs:
                                    if im.get("type") == "output":
                                        target_img = im
                                        used_node = nid
                                if target_img is None:
                                    target_img = imgs[0]
                                    used_node = nid

                    if target_img:
                        img_url = f"{comfy_url}/view?filename={target_img['filename']}&subfolder={target_img['subfolder']}&type={target_img['type']}"
                        img_data = await asyncio.to_thread(fetch_url_bytes, img_url)
                        b64_str = base64.b64encode(img_data).decode("utf-8")

                        saved_path = await asyncio.to_thread(save_cached_image, img_data, used_node)
                        if gui_callback:
                            gui_callback("log", f"[接收成功] 节点 #{used_node} -> {target_img['filename']} ({len(img_data)//1024} KB)")
                            if config.get("cache_mode", "temp") != "off":
                                gui_callback("image", {"bytes": img_data, "path": saved_path, "size_kb": len(img_data) // 1024})
                        return b64_str
                    else:
                        raise HTTPException(status_code=500, detail="工作流运行完成但未找到输出图片")

                if loop_count % 3 == 0:
                    try:
                        raw_q = await asyncio.to_thread(fetch_url_bytes, f"{comfy_url}/queue")
                        q_data = json.loads(raw_q)
                        running_ids = [item[1] for item in q_data.get("queue_running", []) if len(item) > 1]
                        pending_ids = [item[1] for item in q_data.get("queue_pending", []) if len(item) > 1]
                        if prompt_id not in running_ids and prompt_id not in pending_ids:
                            missing_checks += 1
                            if missing_checks >= 2:
                                if gui_callback:
                                    gui_callback("log", "[中止] 检测到 ComfyUI 任务已被手动取消，已自动释放队列！")
                                raise HTTPException(status_code=499, detail="ComfyUI 任务已被取消")
                        else:
                            missing_checks = 0
                    except HTTPException:
                        raise
                    except Exception:
                        pass
    finally:
        active_jobs = max(0, active_jobs - 1)
        if gui_callback:
            gui_callback("queue", active_jobs)

@api_app.post("/images/generations")
@api_app.post("/v1/images/generations")
@api_app.post("/v1/v1/images/generations")
async def generate_image(req: OPImageRequest):
    w, h = parse_size(req.size, req.width, req.height)
    req_cfg = req.cfg if req.cfg is not None else req.cfg_scale
    b64_str = await run_comfy_and_get_b64(
        req.prompt, req.negative_prompt, w, h,
        req.steps, req_cfg, req.denoise, req.seed, req.samplers
    )
    return {"created": int(time.time()), "data": [{"b64_json": b64_str}]}

@api_app.post("/chat/completions")
@api_app.post("/v1/chat/completions")
@api_app.post("/v1/v1/chat/completions")
async def chat_generate_image(request: Request):
    body = await request.json()
    messages = body.get("messages", [])
    prompt = ""
    for m in reversed(messages):
        content = m.get("content", "")
        if isinstance(content, str) and content.strip():
            prompt = content.strip()
            break
        elif isinstance(content, list):
            texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
            if texts:
                prompt = "\n".join(texts).strip()
                break
    try:
        raw_w = int(body.get("width") or 0)
        raw_h = int(body.get("height") or 0)
    except Exception:
        raw_w, raw_h = 0, 0
    w, h = parse_size(str(body.get("size", "")), raw_w, raw_h)

    req_steps = opt_int(body.get("steps"))
    req_cfg = opt_float(body.get("cfg") if body.get("cfg") is not None else body.get("cfg_scale"))
    req_denoise = opt_float(body.get("denoise"))
    req_seed = opt_int(body.get("seed"))
    req_samplers = body.get("samplers") if isinstance(body.get("samplers"), list) else None

    b64_str = await run_comfy_and_get_b64(
        prompt, "", w, h, req_steps, req_cfg, req_denoise, req_seed, req_samplers
    )
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:8]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": body.get("model", "comfyui-live-canvas"),
        "choices": [{
            "index": 0,
            "message": {
                "role": "assistant",
                "content": f"![image](data:image/png;base64,{b64_str})"
            },
            "finish_reason": "stop"
        }]
    }

# ================= 桌面 GUI 软件界面 =================
BASE_TAG_DEFS = [
    ("pos",    "[POS]正向",    "[POS]"),
    ("neg",    "[NEG]负向",    "[NEG]"),
    ("size",   "[SIZE]尺寸",   "[SIZE]"),
    ("out",    "[OUT]出图",    "[OUT]"),
    ("bypass", "[BYPASS]切模", "[BYPASS]"),
]
SAMPLER_TAG_DEF = ("sampler", "[SAMPLER]采样器调整", "[SAMPLER]")

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def cleanup_temp_cache():
    if os.path.exists(TEMP_CACHE_DIR):
        shutil.rmtree(TEMP_CACHE_DIR, ignore_errors=True)

class GatewayApp:
    def __init__(self, root):
        self.root = root
        self.root.title("ComfyUI 实时网关")
        self.root.geometry("1140x680")
        self.root.minsize(980, 580)
        self.root.configure(bg="#1e1e24")

        self.image_list: list[dict] = []
        self.current_idx = -1
        self.current_photo = None
        self._ui_connected = False

        self.tag_badges: dict[str, tk.Label] = {}
        self.tag_copy_btns: dict[str, tk.Button] = {}
        self.tag_pills: dict[str, tk.Frame] = {}
        self.multi_tag_badges: dict[int, tk.Label] = {}
        self.multi_tag_btns: dict[int, tk.Button] = {}

        self._loading_sampler_tab = False
        self.active_sampler_idx = 1
        self.single_str_cache = {"steps": "", "cfg": "", "denoise": "", "seed": ""}
        self.multi_str_cache = {
            i: {"steps": "", "cfg": "", "denoise": "", "seed": ""} for i in range(1, 7)
        }
        self.sampler_tab_btns: dict[int, tk.Button] = {}

        # -------- 顶部地址、插件安装、状态与画布标签栏 --------
        top_frame = tk.Frame(root, bg="#2b2b36", pady=10, padx=12)
        top_frame.pack(fill=tk.X, padx=10, pady=(10, 6))

        row0 = tk.Frame(top_frame, bg="#2b2b36")
        row0.pack(fill=tk.X)

        tk.Label(row0, text="网关 API 地址：", fg="#a0a0b0", bg="#2b2b36", font=("微软雅黑", 9)).pack(side=tk.LEFT)
        self.addr_entry = tk.Entry(row0, width=28, font=("Consolas", 11, "bold"), bg="#18181f", fg="#4ade80", bd=0)
        self.addr_entry.pack(side=tk.LEFT, padx=8)

        tk.Button(row0, text="复制地址", command=self.copy_addr, bg="#3b82f6", activebackground="#2563eb", fg="white", activeforeground="white", bd=0, padx=10, pady=3, font=("微软雅黑", 9), cursor="hand2").pack(side=tk.LEFT, padx=(0, 8))

        self.install_btn = tk.Button(
            row0, text="🧩 安装插件", command=self.quick_install_plugin,
            bg="#0d9488", activebackground="#0f766e", fg="white", activeforeground="white",
            bd=0, padx=10, pady=3, font=("微软雅黑", 9, "bold"), cursor="hand2"
        )
        self.install_btn.pack(side=tk.LEFT, padx=(0, 8))

        tk.Button(row0, text="⚙ 设置", command=self.open_settings, bg="#4b5563", activebackground="#374151", fg="white", activeforeground="white", bd=0, padx=12, pady=3, font=("微软雅黑", 9, "bold"), cursor="hand2").pack(side=tk.RIGHT)

        self.mode_badge = tk.Label(row0, text="", fg="#38bdf8", bg="#1e293b", padx=8, pady=2, font=("微软雅黑", 8, "bold"))
        self.mode_badge.pack(side=tk.RIGHT, padx=(0, 8))

        self.queue_badge = tk.Label(row0, text="队列: 空闲", fg="#94a3b8", bg="#1e293b", padx=8, pady=2, font=("微软雅黑", 8, "bold"))
        self.queue_badge.pack(side=tk.RIGHT, padx=(0, 8))

        row1 = tk.Frame(top_frame, bg="#2b2b36")
        row1.pack(fill=tk.X, pady=(8, 0))

        self.status_lbl = tk.Label(row1, text="● 等待 ComfyUI 浏览器网页连接...", fg="#facc15", bg="#2b2b36", font=("微软雅黑", 10, "bold"), anchor="w")
        self.status_lbl.pack(side=tk.LEFT)

        # 画布标签主行
        self.tags_row = tk.Frame(top_frame, bg="#2b2b36")
        self.tags_row.pack(fill=tk.X, pady=(8, 0))

        tk.Label(self.tags_row, text="画布标签：", fg="#94a3b8", bg="#2b2b36", font=("微软雅黑", 8, "bold")).pack(side=tk.LEFT, padx=(0, 4))
        for key, label_txt, raw_tag in BASE_TAG_DEFS + [SAMPLER_TAG_DEF]:
            pill = tk.Frame(self.tags_row, bg="#1e293b")
            lbl = tk.Label(pill, text=f"○ {label_txt}", fg="#64748b", bg="#1e293b", padx=5, pady=3, font=("微软雅黑", 8, "bold"), cursor="hand2")
            lbl.pack(side=tk.LEFT)
            btn = tk.Button(
                pill, text="复制",
                bg="#334155", activebackground="#475569",
                fg="#e2e8f0", activeforeground="white",
                bd=0, padx=5, pady=2, font=("微软雅黑", 8), cursor="hand2",
                command=lambda t=raw_tag, k=key: self.copy_tag(t, k)
            )
            btn.pack(side=tk.LEFT, padx=(1, 2), pady=1)
            lbl.bind("<Button-1>", lambda _e, t=raw_tag, k=key: self.copy_tag(t, k))
            self.tag_badges[key] = lbl
            self.tag_copy_btns[key] = btn
            self.tag_pills[key] = pill

            if key != "sampler":
                pill.pack(side=tk.LEFT, padx=(0, 6))

        # 多采样器专属标签行
        self.multi_tags_row = tk.Frame(top_frame, bg="#2b2b36")

        # -------- 主体左右分栏 --------
        body_frame = tk.Frame(root, bg="#1e1e24")
        body_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(2, 10))

        # 右侧图片储备预览窗
        right_frame = tk.Frame(body_frame, bg="#252530", width=380)
        right_frame.pack(side=tk.RIGHT, fill=tk.Y)
        right_frame.pack_propagate(False)

        img_hdr = tk.Frame(right_frame, bg="#2b2b36", padx=8, pady=6)
        img_hdr.pack(fill=tk.X)
        tk.Label(img_hdr, text="图片储备预览窗（双击看大图）", fg="#e2e8f0", bg="#2b2b36", font=("微软雅黑", 9, "bold")).pack(side=tk.LEFT)
        self.counter_lbl = tk.Label(img_hdr, text="0 / 0", fg="#94a3b8", bg="#2b2b36", font=("Consolas", 9))
        self.counter_lbl.pack(side=tk.RIGHT)

        self.preview_box = tk.Label(right_frame, text="等待生图...", fg="#64748b", bg="#141419", font=("微软雅黑", 10), justify="center", cursor="hand2")
        self.preview_box.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        self.preview_box.bind("<Double-Button-1>", self.open_full_image)

        self.img_info_lbl = tk.Label(right_frame, text="—", fg="#94a3b8", bg="#252530", font=("Consolas", 8))
        self.img_info_lbl.pack(fill=tk.X, padx=8, pady=(0, 4))

        nav_bar = tk.Frame(right_frame, bg="#252530", pady=6, padx=8)
        nav_bar.pack(fill=tk.X)
        tk.Button(nav_bar, text="◀", command=self.prev_image, bg="#334155", activebackground="#475569", fg="white", activeforeground="white", bd=0, padx=9, pady=3, font=("微软雅黑", 8, "bold"), cursor="hand2").pack(side=tk.LEFT)
        tk.Button(nav_bar, text="▶", command=self.next_image, bg="#334155", activebackground="#475569", fg="white", activeforeground="white", bd=0, padx=9, pady=3, font=("微软雅黑", 8, "bold"), cursor="hand2").pack(side=tk.LEFT, padx=(4, 0))
        tk.Button(nav_bar, text="另存为", command=self.save_current_as, bg="#16a34a", activebackground="#15803d", fg="white", activeforeground="white", bd=0, padx=8, pady=3, font=("微软雅黑", 8), cursor="hand2").pack(side=tk.LEFT, padx=(8, 0))
        tk.Button(nav_bar, text="打开目录", command=self.open_cache_dir, bg="#3b82f6", activebackground="#2563eb", fg="white", activeforeground="white", bd=0, padx=8, pady=3, font=("微软雅黑", 8), cursor="hand2").pack(side=tk.RIGHT)
        tk.Button(nav_bar, text="清空", command=self.clear_preview_list, bg="#475569", activebackground="#334155", fg="white", activeforeground="white", bd=0, padx=8, pady=3, font=("微软雅黑", 8), cursor="hand2").pack(side=tk.RIGHT, padx=(0, 6))

        # 左侧容器（上：实时日志 | 下：网关直传生图）
        left_frame = tk.Frame(body_frame, bg="#1e1e24")
        left_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))

        direct_frame = tk.Frame(left_frame, bg="#252530", padx=10, pady=8)
        direct_frame.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))

        direct_hdr = tk.Frame(direct_frame, bg="#252530")
        direct_hdr.pack(fill=tk.X, pady=(0, 6))
        tk.Label(direct_hdr, text="网关直传生图（直接发送提示词至画布）", fg="#38bdf8", bg="#252530", font=("微软雅黑", 9, "bold")).pack(side=tk.LEFT)

        self.sampler_slot = tk.Frame(direct_frame, bg="#252530")
        self.sampler_slot.pack(fill=tk.X)

        self.sampler_bar = tk.Frame(self.sampler_slot, bg="#1e1e28", padx=8, pady=6)
        self.sampler_tabs_row = tk.Frame(self.sampler_bar, bg="#1e1e28")
        self.sampler_inputs_row = tk.Frame(self.sampler_bar, bg="#1e1e28")
        self.sampler_inputs_row.pack(fill=tk.X)

        self.steps_var = tk.StringVar()
        self.cfg_var = tk.StringVar()
        self.denoise_var = tk.StringVar()
        self.seed_var = tk.StringVar()
        for v in (self.steps_var, self.cfg_var, self.denoise_var, self.seed_var):
            v.trace_add("write", lambda *_args: self.sync_sampler_vars())

        self.sampler_title_lbl = tk.Label(self.sampler_inputs_row, text="采样器调整：", fg="#facc15", bg="#1e1e28", font=("微软雅黑", 8, "bold"))
        self.sampler_title_lbl.pack(side=tk.LEFT)

        tk.Label(self.sampler_inputs_row, text="步数", fg="#cbd5e1", bg="#1e1e28", font=("微软雅黑", 8)).pack(side=tk.LEFT, padx=(4, 2))
        tk.Entry(self.sampler_inputs_row, textvariable=self.steps_var, width=4, bg="#141419", fg="#e2e8f0", insertbackground="white", bd=0, font=("Consolas", 9)).pack(side=tk.LEFT, ipady=2)

        tk.Label(self.sampler_inputs_row, text="CFG", fg="#cbd5e1", bg="#1e1e28", font=("微软雅黑", 8)).pack(side=tk.LEFT, padx=(7, 2))
        tk.Entry(self.sampler_inputs_row, textvariable=self.cfg_var, width=4, bg="#141419", fg="#e2e8f0", insertbackground="white", bd=0, font=("Consolas", 9)).pack(side=tk.LEFT, ipady=2)

        tk.Label(self.sampler_inputs_row, text="重绘", fg="#cbd5e1", bg="#1e1e28", font=("微软雅黑", 8)).pack(side=tk.LEFT, padx=(7, 2))
        tk.Entry(self.sampler_inputs_row, textvariable=self.denoise_var, width=5, bg="#141419", fg="#e2e8f0", insertbackground="white", bd=0, font=("Consolas", 9)).pack(side=tk.LEFT, ipady=2)

        tk.Label(self.sampler_inputs_row, text="Seed", fg="#cbd5e1", bg="#1e1e28", font=("微软雅黑", 8)).pack(side=tk.LEFT, padx=(7, 2))
        tk.Entry(self.sampler_inputs_row, textvariable=self.seed_var, width=13, bg="#141419", fg="#e2e8f0", insertbackground="white", bd=0, font=("Consolas", 9)).pack(side=tk.LEFT, ipady=2)

        tk.Button(self.sampler_inputs_row, text="随机", command=lambda: self.seed_var.set("-1"), bg="#334155", activebackground="#475569", fg="#e2e8f0", activeforeground="white", bd=0, padx=6, pady=1, font=("微软雅黑", 8), cursor="hand2").pack(side=tk.LEFT, padx=(5, 0))
        tk.Button(self.sampler_inputs_row, text="清空", command=self.clear_current_sampler_inputs, bg="#334155", activebackground="#475569", fg="#94a3b8", activeforeground="white", bd=0, padx=6, pady=1, font=("微软雅黑", 8), cursor="hand2").pack(side=tk.LEFT, padx=(4, 0))
        tk.Label(self.sampler_inputs_row, text="(-1随机/留空默认)", fg="#64748b", bg="#1e1e28", font=("微软雅黑", 7)).pack(side=tk.RIGHT)

        direct_body = tk.Frame(direct_frame, bg="#252530")
        direct_body.pack(fill=tk.X, pady=(6, 0))

        self.send_btn = tk.Button(
            direct_body, text="传输\n生图", command=self.send_direct_prompt,
            bg="#22c55e", activebackground="#16a34a", fg="white", activeforeground="white",
            bd=0, width=9, font=("微软雅黑", 10, "bold"), cursor="hand2"
        )
        self.send_btn.pack(side=tk.RIGHT, fill=tk.Y, padx=(8, 0))

        inputs_col = tk.Frame(direct_body, bg="#252530")
        inputs_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        pos_row = tk.Frame(inputs_col, bg="#252530")
        pos_row.pack(fill=tk.X, pady=(0, 5))
        tk.Label(pos_row, text="正向：", fg="#4ade80", bg="#252530", width=6, anchor="nw", font=("微软雅黑", 8, "bold")).pack(side=tk.LEFT, pady=2)
        self.pos_input = tk.Text(pos_row, height=3, bg="#141419", fg="#e2e8f0", insertbackground="white", font=("Consolas", 9), bd=0, padx=6, pady=4, wrap=tk.WORD)
        self.pos_input.pack(side=tk.LEFT, fill=tk.X, expand=True)

        neg_row = tk.Frame(inputs_col, bg="#252530")
        neg_row.pack(fill=tk.X)
        tk.Label(neg_row, text="负向：", fg="#f87171", bg="#252530", width=6, anchor="nw", font=("微软雅黑", 8, "bold")).pack(side=tk.LEFT, pady=2)
        self.neg_input = tk.Text(neg_row, height=2, bg="#141419", fg="#e2e8f0", insertbackground="white", font=("Consolas", 9), bd=0, padx=6, pady=4, wrap=tk.WORD)
        self.neg_input.pack(side=tk.LEFT, fill=tk.X, expand=True)

        log_hdr = tk.Frame(left_frame, bg="#1e1e24")
        log_hdr.pack(fill=tk.X, pady=(0, 4))
        tk.Label(log_hdr, text="实时调度监控日志：", fg="#a0a0b0", bg="#1e1e24", font=("微软雅黑", 9)).pack(side=tk.LEFT)

        self.clear_log_btn = tk.Button(
            log_hdr, text="清空日志", command=self.clear_log,
            bg="#334155", activebackground="#475569", fg="#f1f5f9", activeforeground="white",
            bd=0, padx=10, pady=3, font=("微软雅黑", 8), cursor="hand2"
        )
        self.clear_log_btn.pack(side=tk.RIGHT)

        self.reset_queue_btn = tk.Button(
            log_hdr, text="重置队列", command=self.reset_queue_action,
            bg="#991b1b", activebackground="#b91c1c", fg="#fee2e2", activeforeground="white",
            bd=0, padx=10, pady=3, font=("微软雅黑", 8, "bold"), cursor="hand2"
        )
        self.reset_queue_btn.pack(side=tk.RIGHT, padx=(0, 8))

        self.log_box = scrolledtext.ScrolledText(left_frame, bg="#141419", fg="#e2e8f0", font=("Consolas", 9), bd=0, padx=8, pady=8)
        self.log_box.pack(fill=tk.BOTH, expand=True)

        global gui_callback
        gui_callback = self.handle_event
        self.refresh_addr_and_mode()
        self.refresh_install_btn_state()
        self.refresh_sampler_ui()
        self.load_permanent_history()
        self.append_log(f"[启动] 网关已运行，监听端口 {config.get('port', 8000)} | 图片储备: {self.get_mode_text()}")
        if not config.get("js_path") or not os.path.isfile(config.get("js_path", "")):
            self.append_log("[提示] 首次使用请点击顶部「🧩 安装插件」，选择您的 ComfyUI 根目录即可一键部署。")
        if not HAS_PIL:
            self.append_log("[提示] 未检测到 Pillow 库，侧边栏图片预览不可用。")

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.check_heartbeat()

    def refresh_install_btn_state(self):
        js_p = config.get("js_path", "")
        if js_p and os.path.isfile(js_p):
            self.install_btn.config(text="🧩 更新插件", bg="#0284c7", activebackground="#0369a1")
        else:
            self.install_btn.config(text="🧩 安装插件", bg="#0d9488", activebackground="#0f766e")

    def quick_install_plugin(self):
        existing_js = config.get("js_path", "")
        if existing_js and os.path.isfile(existing_js):
            # 已安装过，直接更新当前路径或询问是否换目录
            plugin_dir = os.path.dirname(os.path.dirname(os.path.abspath(existing_js)))
            ans = messagebox.askyesnocancel(
                "更新 ComfyUI 插件",
                f"检测到插件已安装在：\n{plugin_dir}\n\n"
                f"• 点「是」：直接覆盖更新为最新内置插件（同步当前端口 {config.get('port', 8000)}）\n"
                f"• 点「否」：重新选择其他 ComfyUI 安装目录\n"
                f"• 点「取消」：不操作"
            )
            if ans is None:
                return
            if ans is True:
                cn_parent = os.path.dirname(plugin_dir)
                ok, msg, js_path = install_or_update_plugin(cn_parent, int(config.get("port", 8000)))
                if ok:
                    config["js_path"] = js_path
                    save_config(config)
                    self.refresh_install_btn_state()
                    self.append_log(f"[插件管理] 已更新内置插件 -> {js_path}")
                    messagebox.showinfo("更新成功", f"{msg}\n\n请前往 ComfyUI 浏览器网页按 F5 刷新即可生效！")
                else:
                    messagebox.showerror("更新失败", msg)
                return

        chosen = filedialog.askdirectory(title="请选择 ComfyUI 根目录（或 custom_nodes 文件夹）")
        if not chosen:
            return
        ok, msg, js_path = install_or_update_plugin(chosen, int(config.get("port", 8000)))
        if ok:
            config["js_path"] = js_path
            save_config(config)
            self.refresh_install_btn_state()
            self.append_log(f"[插件管理] 插件安装成功 -> {js_path}")
            messagebox.showinfo(
                "安装成功",
                f"{msg}\n\n下一步：\n1. 若 ComfyUI 正在运行，请完全重启一次 ComfyUI；\n2. 刷新网页后即可看到网关亮起绿灯！"
            )
        else:
            messagebox.showerror("安装失败", msg)

    def _parse_sampler_strings(self, raw_dict: dict[str, str]) -> dict[str, int | float | None]:
        out = {"steps": None, "cfg": None, "denoise": None, "seed": None}
        v = opt_int(raw_dict.get("steps"))
        out["steps"] = v if (v is not None and v > 0) else None
        v = opt_float(raw_dict.get("cfg"))
        out["cfg"] = v if (v is not None and v > 0) else None
        v = opt_float(raw_dict.get("denoise"))
        out["denoise"] = v if (v is not None and 0.0 <= v <= 1.0) else None
        out["seed"] = opt_int(raw_dict.get("seed"))
        return out

    def sync_sampler_vars(self):
        if self._loading_sampler_tab:
            return
        raw = {
            "steps": self.steps_var.get().strip(),
            "cfg": self.cfg_var.get().strip(),
            "denoise": self.denoise_var.get().strip(),
            "seed": self.seed_var.get().strip()
        }
        parsed = self._parse_sampler_strings(raw)
        if config.get("enable_sampler", False) and config.get("multi_sampler", False):
            idx = self.active_sampler_idx
            self.multi_str_cache[idx] = raw
            ui_multi_sampler_params[idx] = parsed
            self.refresh_sampler_tab_styles()
        else:
            self.single_str_cache = raw
            ui_sampler_params.update(parsed)

    def load_sampler_vars_to_ui(self):
        self._loading_sampler_tab = True
        try:
            if config.get("enable_sampler", False) and config.get("multi_sampler", False):
                src = self.multi_str_cache.get(self.active_sampler_idx, {"steps": "", "cfg": "", "denoise": "", "seed": ""})
            else:
                src = self.single_str_cache
            self.steps_var.set(src.get("steps", ""))
            self.cfg_var.set(src.get("cfg", ""))
            self.denoise_var.set(src.get("denoise", ""))
            self.seed_var.set(src.get("seed", ""))
        finally:
            self._loading_sampler_tab = False

    def switch_sampler_tab(self, idx: int):
        self.active_sampler_idx = idx
        self.sampler_title_lbl.config(text=f"采样器 {idx}：")
        self.load_sampler_vars_to_ui()
        self.refresh_sampler_tab_styles()

    def refresh_sampler_tab_styles(self):
        for idx, btn in self.sampler_tab_btns.items():
            cache = self.multi_str_cache.get(idx, {})
            has_val = any(v.strip() != "" for v in cache.values())
            prefix = "● " if has_val else ""
            if idx == self.active_sampler_idx:
                btn.config(text=f"{prefix}采样器 {idx}", bg="#facc15", fg="#0f172a")
            else:
                btn.config(text=f"{prefix}采样器 {idx}", bg="#334155", fg="#e2e8f0")

    def clear_current_sampler_inputs(self):
        self.steps_var.set("")
        self.cfg_var.set("")
        self.denoise_var.set("")
        self.seed_var.set("")

    def rebuild_multi_sampler_widgets(self):
        for w in self.multi_tags_row.winfo_children():
            w.destroy()
        self.multi_tag_badges.clear()
        self.multi_tag_btns.clear()

        count = max(2, min(6, int(config.get("sampler_count", 2))))
        tk.Label(self.multi_tags_row, text="多采样器：", fg="#facc15", bg="#2b2b36", font=("微软雅黑", 8, "bold")).pack(side=tk.LEFT, padx=(0, 4))
        for i in range(1, count + 1):
            raw_tag = f"[SAMPLER{i}]"
            label_txt = f"{raw_tag}采样器{i}"
            pill = tk.Frame(self.multi_tags_row, bg="#1e293b")
            pill.pack(side=tk.LEFT, padx=(0, 6))

            lbl = tk.Label(pill, text=f"○ {label_txt}", fg="#64748b", bg="#1e293b", padx=5, pady=3, font=("微软雅黑", 8, "bold"), cursor="hand2")
            lbl.pack(side=tk.LEFT)

            btn = tk.Button(
                pill, text="复制",
                bg="#334155", activebackground="#475569",
                fg="#e2e8f0", activeforeground="white",
                bd=0, padx=5, pady=2, font=("微软雅黑", 8), cursor="hand2",
                command=lambda t=raw_tag, idx=i: self.copy_multi_tag(t, idx)
            )
            btn.pack(side=tk.LEFT, padx=(1, 2), pady=1)
            lbl.bind("<Button-1>", lambda _e, t=raw_tag, idx=i: self.copy_multi_tag(t, idx))

            self.multi_tag_badges[i] = lbl
            self.multi_tag_btns[i] = btn

        for w in self.sampler_tabs_row.winfo_children():
            w.destroy()
        self.sampler_tab_btns.clear()

        tk.Label(self.sampler_tabs_row, text="多采样器(测试)：", fg="#facc15", bg="#1e1e28", font=("微软雅黑", 8, "bold")).pack(side=tk.LEFT, padx=(0, 4))
        for i in range(1, count + 1):
            b = tk.Button(
                self.sampler_tabs_row, text=f"采样器 {i}",
                bd=0, padx=8, pady=2, font=("微软雅黑", 8, "bold"), cursor="hand2",
                command=lambda idx=i: self.switch_sampler_tab(idx)
            )
            b.pack(side=tk.LEFT, padx=(0, 4))
            self.sampler_tab_btns[i] = b

        if self.active_sampler_idx > count:
            self.active_sampler_idx = 1

    def refresh_sampler_ui(self):
        enabled = bool(config.get("enable_sampler", False))
        multi = enabled and bool(config.get("multi_sampler", False))
        single_pill = self.tag_pills["sampler"]

        if not enabled:
            single_pill.pack_forget()
            self.multi_tags_row.pack_forget()
            self.sampler_bar.pack_forget()
            return

        if not self.sampler_bar.winfo_ismapped():
            self.sampler_bar.pack(fill=tk.X, pady=(0, 2))

        if multi:
            single_pill.pack_forget()
            self.rebuild_multi_sampler_widgets()
            if not self.multi_tags_row.winfo_ismapped():
                self.multi_tags_row.pack(fill=tk.X, pady=(6, 0))
            if not self.sampler_tabs_row.winfo_ismapped():
                self.sampler_tabs_row.pack(side=tk.TOP, fill=tk.X, pady=(0, 6), before=self.sampler_inputs_row)
            self.sampler_title_lbl.config(text=f"采样器 {self.active_sampler_idx}：")
            self.load_sampler_vars_to_ui()
            self.refresh_sampler_tab_styles()
        else:
            self.multi_tags_row.pack_forget()
            self.sampler_tabs_row.pack_forget()
            if not single_pill.winfo_ismapped():
                single_pill.pack(side=tk.LEFT, padx=(0, 6))
            self.sampler_title_lbl.config(text="采样器调整：")
            self.load_sampler_vars_to_ui()

        if last_tags is not None:
            self.update_tag_badges(last_tags)

    def send_direct_prompt(self):
        pos = self.pos_input.get("1.0", tk.END).strip()
        neg = self.neg_input.get("1.0", tk.END).strip()
        if not pos:
            self.append_log("[提示] 正向提示词为空，请先输入内容再传输。")
            return

        self.sync_sampler_vars()
        self.send_btn.config(state="disabled", text="传输中...", bg="#475569")
        port = int(config.get("port", 8000))

        payload_dict: dict = {"prompt": pos, "negative_prompt": neg}
        if config.get("enable_sampler", False):
            if config.get("multi_sampler", False):
                count = max(2, min(6, int(config.get("sampler_count", 2))))
                s_list = []
                for i in range(1, count + 1):
                    p = ui_multi_sampler_params.get(i, {})
                    if all(p.get(k) is None for k in ("steps", "cfg", "denoise", "seed")):
                        continue
                    entry = {"index": i}
                    for k in ("steps", "cfg", "denoise", "seed"):
                        if p.get(k) is not None:
                            entry[k] = p[k]
                    s_list.append(entry)
                if s_list:
                    payload_dict["samplers"] = s_list
            else:
                for k in ("steps", "cfg", "denoise", "seed"):
                    if ui_sampler_params.get(k) is not None:
                        payload_dict[k] = ui_sampler_params[k]

        def worker():
            try:
                payload = json.dumps(payload_dict).encode("utf-8")
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/v1/images/generations",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST"
                )
                local_opener.open(req, timeout=620).read()
            except Exception as e:
                self.root.after(0, lambda err=str(e): self.append_log(f"[直传失败] {err}"))
            finally:
                self.root.after(0, lambda: self.send_btn.config(state="normal", text="传输\n生图", bg="#22c55e"))

        threading.Thread(target=worker, daemon=True).start()

    def copy_tag(self, raw_tag: str, key: str):
        self.root.clipboard_clear()
        self.root.clipboard_append(raw_tag)
        self.root.update()
        self.append_log(f"[操作] 已复制画布标签到剪贴板: {raw_tag}")
        btn = self.tag_copy_btns.get(key)
        if btn:
            btn.config(text="已复制", bg="#16a34a", fg="white")
            self.root.after(1200, lambda b=btn: b.config(text="复制", bg="#334155", fg="#e2e8f0"))

    def copy_multi_tag(self, raw_tag: str, idx: int):
        self.root.clipboard_clear()
        self.root.clipboard_append(raw_tag)
        self.root.update()
        self.append_log(f"[操作] 已复制多采样器标签到剪贴板: {raw_tag}")
        btn = self.multi_tag_btns.get(idx)
        if btn:
            btn.config(text="已复制", bg="#16a34a", fg="white")
            self.root.after(1200, lambda b=btn: b.config(text="复制", bg="#334155", fg="#e2e8f0") if b.winfo_exists() else None)

    def update_tag_badges(self, tags: dict | None):
        for key, label_txt, _raw in BASE_TAG_DEFS + [SAMPLER_TAG_DEF]:
            lbl = self.tag_badges[key]
            if tags is None:
                lbl.config(text=f"○ {label_txt}", fg="#64748b", bg="#1e293b")
            elif tags.get(key):
                lbl.config(text=f"✓ {label_txt}", fg="#4ade80", bg="#14532d")
            else:
                lbl.config(text=f"✗ {label_txt}", fg="#f87171", bg="#450a0a")

        active_multi = set(tags.get("multi_active", ())) if tags is not None else None
        for idx, lbl in self.multi_tag_badges.items():
            if not lbl.winfo_exists():
                continue
            label_txt = f"[SAMPLER{idx}]采样器{idx}"
            if active_multi is None:
                lbl.config(text=f"○ {label_txt}", fg="#64748b", bg="#1e293b")
            elif str(idx) in active_multi:
                lbl.config(text=f"✓ {label_txt}", fg="#4ade80", bg="#14532d")
            else:
                lbl.config(text=f"✗ {label_txt}", fg="#f87171", bg="#450a0a")

    def update_queue_badge(self, count: int):
        if count <= 0:
            self.queue_badge.config(text="队列: 空闲", fg="#94a3b8", bg="#1e293b")
        else:
            self.queue_badge.config(text=f"运行中 ({count})", fg="#facc15", bg="#422006")

    def reset_queue_action(self):
        force_reset_queue()
        self.update_queue_badge(0)
        self.append_log("[操作] 已强制重置所有排队与卡死任务。")
        self.reset_queue_btn.config(text="已重置 ✓", bg="#16a34a", fg="white")
        self.root.after(1200, lambda: self.reset_queue_btn.config(text="重置队列", bg="#991b1b", fg="#fee2e2"))

    def clear_log(self):
        self.log_box.delete("1.0", tk.END)
        self.clear_log_btn.config(text="已清空 ✓", bg="#16a34a", fg="white")
        self.root.after(1200, lambda: self.clear_log_btn.config(text="清空日志", bg="#334155", fg="#f1f5f9"))

    def get_mode_text(self) -> str:
        m = config.get("cache_mode", "temp")
        return {"temp": "临时储备", "permanent": "永久储备", "off": "已关闭"}.get(m, "临时储备")

    def refresh_addr_and_mode(self):
        ip = get_local_ip() if config.get("auto_ip", True) else (config.get("custom_ip", "").strip() or "127.0.0.1")
        port = config.get("port", 8000)
        self.api_addr = f"http://{ip}:{port}/v1"

        self.addr_entry.config(state="normal")
        self.addr_entry.delete(0, tk.END)
        self.addr_entry.insert(0, self.api_addr)
        self.addr_entry.config(state="readonly")

        m = config.get("cache_mode", "temp")
        badge_colors = {
            "temp": ("#38bdf8", "#1e293b", "储备: 临时"),
            "permanent": ("#4ade80", "#14532d", "储备: 永久"),
            "off": ("#94a3b8", "#334155", "储备: 关闭")
        }
        fg, bg, txt = badge_colors.get(m, badge_colors["temp"])
        self.mode_badge.config(text=txt, fg=fg, bg=bg)

        if m == "off":
            self.current_photo = None
            self.preview_box.config(image="", text="图片储备功能已关闭\n\n可在右上角「⚙ 设置」中开启")
            self.img_info_lbl.config(text="—")
            self.counter_lbl.config(text="0 / 0")
        elif self.current_idx >= 0:
            self.render_current_image()

    def load_permanent_history(self):
        if config.get("cache_mode") != "permanent":
            return
        save_dir = config.get("save_dir") or DEFAULT_SAVE_DIR
        if not os.path.isdir(save_dir):
            return
        files = [
            os.path.join(save_dir, f) for f in os.listdir(save_dir)
            if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
        ]
        files.sort(key=os.path.getmtime)
        for p in files[-30:]:
            self.image_list.append({"path": p, "bytes": None, "size_kb": os.path.getsize(p) // 1024})
        if self.image_list:
            self.current_idx = len(self.image_list) - 1
            self.root.after(150, self.render_current_image)

    def add_image_and_show(self, payload: dict):
        if config.get("cache_mode", "temp") == "off":
            return
        self.image_list.append(payload)
        if len(self.image_list) > 50:
            self.image_list.pop(0)
        self.current_idx = len(self.image_list) - 1
        self.render_current_image()

    def _load_pil_item(self, item: dict):
        if item.get("bytes"):
            return Image.open(io.BytesIO(item["bytes"]))
        if item.get("path") and os.path.exists(item["path"]):
            return Image.open(item["path"])
        return None

    def render_current_image(self):
        if config.get("cache_mode", "temp") == "off":
            return
        if not self.image_list or self.current_idx < 0 or self.current_idx >= len(self.image_list):
            self.current_photo = None
            self.preview_box.config(image="", text="暂无储备图片")
            self.counter_lbl.config(text="0 / 0")
            self.img_info_lbl.config(text="—")
            return
        if not HAS_PIL:
            self.preview_box.config(text="缺少 Pillow 库，无法预览")
            return

        item = self.image_list[self.current_idx]
        try:
            pil_img = self._load_pil_item(item)
            if pil_img is None:
                self.preview_box.config(image="", text="图片文件不存在")
                return

            orig_w, orig_h = pil_img.size
            box_w = max(300, self.preview_box.winfo_width() - 8)
            box_h = max(300, self.preview_box.winfo_height() - 8)
            resample = getattr(Image, "Resampling", Image).LANCZOS
            disp_img = pil_img.copy()
            disp_img.thumbnail((box_w, box_h), resample)

            self.current_photo = ImageTk.PhotoImage(disp_img)
            self.preview_box.config(image=self.current_photo, text="")
            self.counter_lbl.config(text=f"{self.current_idx + 1} / {len(self.image_list)}")
            fname = os.path.basename(item.get("path", "")) if item.get("path") else "内存预览"
            self.img_info_lbl.config(text=f"{orig_w}×{orig_h} | {item.get('size_kb', 0)} KB | {fname}")
        except Exception as e:
            self.preview_box.config(image="", text=f"预览加载失败:\n{e}")

    def open_full_image(self, _event=None):
        if not HAS_PIL or not self.image_list or self.current_idx < 0:
            return
        item = self.image_list[self.current_idx]
        pil_img = self._load_pil_item(item)
        if pil_img is None:
            return

        viewer = tk.Toplevel(self.root)
        viewer.title(f"高清原图预览 - {pil_img.size[0]}×{pil_img.size[1]}（点击图片或按 Esc 关闭）")
        viewer.configure(bg="#0f0f14")

        max_w = int(self.root.winfo_screenwidth() * 0.88)
        max_h = int(self.root.winfo_screenheight() * 0.85)
        disp = pil_img.copy()
        if disp.width > max_w or disp.height > max_h:
            resample = getattr(Image, "Resampling", Image).LANCZOS
            disp.thumbnail((max_w, max_h), resample)

        photo = ImageTk.PhotoImage(disp)
        lbl = tk.Label(viewer, image=photo, bg="#0f0f14", cursor="hand2")
        lbl.image = photo
        lbl.pack(padx=6, pady=6)
        lbl.bind("<Button-1>", lambda e: viewer.destroy())
        viewer.bind("<Escape>", lambda e: viewer.destroy())

    def save_current_as(self):
        if not self.image_list or self.current_idx < 0:
            messagebox.showinfo("提示", "当前没有可保存的图片。")
            return
        item = self.image_list[self.current_idx]
        default_name = os.path.basename(item.get("path", "")) or f"comfy_{time.strftime('%Y%m%d_%H%M%S')}.png"
        dst = filedialog.asksaveasfilename(
            title="另存为图片",
            initialfile=default_name,
            defaultextension=".png",
            filetypes=[("PNG 图片", "*.png"), ("所有文件", "*.*")]
        )
        if not dst:
            return
        try:
            if item.get("bytes"):
                with open(dst, "wb") as f:
                    f.write(item["bytes"])
            elif item.get("path") and os.path.exists(item["path"]):
                shutil.copy2(item["path"], dst)
            self.append_log(f"[另存为] 已保存图片至: {dst}")
        except Exception as e:
            messagebox.showerror("保存失败", str(e))

    def prev_image(self):
        if self.image_list and self.current_idx > 0:
            self.current_idx -= 1
            self.render_current_image()

    def next_image(self):
        if self.image_list and self.current_idx < len(self.image_list) - 1:
            self.current_idx += 1
            self.render_current_image()

    def clear_preview_list(self):
        self.image_list.clear()
        self.current_idx = -1
        if config.get("cache_mode") == "temp":
            cleanup_temp_cache()
        self.render_current_image()
        self.append_log("[操作] 已清空当前预览列表" + ("及临时缓存" if config.get("cache_mode") == "temp" else ""))

    def open_cache_dir(self):
        mode = config.get("cache_mode", "temp")
        if mode == "off":
            messagebox.showinfo("提示", "当前已关闭图片储备功能。")
            return
        target = TEMP_CACHE_DIR if mode == "temp" else (config.get("save_dir") or DEFAULT_SAVE_DIR)
        os.makedirs(target, exist_ok=True)
        try:
            os.startfile(target)
        except Exception:
            messagebox.showinfo("目录路径", target)

    def open_settings(self):
        win = tk.Toplevel(self.root)
        win.title("网关设置")
        win.geometry("540x610")
        win.configure(bg="#1e1e24")
        win.transient(self.root)
        win.grab_set()

        # 1. 图片储备
        sec1 = tk.LabelFrame(win, text=" 图片储备设置 ", fg="#38bdf8", bg="#252530", font=("微软雅黑", 9, "bold"), padx=12, pady=8)
        sec1.pack(fill=tk.X, padx=14, pady=(12, 8))

        mode_var = tk.StringVar(value=config.get("cache_mode", "temp"))
        tk.Radiobutton(sec1, text="临时储备（侧边窗展示，关闭软件自动清理）", variable=mode_var, value="temp", bg="#252530", fg="#e2e8f0", selectcolor="#141419", activebackground="#252530", activeforeground="#e2e8f0", font=("微软雅黑", 9)).pack(anchor="w")
        tk.Radiobutton(sec1, text="永久储备（侧边窗展示，并永久保存到本地目录）", variable=mode_var, value="permanent", bg="#252530", fg="#e2e8f0", selectcolor="#141419", activebackground="#252530", activeforeground="#e2e8f0", font=("微软雅黑", 9)).pack(anchor="w", pady=2)
        tk.Radiobutton(sec1, text="关闭储备（不保存不预览，纯透传）", variable=mode_var, value="off", bg="#252530", fg="#e2e8f0", selectcolor="#141419", activebackground="#252530", activeforeground="#e2e8f0", font=("微软雅黑", 9)).pack(anchor="w")

        dir_row = tk.Frame(sec1, bg="#252530")
        dir_row.pack(fill=tk.X, pady=(8, 0))
        tk.Label(dir_row, text="永久目录：", fg="#a0a0b0", bg="#252530", font=("微软雅黑", 8)).pack(side=tk.LEFT)
        dir_var = tk.StringVar(value=config.get("save_dir", DEFAULT_SAVE_DIR))
        tk.Entry(dir_row, textvariable=dir_var, bg="#141419", fg="#e2e8f0", bd=0, font=("Consolas", 8)).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6, ipady=3)

        def browse_dir():
            chosen = filedialog.askdirectory(initialdir=dir_var.get() or BASE_DIR)
            if chosen:
                dir_var.set(chosen)

        tk.Button(dir_row, text="选择", command=browse_dir, bg="#3b82f6", fg="white", bd=0, padx=8, pady=2, font=("微软雅黑", 8)).pack(side=tk.RIGHT)

        # 2. 采样器调整 & 多采样器（测试模块）
        sec_ext = tk.LabelFrame(win, text=" 采样器调整 ", fg="#facc15", bg="#252530", font=("微软雅黑", 9, "bold"), padx=12, pady=8)
        sec_ext.pack(fill=tk.X, padx=14, pady=6)

        sampler_var = tk.BooleanVar(value=config.get("enable_sampler", False))
        multi_var = tk.BooleanVar(value=config.get("multi_sampler", False))
        count_var = tk.StringVar(value=str(config.get("sampler_count", 2)))

        multi_sub = tk.Frame(sec_ext, bg="#252530")
        multi_chk = tk.Checkbutton(
            multi_sub,
            text="多采样器（测试模块，请根据你的前端输入是否支持多采详细调整）",
            variable=multi_var,
            bg="#252530", fg="#fde047", disabledforeground="#64748b",
            selectcolor="#141419", activebackground="#252530", activeforeground="#fde047",
            font=("微软雅黑", 8)
        )
        cnt_row = tk.Frame(multi_sub, bg="#252530")
        cnt_lbl = tk.Label(cnt_row, text="采样器数量 (2~6)：", fg="#a0a0b0", bg="#252530", font=("微软雅黑", 8))
        cnt_spin = tk.Spinbox(
            cnt_row, from_=2, to=6, textvariable=count_var, width=5,
            bg="#141419", fg="#e2e8f0", disabledbackground="#1e1e24", disabledforeground="#64748b",
            buttonbackground="#334155", bd=0, font=("Consolas", 9)
        )

        def sync_sampler_substate():
            if sampler_var.get():
                multi_chk.config(state="normal")
                cnt_spin.config(state="normal" if multi_var.get() else "disabled")
            else:
                multi_chk.config(state="disabled")
                cnt_spin.config(state="disabled")

        tk.Checkbutton(
            sec_ext,
            text="开启「采样器调整」（支持控制 步数 / CFG / 重绘幅度 / Seed，并在画布标签栏显示）",
            variable=sampler_var,
            command=sync_sampler_substate,
            bg="#252530", fg="#e2e8f0", selectcolor="#141419",
            activebackground="#252530", activeforeground="#e2e8f0",
            font=("微软雅黑", 9)
        ).pack(anchor="w")

        multi_chk.config(command=sync_sampler_substate)
        multi_sub.pack(fill=tk.X, padx=(18, 0), pady=(4, 0))
        multi_chk.pack(anchor="w")
        cnt_row.pack(fill=tk.X, padx=(20, 0), pady=(3, 0))
        cnt_lbl.pack(side=tk.LEFT)
        cnt_spin.pack(side=tk.LEFT, padx=(4, 0))
        sync_sampler_substate()

        # 3. 网络、插件管理与防误关
        sec2 = tk.LabelFrame(win, text=" 网络、插件管理与防误关 ", fg="#4ade80", bg="#252530", font=("微软雅黑", 9, "bold"), padx=12, pady=8)
        sec2.pack(fill=tk.X, padx=14, pady=6)

        auto_ip_var = tk.BooleanVar(value=config.get("auto_ip", True))
        custom_ip_var = tk.StringVar(value=config.get("custom_ip", ""))
        port_var = tk.StringVar(value=str(config.get("port", 8000)))
        comfy_var = tk.StringVar(value=config.get("comfy_url", "http://127.0.0.1:8188"))
        js_var = tk.StringVar(value=config.get("js_path", ""))
        confirm_var = tk.BooleanVar(value=config.get("confirm_on_close", True))

        ip_entry = tk.Entry(sec2, textvariable=custom_ip_var, bg="#141419", fg="#e2e8f0", disabledbackground="#1e1e24", disabledforeground="#64748b", bd=0, font=("Consolas", 9))

        def toggle_ip():
            ip_entry.config(state="disabled" if auto_ip_var.get() else "normal")

        tk.Checkbutton(sec2, text=f"自动适配本机局域网 IP（当前检测: {get_local_ip()}）", variable=auto_ip_var, command=toggle_ip, bg="#252530", fg="#e2e8f0", selectcolor="#141419", activebackground="#252530", activeforeground="#e2e8f0", font=("微软雅黑", 9)).pack(anchor="w")

        r1 = tk.Frame(sec2, bg="#252530")
        r1.pack(fill=tk.X, pady=(6, 4))
        tk.Label(r1, text="手动 IP：", fg="#a0a0b0", bg="#252530", width=11, anchor="w", font=("微软雅黑", 8)).pack(side=tk.LEFT)
        ip_entry.pack(in_=r1, side=tk.LEFT, fill=tk.X, expand=True, ipady=3)
        tk.Label(r1, text="  端口：", fg="#a0a0b0", bg="#252530", font=("微软雅黑", 8)).pack(side=tk.LEFT)
        tk.Entry(r1, textvariable=port_var, width=7, bg="#141419", fg="#e2e8f0", bd=0, font=("Consolas", 9)).pack(side=tk.LEFT, ipady=3)
        toggle_ip()

        r2 = tk.Frame(sec2, bg="#252530")
        r2.pack(fill=tk.X, pady=(4, 4))
        tk.Label(r2, text="ComfyUI：", fg="#a0a0b0", bg="#252530", width=11, anchor="w", font=("微软雅黑", 8)).pack(side=tk.LEFT)
        tk.Entry(r2, textvariable=comfy_var, bg="#141419", fg="#e2e8f0", bd=0, font=("Consolas", 9)).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)

        r3 = tk.Frame(sec2, bg="#252530")
        r3.pack(fill=tk.X, pady=(4, 6))
        tk.Label(r3, text="前端 JS 路径：", fg="#a0a0b0", bg="#252530", width=11, anchor="w", font=("微软雅黑", 8)).pack(side=tk.LEFT)
        tk.Entry(r3, textvariable=js_var, bg="#141419", fg="#e2e8f0", bd=0, font=("Consolas", 8)).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6), ipady=3)

        def browse_js():
            chosen = filedialog.askopenfilename(title="选择 remote_sync.js", filetypes=[("JavaScript", "*.js"), ("所有文件", "*.*")], parent=win)
            if chosen:
                js_var.set(chosen)

        def uninstall_js_action():
            cur_js = js_var.get().strip() or config.get("js_path", "")
            if not cur_js:
                messagebox.showinfo("提示", "当前未安装或未记录插件路径。", parent=win)
                return
            if not messagebox.askyesno("卸载确认", "确定要从 ComfyUI 中卸载并删除 ComfyUI-OP-LiveSync 插件吗？", parent=win):
                return
            ok, msg = uninstall_plugin_by_js(cur_js)
            if ok:
                js_var.set("")
                config["js_path"] = ""
                save_config(config)
                self.refresh_install_btn_state()
                self.append_log("[插件管理] 已卸载 ComfyUI 插件。")
                messagebox.showinfo("卸载完成", msg, parent=win)
            else:
                messagebox.showerror("卸载失败", msg, parent=win)

        tk.Button(r3, text="卸载", command=uninstall_js_action, bg="#991b1b", fg="white", bd=0, padx=7, pady=2, font=("微软雅黑", 8)).pack(side=tk.RIGHT)
        tk.Button(r3, text="选择", command=browse_js, bg="#3b82f6", fg="white", bd=0, padx=7, pady=2, font=("微软雅黑", 8)).pack(side=tk.RIGHT, padx=(0, 4))

        tk.Checkbutton(sec2, text="关闭窗口时弹窗确认（防止跑图时顺手误关）", variable=confirm_var, bg="#252530", fg="#e2e8f0", selectcolor="#141419", activebackground="#252530", activeforeground="#e2e8f0", font=("微软雅黑", 9)).pack(anchor="w")

        btn_row = tk.Frame(win, bg="#1e1e24")
        btn_row.pack(fill=tk.X, padx=14, pady=10)

        def apply_settings():
            old_port = config.get("port", 8000)
            old_mode = config.get("cache_mode", "temp")
            old_multi = bool(config.get("multi_sampler", False))
            try:
                new_port = int(port_var.get().strip())
                assert 1 <= new_port <= 65535
            except Exception:
                messagebox.showerror("端口无效", "请输入 1~65535 之间的有效端口号。", parent=win)
                return

            try:
                new_count = int(count_var.get().strip())
                assert 2 <= new_count <= 6
            except Exception:
                messagebox.showerror("数量无效", "多采样器数量请在 2 ~ 6 之间选择。", parent=win)
                return

            config["cache_mode"] = mode_var.get()
            config["save_dir"] = dir_var.get().strip() or DEFAULT_SAVE_DIR
            config["enable_sampler"] = sampler_var.get()
            config["multi_sampler"] = multi_var.get()
            config["sampler_count"] = new_count
            config["auto_ip"] = auto_ip_var.get()
            config["custom_ip"] = custom_ip_var.get().strip()
            config["port"] = new_port
            config["comfy_url"] = comfy_var.get().strip() or "http://127.0.0.1:8188"
            config["js_path"] = js_var.get().strip()
            config["confirm_on_close"] = confirm_var.get()
            save_config(config)

            if old_mode != "permanent" and config["cache_mode"] == "permanent" and not self.image_list:
                self.load_permanent_history()
            self.refresh_addr_and_mode()
            self.refresh_install_btn_state()
            self.refresh_sampler_ui()

            if not config["enable_sampler"]:
                sampler_txt = "关闭"
            elif config["multi_sampler"]:
                sampler_txt = f"多采样器({config['sampler_count']}个)"
            else:
                sampler_txt = "单采样器"
            self.append_log(f"[设置] 已更新 -> 储备: {self.get_mode_text()} | 采样器调整: {sampler_txt} | 地址: {self.api_addr}")

            if config["enable_sampler"] and config["multi_sampler"] and not old_multi:
                self.append_log("[提示] 多采样器参数已激活：请确保前端已更新至新版插件，并给对应采样器打上 [SAMPLER1]、[SAMPLER2] 等标签。")

            if new_port != old_port:
                extra = ""
                if config["js_path"]:
                    ok, msg = sync_port_to_js(config["js_path"], new_port)
                    self.append_log(f"[端口联动] {msg}")
                    extra = f"\n\n{msg}（记得在浏览器按 F5 刷新 ComfyUI）"
                messagebox.showinfo("提示", f"端口已修改为 {new_port}，重启网关软件后生效。{extra}", parent=win)
            win.destroy()

        tk.Button(btn_row, text="保存设置", command=apply_settings, bg="#22c55e", fg="white", bd=0, padx=18, pady=5, font=("微软雅黑", 9, "bold"), cursor="hand2").pack(side=tk.RIGHT)
        tk.Button(btn_row, text="取消", command=win.destroy, bg="#475569", fg="white", bd=0, padx=14, pady=5, font=("微软雅黑", 9), cursor="hand2").pack(side=tk.RIGHT, padx=(0, 8))

    def check_heartbeat(self):
        global is_connected, last_tags
        now = time.time()
        if last_heartbeat > 0 and (now - last_heartbeat <= 5.0):
            if not self._ui_connected:
                self._ui_connected = True
                self.status_lbl.config(text="● 已连接 ComfyUI 网页画布（就绪）", fg="#4ade80")
                if last_tags is not None:
                    self.update_tag_badges(last_tags)
        elif is_connected and (now - last_heartbeat > 5.0):
            is_connected = False
            last_tags = None
            self._ui_connected = False
            self.handle_event("status", False)
            self.handle_event("tags", None)
            self.append_log("[警告] ComfyUI 浏览器网页已断开连接，等待重连...")
        self.root.after(1500, self.check_heartbeat)

    def copy_addr(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.api_addr)
        self.root.update()
        self.append_log(f"[操作] 已复制地址到剪贴板: {self.api_addr}")

    def append_log(self, text):
        ts = time.strftime("%H:%M:%S")
        self.log_box.insert(tk.END, f"[{ts}] {text}\n")
        self.log_box.see(tk.END)

    def handle_event(self, event_type, payload):
        if event_type == "status":
            if payload == "port_error":
                self._ui_connected = False
                self.root.after(0, lambda: self.status_lbl.config(text="● 启动失败：监听端口已被占用（请关掉旧网关进程）", fg="#f87171"))
            elif payload:
                self._ui_connected = True
                self.root.after(0, lambda: self.status_lbl.config(text="● 已连接 ComfyUI 网页画布（就绪）", fg="#4ade80"))
            else:
                self._ui_connected = False
                self.root.after(0, lambda: self.status_lbl.config(text="● 浏览器画布已断开（请刷新 ComfyUI 网页）", fg="#f87171"))
        elif event_type == "tags":
            self.root.after(0, lambda p=payload: self.update_tag_badges(p))
        elif event_type == "queue":
            self.root.after(0, lambda c=payload: self.update_queue_badge(c))
        elif event_type == "log":
            self.root.after(0, lambda: self.append_log(payload))
        elif event_type == "image":
            self.root.after(0, lambda: self.add_image_and_show(payload))

    def on_close(self):
        if config.get("confirm_on_close", True):
            tip = "当前仍有生图任务正在运行，确定要强制退出吗？" if active_jobs > 0 else "确定要关闭 ComfyUI 实时网关吗？"
            if not messagebox.askyesno("退出确认", tip):
                return
        cleanup_temp_cache()
        self.root.destroy()
        os._exit(0)

def start_server():
    port = int(config.get("port", 8000))
    test_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        test_sock.bind(("0.0.0.0", port))
    except OSError as e:
        if gui_callback:
            gui_callback("status", "port_error")
            gui_callback("log", f"[致命错误] 端口 {port} 已被占用！请先关掉旧版网关进程或在设置中换端口。({e})")
        return
    finally:
        test_sock.close()

    try:
        uvicorn.run(api_app, host="0.0.0.0", port=port, log_config=None)
    except BaseException as e:
        if gui_callback:
            gui_callback("status", "port_error")
            gui_callback("log", f"[致命错误] 网关服务异常停止: {e}")

if __name__ == "__main__":
    cleanup_temp_cache()
    root = tk.Tk()
    app = GatewayApp(root)
    threading.Thread(target=start_server, daemon=True).start()
    root.mainloop()
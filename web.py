# -*- coding: utf-8 -*-
"""多智能体投研系统 - Web UI 后端

启动:python web.py
访问:http://127.0.0.1:5000
"""
from __future__ import annotations

import os
import sys
import json
import subprocess
import datetime as dt
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import urllib.error
from flask import Flask, render_template, jsonify, request, abort

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "reports"
sys.path.insert(0, str(ROOT))

import llm_orchestrator  # noqa: E402

app = Flask(__name__, template_folder="templates", static_folder="static")

PROVIDER_PRESETS = (
    {
        "provider": "MiniMax",
        "hosts": ("minimaxi.com", "minimax.io"),
        "base_url": "https://api.minimaxi.com/v1",
        "model": "MiniMax-M3",
    },
    {
        "provider": "DeepSeek",
        "hosts": ("deepseek.com",),
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    {
        "provider": "OpenAI",
        "hosts": ("openai.com",),
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    {
        "provider": "通义千问",
        "hosts": ("aliyuncs.com",),
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
    },
    {
        "provider": "智谱 GLM",
        "hosts": ("bigmodel.cn",),
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-flash",
    },
    {
        "provider": "Kimi",
        "hosts": ("moonshot.cn",),
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
    },
    {
        "provider": "OpenRouter",
        "hosts": ("openrouter.ai",),
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
    },
    {
        "provider": "Groq",
        "hosts": ("groq.com",),
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
    },
    {
        "provider": "SiliconFlow",
        "hosts": ("siliconflow.cn",),
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-7B-Instruct",
    },
    {
        "provider": "Mistral",
        "hosts": ("mistral.ai",),
        "base_url": "https://api.mistral.ai/v1",
        "model": "mistral-small-latest",
    },
    {
        "provider": "xAI",
        "hosts": ("x.ai",),
        "base_url": "https://api.x.ai/v1",
        "model": "grok-3-mini",
    },
)


def _provider_for_host(hostname: str):
    hostname = (hostname or "").lower()
    for preset in PROVIDER_PRESETS:
        if any(hostname == host or hostname.endswith("." + host) for host in preset["hosts"]):
            return preset
    return None


def _normalize_api_base(raw: str):
    raw = (raw or "").strip()
    if not raw:
        raw = llm_orchestrator.DEFAULT_BASE_URL
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("API 基础地址格式无效")

    preset = _provider_for_host(parsed.hostname)
    if preset:
        canonical = urlparse(preset["base_url"])
        path = parsed.path.rstrip("/")
        if parsed.hostname == canonical.hostname and path == canonical.path.rstrip("/"):
            return raw.rstrip("/"), preset
        return preset["base_url"], preset

    path = parsed.path.rstrip("/")
    if path.endswith("/chat/completions"):
        path = path[: -len("/chat/completions")].rstrip("/")
    return f"{parsed.scheme}://{parsed.netloc}{path}", None


def _pick_chat_model(model_ids):
    bad_terms = ("embedding", "embed-", "rerank", "moderation", "whisper", "tts", "image", "dall-e")
    candidates = [
        str(item.get("id", "")).strip()
        for item in model_ids
        if isinstance(item, dict) and item.get("id")
        and not any(term in str(item.get("id", "")).lower() for term in bad_terms)
    ]
    if not candidates:
        return ""
    preferred = (
        "gpt-4o-mini",
        "deepseek-chat",
        "qwen-plus",
        "glm-4-flash",
        "minimax-m3",
        "llama-3.3-70b",
        "mistral-small",
    )
    for wanted in preferred:
        for model_id in candidates:
            if wanted in model_id.lower():
                return model_id
    return candidates[0]


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/detect-provider", methods=["POST"])
def detect_provider():
    """根据 API 地址识别服务商；未知服务商通过 /models 自动选择模型。"""
    data = request.get_json(silent=True) or {}
    try:
        base_url, preset = _normalize_api_base(data.get("base_url", ""))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    if preset:
        return jsonify({
            "ok": True,
            "provider": preset["provider"],
            "base_url": base_url,
            "model": preset["model"],
            "source": "provider",
        })

    api_key = (data.get("api_key") or "").strip()
    if not api_key:
        return jsonify({
            "ok": False,
            "error": "未识别的服务商，请先填写 API Key，系统会读取模型列表自动识别。",
        }), 400

    req = Request(
        base_url.rstrip("/") + "/models",
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with urlopen(req, timeout=12) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        return jsonify({"ok": False, "error": f"读取模型列表失败：HTTP {exc.code} {detail}"}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": f"读取模型列表失败：{exc}"}), 400

    model = _pick_chat_model(result.get("data", []))
    if not model:
        return jsonify({"ok": False, "error": "接口没有返回可用的对话模型"}), 400
    return jsonify({
        "ok": True,
        "provider": urlparse(base_url).hostname,
        "base_url": base_url,
        "model": model,
        "source": "models",
    })


@app.route("/api/reports", methods=["GET"])
def list_reports():
    """列出 reports/ 下所有报告,按 mtime 倒序。"""
    if not REPORTS.exists():
        return jsonify({"reports": []})
    items = []
    for p in REPORTS.glob("*.md"):
        st = p.stat()
        items.append({
            "name": p.name,
            "size": st.st_size,
            "mtime": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
        })
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return jsonify({"reports": items})


def _safe_report_path(name: str):
    name = (name or "").strip()
    if not name or name != Path(name).name or not name.lower().endswith(".md"):
        abort(400, "invalid name")
    fpath = (REPORTS / name).resolve()
    if fpath.parent != REPORTS.resolve():
        abort(400, "invalid name")
    return fpath


@app.route("/api/reports/delete", methods=["POST"])
def delete_reports():
    """批量删除选中的报告；先校验全部路径，再执行删除。"""
    data = request.get_json(silent=True) or {}
    names = data.get("names")
    if not isinstance(names, list) or not names:
        return jsonify({"ok": False, "error": "请选择要删除的报告"}), 400

    unique_names = list(dict.fromkeys(str(name).strip() for name in names))
    targets = []
    for name in unique_names:
        fpath = _safe_report_path(name)
        if not fpath.is_file():
            return jsonify({"ok": False, "error": f"报告不存在：{name}"}), 404
        targets.append(fpath)

    for fpath in targets:
        fpath.unlink()
    return jsonify({"ok": True, "deleted": [p.name for p in targets]})


@app.route("/api/report/<name>", methods=["GET"])
def get_report(name: str):
    """读取单个报告内容。"""
    fpath = _safe_report_path(name)
    if not fpath.exists() or not fpath.is_file():
        abort(404, "not found")
    return jsonify({
        "name": name,
        "content": fpath.read_text(encoding="utf-8"),
        "mtime": dt.datetime.fromtimestamp(fpath.stat().st_mtime).isoformat(timespec="seconds"),
    })


@app.route("/api/run", methods=["POST"])
def run_analysis():
    """
    跑一次分析。
    Body: { "code", "scenario", "window", "api_key"(可选), "base_url"(可选), "model"(可选), "use_llm"(bool, 默认 true) }
    """
    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip()
    scenario = (data.get("scenario") or "中线").strip()
    window = (data.get("window") or "3个月").strip()
    api_key = (data.get("api_key") or "").strip()
    base_url = (data.get("base_url") or "https://api.minimaxi.com/v1").strip()
    model = (data.get("model") or "MiniMax-M3").strip()
    use_llm = bool(data.get("use_llm", True))

    if not code or not code.isdigit() or len(code) != 6:
        return jsonify({"ok": False, "error": "代码必须是 6 位数字"}), 400
    if scenario not in ("短线", "中线", "长线"):
        return jsonify({"ok": False, "error": "场景必须是 短线/中线/长线"}), 400
    # 关键:用 LLM 必须带 key。不带 key 直接 400,不调 run.py、不写半成品报告、不编造。
    if use_llm and not api_key:
        return jsonify({
            "ok": False,
            "need_api_key": True,
            "error": "未提供 API Key,拒绝运行(避免编造分析)。请在左侧填入 API Key 后重跑。",
        }), 400
    if not use_llm:
        return jsonify({
            "ok": False,
            "error": "本系统不接受跳过 LLM 的分析(避免编造数据)。请填入 API Key 后重跑。",
        }), 400

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    # 1. 调 run.py 拉数据(走子进程,避免污染 Flask 状态)
    try:
        proc = subprocess.run(
            [sys.executable, "run.py", code, scenario, window],
            cwd=str(ROOT),
            capture_output=True,
            text=False,
            timeout=120,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return jsonify({"ok": False, "error": "akshare 拉数据超时(>120s)"}), 504
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

    if proc.returncode == 2:
        # L4 session 熔断,不进 LLM
        return jsonify({
            "ok": False,
            "blocked": True,
            "exit_code": 2,
            "stdout": proc.stdout.decode("utf-8", errors="replace"),
        })

    if proc.returncode != 0:
        return jsonify({
            "ok": False,
            "error": "run.py 失败",
            "exit_code": proc.returncode,
            "stderr": proc.stderr.decode("utf-8", errors="replace"),
        }), 500

    # 2. 从最新报告读出数据快照 + 占位报告 markdown
    # run.py 写完报告后,reports/ 里有最新一份
    today = dt.date.today().isoformat()
    base_name = f"{today}-{code}-{scenario}"
    candidates = sorted(REPORTS.glob(f"{base_name}*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        return jsonify({"ok": False, "error": "未找到生成的报告"}), 500
    latest = candidates[0]
    report_md = latest.read_text(encoding="utf-8")

    # 提取数据快照 JSON
    import re
    m = re.search(r"##\s*一、?\s*数据快照\s*\n+```json\s*\n([\s\S]+?)\n```", report_md)
    if not m:
        return jsonify({"ok": False, "error": "报告中无数据快照"}), 500
    try:
        data_snapshot = json.loads(m.group(1))
    except json.JSONDecodeError as e:
        return jsonify({"ok": False, "error": f"快照 JSON 解析失败: {e}"}), 500

    # 3. 调 LLM(走到这里 use_llm 必为 True、api_key 必非空,前面已校验)
    llm_result = llm_orchestrator.run_full_pipeline(
        api_key=api_key,
        base_url=base_url,
        model=model,
        code=code,
        scenario=scenario,
        window=window,
        data_snapshot=data_snapshot,
    )

    # 4. 把 LLM 结果填回报告
    if llm_result and llm_result.get("filled"):
        new_md = llm_orchestrator.fill_report(report_md, llm_result["filled"])
        latest.write_text(new_md, encoding="utf-8")
        report_md = new_md

    return jsonify({
        "ok": True,
        "exit_code": 0,
        "report_name": latest.name,
        "report_content": report_md,
        "llm_used": bool(use_llm and api_key),
        "llm_mock": bool(llm_result and llm_result.get("mock")),
        "llm_partial": bool(llm_result and llm_result.get("partial")),
        "llm_errors": llm_result.get("errors", {}) if llm_result else {},
        "stdout": proc.stdout.decode("utf-8", errors="replace"),
    })


if __name__ == "__main__":
    print("=" * 60)
    print("  多智能体投研系统 - Web UI")
    print("  浏览器打开: http://127.0.0.1:5000")
    print("  退出:Ctrl+C")
    print("=" * 60)
    app.run(host="127.0.0.1", port=5000, debug=False)

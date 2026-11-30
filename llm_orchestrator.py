# -*- coding: utf-8 -*-
"""
LLM 编排器:按 agents/l1_director/director.md 的协议跑 6 个 agent。

调用流程:
  data snapshot → L2 三分析师 → 数据共识摘要 → L3 辩论 → 焦点摘要 → L4 交易员 → 填报告

设计:
- 不用 openai SDK,用 urllib 直接 POST(标准库,零依赖)
- api_key 每次调用传入,不存盘
- 每个 LLM 调用可独立失败降级
- 失败时返回 ok=False,主流程不会崩溃
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AGENTS = ROOT / "agents"

# MiniMax 配置(可被参数覆盖)
DEFAULT_BASE_URL = "https://api.minimaxi.com/v1"
DEFAULT_MODEL = "MiniMax-M3"

# 6 个 agent 的 prompt 路径
PROMPT_PATHS = {
    "director": AGENTS / "l1_director" / "director.md",
    "technical": AGENTS / "l2_analysts" / "technical" / "technical.md",
    "fundamental": AGENTS / "l2_analysts" / "fundamental" / "fundamental.md",
    "sentiment": AGENTS / "l2_analysts" / "sentiment" / "sentiment.md",
    "debate": AGENTS / "l3_debate" / "debate_judge.md",
    "trader": AGENTS / "l4_trader" / "trader.md",
}


def _load_prompt(role: str) -> str:
    p = PROMPT_PATHS.get(role)
    if not p or not p.exists():
        return ""
    return p.read_text(encoding="utf-8")


def _http_post_json(url: str, headers: dict, payload: dict, timeout: int = 60) -> dict:
    """标准库 POST,无第三方依赖。"""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
    return json.loads(body)


def call_llm(
    api_key: str,
    base_url: str,
    model: str,
    messages: list,
    timeout: int = 60,
    max_retries: int = 1,
) -> dict:
    """
    调一次 LLM(OpenAI 兼容 chat/completions)。
    返回 {"ok": True, "content": "..."} 或 {"ok": False, "error": "..."}。
    """
    if not api_key:
        return {"ok": False, "error": "API key 为空"}
    if not base_url:
        base_url = DEFAULT_BASE_URL
    if not model:
        model = DEFAULT_MODEL

    url = base_url.rstrip("/") + "/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.3,
    }
    last_err = "未知错误"
    for attempt in range(max_retries + 1):
        try:
            resp = _http_post_json(url, headers, payload, timeout=timeout)
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            last_err = f"HTTP {e.code}: {err_body[:300]}"
            # 只对 5xx / 429 重试,其他(401/400)直接返回
            if e.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                continue
            return {"ok": False, "error": last_err}
        except urllib.error.URLError as e:
            last_err = f"网络错误: {e.reason}"
            if attempt < max_retries:
                continue
            return {"ok": False, "error": last_err}
        except Exception as e:
            last_err = f"调用异常: {e}"
            # timeout / 临时错误都重试一次
            if attempt < max_retries:
                continue
            return {"ok": False, "error": last_err}

        # 请求成功,解析响应
        try:
            content = resp["choices"][0]["message"]["content"]
            # strip 推理模型的 <think>...</think> 思考过程
            import re as _re
            content = _re.sub(r"<think>[\s\S]*?</think>\n*", "", content).strip()
            # 关键:strip 后为空说明 LLM 只输出了思考过程,可能是 LLM 临时抽风,重试一次
            if not content:
                last_err = "LLM 输出为空(strip think 后无正文)"
                if attempt < max_retries:
                    continue
                return {"ok": False, "error": last_err}
            return {"ok": True, "content": content}
        except (KeyError, IndexError, TypeError) as e:
            last_err = f"响应格式异常: {e}; raw={str(resp)[:300]}"
            return {"ok": False, "error": last_err}
    return {"ok": False, "error": last_err}


def _build_messages(role: str, task: str, snapshot_text: str) -> list:
    """组装 messages:[system, user]"""
    system_prompt = _load_prompt(role)
    user_msg = f"## 任务\n{task}\n\n## 数据快照\n```json\n{snapshot_text}\n```\n\n请严格按 system prompt 中的输出格式给出结论。"
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_msg},
    ]


# ─────────────────────────────────────────────────────────────
# 6 人团调度
# ─────────────────────────────────────────────────────────────
def run_full_pipeline(
    api_key: str,
    base_url: str,
    model: str,
    code: str,
    scenario: str,
    window: str,
    data_snapshot: dict,
) -> dict:
    """
    跑完整 6 人团链路。返回:
    {
      "ok": True/False,
      "filled": {
        "l2_technical": "...",
        "l2_fundamental": "...",
        "l2_sentiment": "...",
        "consensus": "...",
        "debate_bull": "...",
        "debate_bear": "...",
        "debate_judge": "...",
        "trader_plan": "...",
      },
      "errors": {agent: error_str},
    }
    """
    snap = json.dumps(data_snapshot, ensure_ascii=False, indent=2)
    task = f"{code} {scenario} {window}"
    filled = {}
    errors = {}

    # === Step 1: L2 三分析师(并行可做但串行简单)
    # L2 用 120s(基本面财报+宏观+资金多字段,默认 60s 不够)
    for role, key in [("technical", "l2_technical"),
                      ("fundamental", "l2_fundamental"),
                      ("sentiment", "l2_sentiment")]:
        msgs = _build_messages(role, task, snap)
        r = call_llm(api_key, base_url, model, msgs, timeout=120)
        if r["ok"]:
            filled[key] = r["content"]
        else:
            errors[key] = r["error"]
            # 失败时降级:dict(raw 字段 + 错误信息)。
            # (1) 前端 fill_report 时会看到 dict 标识,显示错误但保留数据视图
            # (2) L3/L4 拼装 l2_combined 时 dict 会被 repr,不会污染后续 LLM 输入
            filled[key] = {"__llm_error__": r["error"][:200], "__raw_snapshot__": data_snapshot.get(role) or {}}

    # === Step 2: Director 做数据共识摘要
    def _to_text(v):
        if isinstance(v, dict) and "__llm_error__" in v:
            err = v["__llm_error__"]
            raw = v.get("__raw_snapshot__") or {}
            raw_str = "\n".join(f"- {kk}: {vv}" for kk, vv in list(raw.items())[:6])
            return f"(LLM 失败:{err})\nraw:\n{raw_str}"
        return str(v) if v else "(空)"
    l2_combined = "\n\n---\n\n".join([
        f"### {k}\n{_to_text(v)}" for k, v in filled.items() if k.startswith("l2_")
    ])
    consensus_msgs = [
        {"role": "system", "content": _load_prompt("director")},
        {"role": "user", "content": (
            f"## 任务\n为 {code} 在 {scenario} {window} 内做数据共识摘要。\n\n"
            f"## L2 三份报告\n{l2_combined}\n\n"
            f"## 严格按你的 L2→L3 摘要模板输出(≤300 字)。"
        )},
    ]
    r = call_llm(api_key, base_url, model, consensus_msgs, timeout=120)
    if r["ok"]:
        filled["consensus"] = r["content"]
    else:
        errors["consensus"] = r["error"]
        filled["consensus"] = {"__llm_error__": r["error"][:200]}

    # === Step 3: L3 辩论
    debate_msgs = [
        {"role": "system", "content": _load_prompt("debate")},
        {"role": "user", "content": (
            f"## 任务\n为 {code} {scenario} {window} 做多空对抗并给出最终裁决。\n\n"
            f"## 数据共识摘要\n{filled['consensus']}\n\n"
            f"## 严格按你的最终输出格式输出(多头/空头/主管三段)。"
        )},
    ]
    r = call_llm(api_key, base_url, model, debate_msgs)
    if r["ok"]:
        # 解析多头/空头/主管
        filled["debate_full"] = r["content"]
        bull = _extract_section(r["content"], "多头立论")
        bear = _extract_section(r["content"], "空头反驳")
        judge = _extract_section(r["content"], "研究主管裁决")
        filled["debate_bull"] = bull
        filled["debate_bear"] = bear
        filled["debate_judge"] = judge
    else:
        errors["debate"] = r["error"]
        filled["debate_full"] = "⚠️ 辩论失败"
        filled["debate_bull"] = "(LLM 失败)"
        filled["debate_bear"] = "(LLM 失败)"
        filled["debate_judge"] = "(LLM 失败)"

    # === Step 4: Director 做多空焦点摘要
    # debate_full / judge 可能是 dict,要安全转字符串
    def _dflt(v):
        if isinstance(v, dict):
            return f"(LLM 失败:{v.get("__llm_error__", "未知")})"
        return v or ""
    focus_msgs = [
        {"role": "system", "content": _load_prompt("director")},
        {"role": "user", "content": (
            f"## 任务\n为 {code} 做多空焦点摘要(≤200 字)。\n\n"
            f"## 辩论纪要\n{_dflt(filled.get("debate_full"))}\n\n"
            f"## 严格按你的 L3→L4 摘要模板输出。"
        )},
    ]
    r = call_llm(api_key, base_url, model, focus_msgs, timeout=120)
    if r["ok"]:
        filled["focus"] = r["content"]
    else:
        errors["focus"] = r["error"]
        # 降级:用辩论 judge(L3 真实产物);若 judge 也是 dict,trader 那边再判
        filled["focus"] = _dflt(filled.get("debate_judge"))

    # === Step 5: L4 交易员
    market_snapshot = json.dumps(
        data_snapshot.get("kline_summary") or {},
        ensure_ascii=False,
        indent=2,
    )
    trader_msgs = [
        {"role": "system", "content": _load_prompt("trader")},
        {"role": "user", "content": (
            f"## 任务\n为 {code} {scenario} {window} 给出具体执行计划。\n\n"
            f"## L3 裁决摘要\n{filled['focus']}\n\n"
            f"## 行情数据快照\n```json\n{market_snapshot}\n```\n\n"
            f"## L2 数据共识\n{_dflt(filled.get('consensus'))}\n\n"
            f"## 严格按你的输出格式输出。"
        )},
    ]
    r = call_llm(api_key, base_url, model, trader_msgs, timeout=120)
    if r["ok"]:
        filled["trader_plan"] = r["content"]
    else:
        errors["trader"] = r["error"]
        filled["trader_plan"] = {"__llm_error__": r["error"][:200]}

    return {
        "ok": len(errors) == 0,
        "partial": len(errors) > 0,
        "filled": filled,
        "errors": errors,
    }


def _extract_section(text: str, name: str) -> str:
    """从 L3 完整输出中提取指定标题段(兼容 ## / ### 和常见近义标题)。"""
    aliases = {
        "多头立论": ("多头立论", "多头观点", "看多理由", "看多"),
        "空头反驳": ("空头反驳", "空头观点", "看空理由", "看空"),
        "研究主管裁决": ("研究主管裁决", "最终裁决", "主管裁决", "最终结论"),
    }.get(name, (name,))

    lines = text.split("\n")
    out = []
    capture = False
    for line in lines:
        stripped = line.strip()
        heading_title = ""
        if stripped.startswith("#"):
            heading_title = stripped.lstrip("#").strip(" *:：")

        if heading_title and any(alias in heading_title for alias in aliases):
            if capture:
                break
            capture = True
            continue
        if capture and heading_title:
            break
        if capture:
            out.append(line)
    return "\n".join(out).strip() or f"(未找到 {name} 段)"


# ─────────────────────────────────────────────────────────────
# 报告填充
# ─────────────────────────────────────────────────────────────
def fill_report(md: str, filled: dict) -> str:
    """
    把 LLM 填的内容插回报告 markdown。
    """
    out = md
    # 先清掉 H2/H3 标题里的"待 LLM 填"等占位字样
    out = _clean_placeholder_headers(out)
    out = _replace_l2(out, "技术面", filled.get("l2_technical", ""))
    out = _replace_l2(out, "基本面", filled.get("l2_fundamental", ""))
    out = _replace_l2(out, "消息面", filled.get("l2_sentiment", ""))
    out = _replace_codeblock(out, "## 三、数据共识摘要", filled.get("consensus", ""))
    out = _replace_under_header(out, "### 多头立论", filled.get("debate_bull", ""))
    out = _replace_under_header(out, "### 空头反驳", filled.get("debate_bear", ""))
    out = _replace_under_header(out, "### 研究主管裁决", filled.get("debate_judge", ""))
    out = _replace_codeblock(out, "## 五、L4", filled.get("trader_plan", ""))
    return out


def _clean_placeholder_headers(md: str) -> str:
    """去掉 H2/H3 标题里的"待填"/"待 LLM 填"/"待 LLM 填充"等。"""
    import re
    # 只删除完整包裹的 placeholder 括号片段,保留标题其它内容
    pattern = re.compile(r"[(（](?:待 LLM 填充|待 LLM 填|待填|待 LLM )[)）]")
    return pattern.sub("", md)

def _replace_l2(md: str, name: str, content: str) -> str:
    """
    替换 ### {name} 块:从 ### {name} 标题到下一个 ### 或 ## 之间整段替换。
    放宽点:
      - 标题允许带 emoji/前后缀(只要包含 name 就匹配)
      - 允许 LLM 返回整段以 ## 开头(剥掉首行)
      - LLM 内容为空时,降级为 "(LLM 失败/未填)",**不**把模板占位一起吞掉
      - LLM 内容看上去就是模板占位(全是 "[]" / "[ ]" / "(待填)"),也按未填处理
      - content 是 dict(降级 fallback)时,渲染为"⚠️ 失败 + raw 字段"
    """
    # 降级:content 是 dict(L2 agent 失败)
    if isinstance(content, dict) and "__llm_error__" in content:
        import json as _json
        err = content.get("__llm_error__", "未知错误")
        raw = content.get("__raw_snapshot__") or {}
        # 渲染 raw 字段(限前 8 个,避免报告爆长)
        raw_lines = []
        if isinstance(raw, dict):
            for k, v in list(raw.items())[:8]:
                if k.startswith("_") and k not in ("_mock", "_data_source"):
                    continue
                raw_lines.append(f"- {k}: {v}")
        raw_block = "\n".join(raw_lines) if raw_lines else "(无 raw 数据)"
        content = f"⚠️ LLM 失败:{err}\n\n**raw 字段(供人查看,LLM 未解读)**\n{raw_block}"

    lines = md.split("\n")
    out = []
    i = 0
    placeholder_signals = ("[ ]", "[]", "（待填）", "（待 LLM 填）", "（待 LLM 填充）", "(待填)", "(待 LLM 填)", "(LLM 未填)")
    def _is_placeholder_text(t: str) -> bool:
        t2 = t.strip()
        if not t2:
            return True
        for sig in placeholder_signals:
            if sig in t2:
                return True
        return False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("###") and not stripped.startswith("####") and name in stripped:
            # 清理标题里的占位字样
            new_header = stripped
            for tag in ("（待填）", "（待 LLM 填）", "（待 LLM 填充）", "(待填)", "(待 LLM 填)", "(ETF 模式)"):
                new_header = new_header.replace(tag, "")
            new_header = new_header.rstrip()

            if content and not _is_placeholder_text(content):
                content_lines = content.split("\n")
                # 剥掉 LLM 输出里重复的 H3 标题(如首行 "### 消息面" 跟模板标题撞)
                if content_lines and content_lines[0].lstrip("# ").strip().startswith(name):
                    content_lines = content_lines[1:]
                if content_lines and content_lines[0].startswith("##"):
                    content_lines = content_lines[1:]
                # 剥尾部的空行
                while content_lines and not content_lines[-1].strip():
                    content_lines.pop()
                body_lines = content_lines
            else:
                body_lines = ["(LLM 未填,请看链路日志)"]

            out.append(new_header)
            out.append("")
            out.extend(body_lines)
            out.append("")
            i += 1
            # 跳过原占位行(直到下一个 ### / ##)
            while i < len(lines):
                ls = lines[i].strip()
                if ls.startswith("###") or ls.startswith("##"):
                    break
                i += 1
            continue
        out.append(line)
        i += 1
    return "\n".join(out)


def _replace_under_header(md: str, header: str, content: str) -> str:
    """
    在 header 行下面替换 content,清空原占位。
    放宽:
      - header 匹配允许带 emoji(只要 header 文本出现在 stripped 行里)
      - content 为空/占位文字时,降级为 "(LLM 失败/未填)"
      - content 是 dict(LLM 失败 + 降级数据)时,渲染为错误文字
    """
    if isinstance(content, dict) and "__llm_error__" in content:
        content = f"⚠️ LLM 失败:{content.get('__llm_error__', '未知')}"
    lines = md.split("\n")
    out = []
    i = 0
    placeholder_signals = ("[ ]", "[]", "（待填）", "(待填)", "(LLM 未填)", "(未找到 ")
    def _is_placeholder_text(t: str) -> bool:
        t2 = t.strip()
        if not t2:
            return True
        for sig in placeholder_signals:
            if sig in t2:
                return True
        return False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("###") and header in stripped:
            out.append(line)
            out.append("")
            if content and not _is_placeholder_text(content):
                out.append(content)
            else:
                out.append(f"(LLM 未填,{header} 段缺失)")
            out.append("")
            i += 1
            while i < len(lines):
                if lines[i].strip().startswith("###") or lines[i].strip().startswith("##"):
                    break
                i += 1
            continue
        out.append(line)
        i += 1
    return "\n".join(out)


def _replace_codeblock(md: str, after_header: str, content: str) -> str:
    """
    找到含 after_header 的 H2 标题,后面 ``` ``` 代码块,清空代码块内容后写入新 content。
    放宽:content 为空/占位文字时,降级为 "(LLM 失败/未填)"。
    dict(L3/L4 失败)时,降级为错误文字。
    """
    if isinstance(content, dict) and "__llm_error__" in content:
        content = f"⚠️ LLM 失败:{content.get('__llm_error__', '未知')}"
    lines = md.split("\n")
    out = []
    i = 0
    placeholder_signals = ('[ ]', '[]', '（待填）', '(待填)', '(LLM 未填)', '⚠️ 共识摘要失败', '⚠️ 交易员失败')
    def _is_placeholder_text(t):
        t2 = t.strip()
        if not t2:
            return True
        for sig in placeholder_signals:
            if sig in t2:
                return True
        return False

    while i < len(lines):
        line = lines[i]
        if after_header in line:
            out.append(line)
            out.append("")
            i += 1
            # 找到 opening ```
            while i < len(lines) and not lines[i].strip().startswith("```"):
                i += 1
            if i < len(lines):
                out.append(lines[i])  # opening ```
                i += 1
                # 跳过原代码块内容(直到 closing ```)
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    i += 1
                # 写入新内容
                if content and not _is_placeholder_text(content):
                    out.append(content)
                else:
                    out.append("(LLM 未填," + after_header.strip("#").strip() + " 段缺失)")
                # 保留 closing ```
                if i < len(lines):
                    out.append(lines[i])
                    i += 1
            continue
        out.append(line)
        i += 1
    return "\n".join(out)



# ─────────────────────────────────────────────────────────────
# 注意:不再提供 mock 流水线。无 API key 时由 web.py 直接 400 拒绝,
# 避免给用户编造出来的 LLM 分析。
if __name__ == "__main__":
    print("orchestrator module OK")
    print("loaded prompts:", [k for k, v in PROMPT_PATHS.items() if v.exists()])

# -*- coding: utf-8 -*-
"""
多智能体投研系统 - 入口脚本

用法：
    python run.py <代码> [场景] [时间窗口]

示例：
    python run.py 600519 中线 3个月
    python run.py 159272
    python run.py 510300 短线 2周
"""
from __future__ import annotations

import os
import sys
import json
import argparse
import datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from data_adapters.technical import get_kline
from data_adapters.fundamental import get_financials, get_etf_metrics
from data_adapters.sentiment import get_sentiment, get_etf_flow


def detect_kind(code: str) -> str:
    c = code.strip()
    if not c.isdigit() or len(c) != 6:
        return "stock"
    if c[:2] in ("15", "16", "51", "56", "58"):
        return "etf"
    return "stock"


def _latest_quarter(quarterly: list) -> dict | None:
    """从按时间正序的 quarterly 列表中取最新一条。"""
    if not quarterly:
        return None
    # 按 period 字符串降序排（YYYYMMDD 格式字符串能直接比）
    return sorted(quarterly, key=lambda q: q.get("period", ""), reverse=True)[0]


SESSION_HARD_LIMIT = 2  # L4 铁律：当日同 code+scenario 已分析 >= 2 次则拒绝


def _scan_today_reports(code: str, scenario: str) -> list:
    """扫 reports/ 下当日同 code+scenario 的所有报告（含 base 文件名）。"""
    from pathlib import Path as _P
    today = dt.date.today().isoformat()
    base = f"{today}-{code}-{scenario}"
    report_dir = ROOT / "reports"
    if not report_dir.exists():
        return []
    # 匹配 base.md / base-2.md / base-filled.md 等
    return sorted([p for p in report_dir.glob(f"{base}*.md")])


def check_session_limit(code: str, scenario: str) -> tuple:
    """
    L4 session 熔断：扫 reports/ 下当日同 code+scenario 的报告数。
    返回 (是否允许, 已存在报告数, 报告文件名列表)。
    """
    matches = _scan_today_reports(code, scenario)
    return (len(matches) < SESSION_HARD_LIMIT, len(matches), [m.name for m in matches])


def render_stock_data(code: str, scenario: str, window: str) -> dict:
    print(f"  [1/4] 拉基本面 ...", end=" ", flush=True)
    try:
        fund = get_financials(code)
        print(f"OK (src={fund.get('_data_source')})")
    except Exception as e:
        fund = {"_error": str(e)}
        print(f"FAIL: {e}")

    print(f"  [2/4] 拉消息面 ...", end=" ", flush=True)
    try:
        sent = get_sentiment(code)
        print(f"OK (mock={sent.get('_mock')})")
    except Exception as e:
        sent = {"_error": str(e)}
        print(f"FAIL: {e}")

    print(f"  [3/4] 拉 K 线  ...", end=" ", flush=True)
    try:
        k = get_kline(code, 60)
        print(f"OK (days={len(k['close'])}, src={k.get('_data_source','mock')})")
    except Exception as e:
        k = {"_error": str(e)}
        print(f"FAIL: {e}")

    return {"fundamental": fund, "sentiment": sent, "kline": k, "kind": "stock"}


def render_etf_data(code: str, scenario: str, window: str) -> dict:
    print(f"  [1/4] 拉 ETF 基本面 ...", end=" ", flush=True)
    try:
        fund = get_etf_metrics(code)
        print(f"OK (src={fund.get('_data_source')})")
    except Exception as e:
        fund = {"_error": str(e)}
        print(f"FAIL: {e}")

    print(f"  [2/4] 拉 ETF 资金面 ...", end=" ", flush=True)
    try:
        sent = get_etf_flow(code)
        print(f"OK (src={'akshare' if not sent.get('_mock') else 'mock'})")
    except Exception as e:
        sent = {"_error": str(e)}
        print(f"FAIL: {e}")

    print(f"  [3/4] 拉 K 线  ...", end=" ", flush=True)
    try:
        k = get_kline(code, 60)
        print(f"OK (days={len(k['close'])}, src={k.get('_data_source','mock')})")
    except Exception as e:
        k = {"_error": str(e)}
        print(f"FAIL: {e}")

    return {"fundamental": fund, "sentiment": sent, "kline": k, "kind": "etf"}


def print_summary(code: str, kind: str, data: dict) -> None:
    print()
    print(f"=== {code} 数据摘要 ({kind}) ===")
    f = data["fundamental"]
    s = data["sentiment"]
    k = data["kline"]

    if kind == "etf":
        print(f"  跟踪指数 : {f.get('tracking_index')} ({f.get('tracking_index_code')})")
        print(f"  指数 PE  : {f.get('index_pe')} (5年分位: {f.get('index_pe_percentile_5y')})")
        print(f"  折溢价率 : {f.get('premium_discount')}%  (对买方: {'有利' if (f.get('premium_discount') or 0) < 0 else '不利/中性'})")
        print(f"  跟踪误差 : {f.get('tracking_error_annualized')}% / 年化")
        print(f"  流动性   : 日均 {f.get('avg_daily_amount')}，份额 {f.get('total_share')}")
        print(f"  资金流向 : 5日份额 {(s.get('share_change_5d_pct') or 0):+.2f}%, 20日 {(s.get('share_change_20d_pct') or 0):+.2f}%")
    else:
        latest = _latest_quarter(f.get("quarterly", []))
        if latest:
            np = latest.get("net_profit")
            np_str = f"{np:.0f}" if np is not None else "?"
            roe = latest.get("roe")
            roe_str = f"{roe*100:.1f}%" if roe is not None else "?"
            print(f"  最新季报 : {latest.get('period')}, 营收 {latest.get('revenue'):.0f}, "
                  f"净利 {np_str}, ROE {roe_str}")
        print(f"  PE-TTM  : {f.get('pe_ttm')}, PB {f.get('pb')}, 市值 {f.get('market_cap')}亿")
        print(f"  资金流向 : 主力 {s.get('main_capital_flow_5d', 0):+.1f}亿, "
              f"北向 {s.get('north_bound_flow_5d', 0):+.1f}亿")

    if k.get("close"):
        closes = k["close"]
        ma5 = k.get("ma5", [None])[-1]
        ma20 = k.get("ma20", [None])[-1]
        ma5_str = f"{ma5:.2f}" if ma5 else "?"
        ma20_str = f"{ma20:.2f}" if ma20 else "?"
        print(f"  最新收盘 : {closes[-1]:.4f}  (60日区间 {min(closes):.2f} - {max(closes):.2f})")
        print(f"  MA5/MA20 : {ma5_str} / {ma20_str}  "
              f"({'多头' if (ma5 or 0) > (ma20 or 0) else '空头' if (ma5 or 0) < (ma20 or 0) else '纠缠'})")
    print()


def build_report(code: str, scenario: str, window: str, data: dict) -> str:
    today = dt.date.today().isoformat()
    kind = data["kind"]
    # 查名字(查不到用 code 兜底)
    try:
        from data_adapters.fundamental import lookup_name as _lookup_name
        stock_name = _lookup_name(code)
    except Exception:
        stock_name = code
    name_display = f"{stock_name} ({code})" if stock_name != code else code
    f = data["fundamental"]
    s = data["sentiment"]
    k = data["kline"]
    fund_src = f.get("_data_source", "unknown")
    sent_src = "akshare" if not s.get("_mock") else "mock"
    k_src = k.get("_data_source", "mock")

    snapshot = {
        "kind": kind,
        "fundamental": _safe_dict(f),
        "sentiment": _safe_dict(s),
        "kline_summary": _kline_summary(k),
    }

    lines = [
        f"# {name_display} 分析报告",
        "",
        f"- **场景** : {scenario}",
        f"- **时间窗口** : {window}",
        f"- **分析日期** : {today}",
        f"- **主理人** : 多智能体投研系统",
        f"- **标的类型** : {'ETF（场内基金）' if kind == 'etf' else '个股'}",
        "",
        f"> **数据源声明** : 基本面 `{fund_src}` / 资金面 `{sent_src}` / K线 `{k_src}`",
        ("> ⚠️ 以下 K线为 mock 兜底，不构成投资依据" if k.get("_is_mock") else ""),
        "",
        "---",
        "",
        "## 一、数据快照",
        "",
        "```json",
        json.dumps(snapshot, ensure_ascii=False, indent=2),
        "```",
        "",
        "## 二、L2 分析（待 LLM 填充）",
        "",
        "### 技术面（待填）",
        "- 趋势判断：",
        "- 均线状态：",
        "- 健康度评分（0-10）：",
        "- 关键支撑/压力：",
        "",
        "### 基本面（待填）" + (" (ETF 模式)" if kind == "etf" else ""),
    ]

    if kind == "etf":
        lines += [
            "- 跟踪指数估值：",
            "- 折溢价方向：",
            "- 跟踪误差：",
            "- 综合结论（适合买入/中性/适合卖出）：",
        ]
    else:
        lines += [
            "- 估值方法：",
            "- 内在价值区间：",
            "- 偏离度：",
            "- 财务健康度：",
        ]

    lines += [
        "",
        "### 消息面（待填）",
        "- 情绪评分（-10 ~ +10）：",
        "- 关键催化：",
        "- 关键利空：",
        "",
        "## 三、数据共识摘要（待 LLM 填）",
        "",
        "```",
        "## 数据共识摘要",
        f"- 技术面：[ ] 分，趋势：[ ]",
        f"- 基本面：[ ]（ETF 模式用「适合买入/中性/适合卖出」）",
        f"- 消息面：[ ] 分，[ ]",
        f"- 共识度：[ ]",
        "```",
        "",
        "## 四、多空辩论（待 LLM 填）",
        "",
        "### 多头立论",
        "",
        "### 空头反驳",
        "",
        "### 研究主管裁决",
        "- 操作建议：[BUY / SELL / HOLD]",
        "- 信心度：[0-100%]",
        "- 关键反转条件：",
        "",
        "## 五、L4 交易员计划（待 LLM 填）",
        "",
        "```",
        "## 交易执行计划",
        "- 操作方向：[ ]",
        "- 入场价区间：[ ]",
        "- 目标价：[ ]",
        "- 止损价：[ ]",
        "- 风险回报比：1 : [ ]",
        "- 建议仓位：[ ]",
        "- 状态：[ ]",
        "```",
        "",
        "## 六、链路日志",
        "",
        f"- L2 技术分析 : ✓ (data src: {k_src})",
        f"- L2 基本面分析 : ✓ (data src: {fund_src})",
        f"- L2 消息面分析 : ✓ (data src: {sent_src})",
        "- L3 辩论裁判 : ⏳ 待 LLM",
        "- L4 交易员 : ⏳ 待 LLM",
        "",
        "---",
        "",
        "## 下一步",
        "",
        "1. 复制上方「数据快照」JSON 到任一 LLM（ChatGPT / Claude / DeepSeek）",
        "2. 把 `agents/l1_director/director.md` 喂给 LLM，让它按调度协议跑完 L2/L3/L4",
        "3. 把 LLM 输出粘回本报告对应章节",
        "4. 或运行 `python run.py --llm <provider>` 接 API 全自动（需配置 token）",
        "",
    ]
    return "\n".join(lines)


def _safe_dict(d: dict) -> dict:
    if "_error" in d:
        return {"_error": d["_error"]}
    out = {}
    for k, v in d.items():
        if k.startswith("_") and k not in ("_mock", "_data_source"):
            continue
        if d.get("_mock") and not k.startswith("_") and v is not None:
            if isinstance(v, (int, float, str)):
                out[k] = f"[MOCK 兜底] {v}"
            else:
                out[k] = v
        else:
            out[k] = v
    return out


def _kline_summary(k: dict) -> dict:
    if "close" not in k:
        return {"_error": k.get("_error", "no data")}
    closes = k["close"]
    return {
        "days": len(closes),
        "latest_close": round(closes[-1], 4),
        "ma5": round(k.get("ma5", [0])[-1], 4),
        "ma20": round(k.get("ma20", [0])[-1], 4),
        "high_60d": round(max(closes), 4),
        "low_60d": round(min(closes), 4),
    }


def main():
    parser = argparse.ArgumentParser(
        description="多智能体投研系统 - 入口",
        usage="python run.py <代码> [场景] [时间窗口]",
    )
    parser.add_argument("code", help="股票或 ETF 代码，如 600519 / 159272 / 510300")
    parser.add_argument("scenario", nargs="?", default="中线", help="短线 / 中线 / 长线")
    parser.add_argument("window", nargs="?", default="3个月", help="时间窗口，如 3个月 / 1周 / 12个月")
    args = parser.parse_args()

    code = args.code.strip()
    scenario = args.scenario.strip()
    window = args.window.strip()
    kind = detect_kind(code)

    # L4 session 熔断：当日同 code+scenario 已分析 >= 2 次则拒绝
    allowed, count, names = check_session_limit(code, scenario)
    if not allowed:
        print(f"\n[多智能体投研系统] {code}  {scenario}  {window}  ({kind})")
        print()
        print("=" * 60)
        print(f"  ⛔ 触发 L4 session 熔断（铁律：当日已分析 >= {SESSION_HARD_LIMIT} 次）")
        print(f"  当日 {code} {scenario} 已有 {count} 份报告：")
        for n in names:
            print(f"    - {n}")
        print("  避免重复决策导致情绪化加仓，本次拒绝生成新报告。")
        print("  如确需覆盖：手动删除 reports/ 下当日对应文件后重跑。")
        print("=" * 60)
        print()
        sys.exit(2)
    if count == 1:
        print(f"\n[多智能体投研系统] {code}  {scenario}  {window}  ({kind})")
        print()
        print(f"  ⚠️  今日 {code} {scenario} 已分析 1 次，本次为第 2 次。")
        print(f"      （L4 硬上限 {SESSION_HARD_LIMIT} 次，达到后下次拒绝）")
        print()

    print(f"\n[多智能体投研系统] {code}  {scenario}  {window}  ({kind})")
    print()

    if kind == "etf":
        data = render_etf_data(code, scenario, window)
    else:
        data = render_stock_data(code, scenario, window)

    print_summary(code, kind, data)

    print(f"  [4/4] 写报告 ...", end=" ", flush=True)
    report = build_report(code, scenario, window, data)
    today = dt.date.today().isoformat()
    report_dir = ROOT / "reports"
    report_dir.mkdir(exist_ok=True)
    # 同 today-code-scenario 多次跑时,自动加序号后缀
    base = f"{today}-{code}-{scenario}"
    existing = _scan_today_reports(code, scenario)
    if existing:
        nums = []
        for p in existing:
            tail = p.stem[len(base):]  # "" 或 "-2" 或 "-filled"
            tail = tail.lstrip("-")
            try:
                nums.append(int(tail))
            except ValueError:
                pass
        next_n = (max(nums) if nums else 0) + 1
        fname = f"{base}-{next_n}.md"
    else:
        fname = f"{base}.md"
    fpath = report_dir / fname
    fpath.write_text(report, encoding="utf-8")
    print(f"OK -> {fpath.relative_to(ROOT)}")
    print()
    print("=" * 60)
    print(f"报告已保存: {fpath}")
    print("=" * 60)
    print()
    print("下一步：")
    print("  1. 打开上面的报告，复制「数据快照」JSON")
    print("  2. 把 agents/l1_director/director.md 喂给 LLM")
    print("  3. 让 LLM 按调度协议跑完 L2/L3/L4，输出粘回报告")
    print()


if __name__ == "__main__":
    main()

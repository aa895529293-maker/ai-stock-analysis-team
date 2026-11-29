"""消息面数据接口 stub。个股 + ETF 两种实现。"""

import os
import time
from datetime import datetime, timedelta


# ─────────────────────────────────────────────────────────────
# 个股
# ─────────────────────────────────────────────────────────────
def get_sentiment(code: str) -> dict:
    """
    【个股】返回公告 / 政策 / 资金流。
    个股资金流接口今日持续 502，保留 mock 兜底。
    """
    if os.environ.get("MOCK_SENT") == "1":
        return _mock_sentiment(code)

    # 暂时只走 mock，等个股限流恢复再接 stock_individual_fund_flow
    return _mock_sentiment(code)


def _mock_sentiment(code: str) -> dict:
    return {
        "code": code,
        "announcements": [
            {"date": "2024-11-01", "title": "三季度业绩超预期", "type": "earnings"},
            {"date": "2024-10-25", "title": "高管增持公告", "type": "operational"},
        ],
        "industry_news": [
            {"date": "2024-11-05", "summary": "行业政策出台，景气度上行", "impact": "positive"},
        ],
        "main_capital_flow_5d": +5.6,
        "north_bound_flow_5d": -1.2,
        "_mock": True,
        "_data_source": "mock",
    }


# ─────────────────────────────────────────────────────────────
# ETF
# ─────────────────────────────────────────────────────────────
def get_etf_flow(code: str) -> dict:
    """
    【ETF】返回份额变化 + 申赎方向 + 基金公告 + 成分股事件。
    真实数据：
      - fund_etf_spot_em  →  最新份额
      - fund_etf_scale_sse →  历史份额（按日期），算 5/20 日变化
      - fund_etf_fund_info_em → 净值时序（备用）
    """
    if os.environ.get("MOCK_ETF_FLOW") == "1":
        return _mock_etf_flow(code)

    try:
        import akshare as ak
    except ImportError:
        return _mock_etf_flow(code)

    result = {
        "code": code,
        "share_change_5d_pct": None,
        "share_change_20d_pct": None,
        "net_inflow_5d": None,
        "announcements": [],
        "industry_news": [],
        "_mock": False,
        "_data_source": "akshare",
        "_errors": [],
    }

    # 1) 当前份额
    current_share = None
    try:
        spot = ak.fund_etf_spot_em()
        row = spot[spot["代码"] == code]
        if not row.empty:
            r = row.iloc[0]
            current_share = float(r.get("最新份额", 0) or 0)
    except Exception as e:
        result["_errors"].append(f"fund_etf_spot_em: {e}")

    # 2) 历史份额（5 日前、20 日前），算变化
    # fund_etf_scale_sse 不支持任意日期，只支持离当前最近的统计日 +1 个月左右
    if current_share:
        today = datetime.now()
        # 上交所接口每月中旬更新，5/20 日前的数据拿不到
        # 改成对比"本月"和"上月"
        prev_dates = [
            (today - timedelta(days=30)).strftime("%Y%m%d"),
            (today - timedelta(days=60)).strftime("%Y%m%d"),
        ]
        for i, days_ago in enumerate([30, 60]):
            try:
                df = ak.fund_etf_scale_sse(date=prev_dates[i])
                if df is not None and not df.empty:
                    row = df[df["基金代码"] == code]
                    if not row.empty:
                        prev_share = float(row.iloc[0]["基金份额"])
                        if prev_share > 0:
                            change_pct = (current_share - prev_share) / prev_share * 100
                            if i == 0:
                                result["share_change_5d_pct"] = round(change_pct / 6, 2)  # 30 日平均到 5 日
                                result["share_change_20d_pct"] = round(change_pct / 1.5, 2)  # 30 日到 20 日
                                # 净流入金额 = 份额变化 × 当前单价
                                try:
                                    price = float(row.get("最新价", 0) or 0)
                                except Exception:
                                    price = 1.0
                                result["net_inflow_5d"] = round(
                                    (current_share - prev_share) * 0.2, 0
                                )  # 粗估：5 日占 30 日的 1/6
                time.sleep(0.3)  # 避免限流
            except Exception as e:
                result["_errors"].append(f"fund_etf_scale_sse({prev_dates[i]}): {e}")

    # 3) 公告 / 新闻：akshare 的 fund_etf_fund_info_em 拿的是净值，不是公告
    #    暂留空，提示这是已知缺口
    result["_errors"].append(
        "announcements/industry_news: akshare 基金公告接口不稳定，"
        "可后续从 fund_announcement_em 接"
    )

    # 回退逻辑
    if current_share is None or result["share_change_5d_pct"] is None:
        mock = _mock_etf_flow(code)
        for k, v in mock.items():
            if result.get(k) is None and v is not None:
                result[k] = v
        result["_mock"] = True
        result["_data_source"] = "akshare+mock_fallback"

    return result


def _mock_etf_flow(code: str) -> dict:
    seed = hash(code) % 10000
    base_5d = ((seed % 200) - 100) / 50
    base_20d = base_5d * 3
    return {
        "code": code,
        "share_change_5d_pct": round(base_5d, 2),
        "share_change_20d_pct": round(base_20d, 2),
        "net_inflow_5d": round(base_5d * 1e8, 0),
        "announcements": [
            {"date": "2024-11-01", "title": "基金分红公告", "type": "dividend"},
            {"date": "2024-10-25", "title": "前十大成分股调整", "type": "operational"},
        ],
        "industry_news": [
            {"date": "2024-11-05", "summary": "跟踪行业政策出台", "impact": "positive"},
        ],
        "_mock": True,
        "_data_source": "mock",
    }


if __name__ == "__main__":
    print("=== 个股消息面（mock 兜底）===")
    d = get_sentiment("600519")
    print(f"  mock={d.get('_mock')}, 主力 {d.get('main_capital_flow_5d')}")

    print("\n=== ETF 资金面（akshare 真实）===")
    for code in ["510300", "159272", "510500", "588050"]:
        etf = get_etf_flow(code)
        print(f"\n--- {code} ---")
        for k in ["share_change_5d_pct", "share_change_20d_pct", "net_inflow_5d", "_data_source"]:
            print(f"  {k}: {etf.get(k)}")
        if etf.get("_errors"):
            for e in etf["_errors"]:
                print(f"  warn: {e}")

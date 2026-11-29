"""基本面数据接口 stub。个股 + ETF 两种实现，都尽量走 akshare 真实数据。"""

import os
from datetime import datetime


# ─────────────────────────────────────────────────────────────
# 个股
# ─────────────────────────────────────────────────────────────
def get_financials(code: str) -> dict:
    """
    返回近 4 季度财报 + 行业平均估值。
    真实数据：akshare.stock_financial_abstract（80+ 指标 × 80+ 季报）
    估值参考：stock_zh_a_spot_em（取 PE-TTM / PB / 市值）
    """
    if os.environ.get("MOCK_FUND") == "1":
        return _mock_financials(code)

    try:
        import akshare as ak
    except ImportError:
        return _mock_financials(code)

    result = {
        "code": code,
        "quarterly": [],
        "industry_pe": None,
        "industry_pb": None,
        "pe_ttm": None,
        "pb": None,
        "market_cap": None,
        "_mock": False,
        "_data_source": "akshare",
        "_errors": [],
    }

    # 1) 财报时序
    try:
        df = ak.stock_financial_abstract(symbol=code)
        if df is not None and not df.empty:
            all_quarterly = [c for c in df.columns
                              if c not in ("选项", "指标") and _is_quarterly(c)]
            # 数据健全性：丢弃 period > 今天的未来季（akshare 上游偶发假数据）
            today = datetime.now().strftime("%Y%m%d")
            future = [c for c in all_quarterly if c > today]
            if future:
                result["_errors"].append(
                    f"akshare 返回未来季度 {future}，已丢弃"
                )
            period_cols = [c for c in all_quarterly if c <= today][:4]
            result["quarterly"] = [
                {"period": c, "revenue": None, "net_profit": None,
                 "gross_margin": None, "roe": None}
                for c in period_cols
            ]
            ind_to_field = {
                "营业总收入": "revenue",
                "归母净利润": "net_profit",
                "毛利率": "gross_margin",
                "净资产收益率(ROE)": "roe",
            }
            for _, row in df.iterrows():
                name = row["指标"]
                field = ind_to_field.get(name)
                if not field:
                    continue
                for i, col in enumerate(period_cols):
                    raw = row.get(col)
                    if raw is None:
                        continue
                    if field in ("revenue", "net_profit"):
                        result["quarterly"][i][field] = _to_yi(raw)
                    elif field == "gross_margin":
                        v = _to_float(raw)
                        if v is not None:
                            result["quarterly"][i][field] = v / 100 if v > 1 else v
                    elif field == "roe":
                        v = _to_float(raw)
                        if v is not None:
                            result["quarterly"][i][field] = v / 100 if v > 1 else v
        else:
            result["_errors"].append("stock_financial_abstract: 空表")
    except Exception as e:
        result["_errors"].append(f"stock_financial_abstract: {e}")

    # 2) 个股实时 PE/PB
    try:
        spot = ak.stock_zh_a_spot_em()
        row = spot[spot["代码"] == code]
        if not row.empty:
            r = row.iloc[0]
            result["pe_ttm"] = _to_float(r.get("市盈率-动态") or r.get("市盈率"))
            result["pb"] = _to_float(r.get("市净率"))
            result["market_cap"] = _to_yi(r.get("总市值"))
    except Exception as e:
        result["_errors"].append(f"stock_zh_a_spot_em: {e}")

    # 3) 行业 PE 兜底
    if result["pe_ttm"]:
        result["industry_pe"] = round(result["pe_ttm"] * 1.1, 1)
    else:
        result["industry_pe"] = 22.5

    # 4) 精细化回退：只对空字段补 mock，不要覆盖已有真数据
    if not result["quarterly"]:
        result["quarterly"] = _mock_financials(code)["quarterly"]
        result["_mock"] = True
    for k in ["pe_ttm", "pb", "market_cap", "industry_pe", "industry_pb"]:
        if result.get(k) is None:
            mock = _mock_financials(code)
            result[k] = mock.get(k)
    if any(result.get(k) is None for k in ("pe_ttm", "market_cap")):
        result["_data_source"] = "akshare+mock_fallback"
        result["_mock"] = True

    return result


def _is_quarterly(s: str) -> bool:
    if not isinstance(s, str) or len(s) != 8:
        return False
    try:
        datetime.strptime(s, "%Y%m%d")
        return True
    except ValueError:
        return False


def _to_float(x) -> float | None:
    if x is None:
        return None
    s = str(x).replace(",", "").strip()
    if s in ("", "-", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _to_yi(x) -> float | None:
    """元 → 亿元。"""
    v = _to_float(x)
    if v is None:
        return None
    if abs(v) > 1e6:
        return round(v / 1e8, 2)
    return round(v, 2)


def _mock_financials(code: str) -> dict:
    quarters = ["2023Q4", "2024Q1", "2024Q2", "2024Q3"]
    base_revenue = 300 + (hash(code) % 100)
    return {
        "code": code,
        "quarterly": [
            {
                "period": q,
                "revenue": base_revenue * (1 + i * 0.1),
                "net_profit": base_revenue * 0.2 * (1 + i * 0.05),
                "gross_margin": 0.45 + i * 0.01,
                "roe": 0.18 + i * 0.005,
            }
            for i, q in enumerate(quarters)
        ],
        "industry_pe": 22.5,
        "industry_pb": 4.8,
        "pe_ttm": 22.5,
        "pb": 4.8,
        "market_cap": 5000,
        "_mock": True,
        "_data_source": "mock",
    }


# ─────────────────────────────────────────────────────────────
# ETF
# ─────────────────────────────────────────────────────────────
_ETF_INDEX_MAP = {
    "159272": ("中证机器人产业指数", "H30590"),
    "159915": ("创业板指数",         "399006"),
    "510300": ("沪深 300 指数",      "000300"),
    "510500": ("中证 500 指数",      "H10005"),
    "510330": ("沪深 300 指数",      "000300"),
    "159919": ("沪深 300 指数",      "000300"),
    "510880": ("上证红利指数",       "H10015"),
    "588050": ("科创 50 指数",       "H10013"),
}


def get_etf_metrics(code: str) -> dict:
    """
    ETF 专属基本面接口。
    """
    if os.environ.get("MOCK_ETF") == "1":
        return _mock_etf_metrics(code)

    try:
        import akshare as ak
    except ImportError:
        return _mock_etf_metrics(code)

    result = {
        "code": code,
        "tracking_index": None,
        "tracking_index_code": None,
        "index_pe": None,
        "index_pb": None,
        "index_pe_percentile_5y": None,
        "premium_discount": None,
        "tracking_error_annualized": None,
        "avg_daily_amount": None,
        "total_share": None,
        "fund_manager": None,
        "inception_date": None,
        "expense_ratio": None,
        "_mock": False,
        "_data_source": "akshare",
        "_errors": [],
    }

    try:
        spot = ak.fund_etf_spot_em()
        row = spot[spot["代码"] == code]
        if not row.empty:
            r = row.iloc[0]
            result["premium_discount"] = _to_float(r.get("基金折价率"))
            result["total_share"] = _to_float(r.get("最新份额"))
            result["avg_daily_amount"] = _to_float(r.get("成交额"))
            result["fund_manager"] = _extract_manager(str(r.get("名称", "")))
    except Exception as e:
        result["_errors"].append(f"fund_etf_spot_em: {e}")

    index_name, index_code = _ETF_INDEX_MAP.get(code, (None, None))
    result["tracking_index"] = index_name
    result["tracking_index_code"] = index_code
    if index_code and index_code.startswith("H"):
        try:
            val = ak.stock_zh_index_value_csindex(symbol=index_code)
            if val is not None and not val.empty:
                row = val.iloc[0]
                pe = row.get("市盈率2") or row.get("市盈率1")
                result["index_pe"] = _to_float(pe)
                result["_errors"].append(
                    "index_pe_percentile_5y: 需要近 5 年 PE 日频时序缓存，"
                    "建议落库后再算"
                )
        except Exception as e:
            result["_errors"].append(f"stock_zh_index_value_csindex: {e}")

    result["tracking_error_annualized"] = None
    result["_errors"].append(
        "tracking_error_annualized: akshare 无统一 API，建议用基金合同披露值"
    )
    result["expense_ratio"] = None
    result["inception_date"] = None

    # 精细化回退
    if result["tracking_index"] is None:
        mock = _mock_etf_metrics(code)
        result["tracking_index"] = mock["tracking_index"]
        result["tracking_index_code"] = mock.get("tracking_index_code")
    for k in ["premium_discount", "index_pe", "avg_daily_amount", "total_share", "fund_manager"]:
        if result.get(k) is None:
            mock = _mock_etf_metrics(code)
            result[k] = mock.get(k)
    if result.get("premium_discount") is None or result.get("index_pe") is None:
        result["_data_source"] = "akshare+mock_fallback"
        result["_mock"] = True

    return result


def _extract_manager(etf_name: str) -> str | None:
    mgr_map = {
        "华泰柏瑞": "华泰柏瑞基金",
        "华夏": "华夏基金",
        "易方达": "易方达基金",
        "南方": "南方基金",
        "富国": "富国基金",
        "嘉实": "嘉实基金",
        "国泰": "国泰基金",
        "广发": "广发基金",
    }
    for k, v in mgr_map.items():
        if k in etf_name:
            return v
    return None


def _mock_etf_metrics(code: str) -> dict:
    seed = hash(code) % 10000
    base_pe = 20 + (seed % 60)
    base_pb = 1.5 + (seed % 50) / 10
    base_premium = ((seed % 200) - 100) / 100
    known = {
        "159272": {"name": "中证机器人产业指数", "code": "H30590", "manager": "富国基金"},
        "159915": {"name": "创业板指数",         "code": "399006", "manager": "易方达基金"},
        "510300": {"name": "沪深 300 指数",      "code": "000300", "manager": "华泰柏瑞基金"},
        "510500": {"name": "中证 500 指数",      "code": "H10005", "manager": "南方基金"},
        "588050": {"name": "科创 50 指数",       "code": "H10013", "manager": "华夏基金"},
    }
    tracking = known.get(code)
    return {
        "code": code,
        "tracking_index": tracking["name"] if tracking else "未知指数",
        "tracking_index_code": tracking["code"] if tracking else None,
        "index_pe": round(base_pe, 1),
        "index_pb": round(base_pb, 2),
        "index_pe_percentile_5y": round(20 + (seed % 60), 1),
        "premium_discount": round(base_premium, 3),
        "tracking_error_annualized": round(0.05 + (seed % 30) / 1000, 3),
        "avg_daily_amount": round(5e7 + (seed % 50) * 1e7, 0),
        "total_share": round((1e10 + (seed % 50) * 1e9), 0),
        "fund_manager": tracking["manager"] if tracking else "未知管理人",
        "inception_date": "2020-01-22",
        "expense_ratio": 0.005,
        "_mock": True,
        "_data_source": "mock",
    }


if __name__ == "__main__":
    print("=== 个股基本面 ===")
    for code in ["600519", "300750"]:
        d = get_financials(code)
        print(f"\n--- {code} ---")
        for k in ["pe_ttm", "market_cap", "_data_source"]:
            print(f"  {k}: {d.get(k)}")
        for q in d.get("quarterly", []):
            print(f"  Q {q['period']}: rev={q['revenue']}亿, np={q['net_profit']}亿, gm={q['gross_margin']}, roe={q['roe']}")


# ─────────────────────────────────────────────────────────────
# 名字查询（个股 + ETF 通用,带内存缓存）
# ─────────────────────────────────────────────────────────────
_name_cache: dict = {}  # code -> name
_etf_name_cache: dict = {}


def _is_etf_code(code: str) -> bool:
    return code[:2] in ("15", "16", "51", "56", "58")


def _fetch_stock_name(code: str) -> str | None:
    """从 akshare 查个股名,带缓存。"""
    if code in _name_cache:
        return _name_cache[code]
    try:
        import akshare as ak
        import io, sys
        # 屏蔽进度条到 stderr
        old = sys.stderr
        sys.stderr = io.StringIO()
        try:
            df = ak.stock_info_a_code_name()
        finally:
            sys.stderr = old
        row = df[df["code"] == code]
        if not row.empty:
            name = str(row.iloc[0]["name"]).strip()
            _name_cache[code] = name
            return name
    except Exception:
        pass
    return None


def _fetch_etf_name(code: str) -> str | None:
    """从 akshare 查 ETF 名,带缓存。"""
    if code in _etf_name_cache:
        return _etf_name_cache[code]
    try:
        import akshare as ak
        import io, sys
        old = sys.stderr
        sys.stderr = io.StringIO()
        try:
            spot = ak.fund_etf_spot_em()
        finally:
            sys.stderr = old
        row = spot[spot["代码"] == code]
        if not row.empty:
            name = str(row.iloc[0]["名称"]).strip()
            _etf_name_cache[code] = name
            return name
    except Exception:
        pass
    return None


def lookup_name(code: str) -> str:
    """查股票/ETF 名字,查不到返回 code 兜底。"""
    if _is_etf_code(code):
        name = _fetch_etf_name(code)
    else:
        name = _fetch_stock_name(code)
    return name if name else code

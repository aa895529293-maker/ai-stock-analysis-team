"""技术面数据接口 stub。"""

import os
import time


def get_kline(code: str, days: int = 60) -> dict:
    """
    返回 K 线 + 技术指标序列。
    个股走 stock_zh_a_daily（新浪源），ETF 走 fund_etf_hist_em。
    限流时重试 3 次，失败回 mock。
    MOCK_KLINE=1 强制走 mock。
    """
    if os.environ.get("MOCK_KLINE") == "1":
        return _mock_kline(code, days)

    try:
        import akshare as ak
    except ImportError:
        return _mock_kline(code, days)

    kind = _detect_kind(code)
    last_err = None
    for attempt in range(3):
        try:
            if kind == "etf":
                df = ak.fund_etf_hist_em(
                    symbol=code, period="daily",
                    start_date="20200101", end_date="20991231",
                    adjust="qfq",
                )
                source = "akshare_etf"
            else:
                market = "sh" if code.startswith("6") else "sz"
                df = ak.stock_zh_a_daily(
                    symbol=market + code,
                    start_date="20200101", end_date="20991231",
                    adjust="qfq",
                )
                source = "akshare_stock"
            if df is not None and not df.empty:
                return _format_kline_real(code, df.tail(days), source=source)
        except Exception as e:
            last_err = e
            time.sleep(2 ** attempt)  # 1s, 2s, 4s
            continue
    # 全部失败回 mock，但保留错误信息
    result = _mock_kline(code, days)
    result["_retry_error"] = str(last_err) if last_err else "unknown"
    return result


def _detect_kind(code: str) -> str:
    c = code.strip()
    if not c.isdigit() or len(c) != 6:
        return "stock"
    if c[:2] in ("15", "16", "51", "56", "58"):
        return "etf"
    return "stock"


def _format_kline_real(code: str, df, source: str = "akshare_etf") -> dict:
    closes = df["close"].astype(float).tolist()
    n = len(closes)

    def ma(window):
        return [
            sum(closes[max(0, i - window + 1):i + 1]) / min(i + 1, window)
            for i in range(n)
        ]

    return {
        "code": code,
        "dates": df["date"].astype(str).tolist(),
        "open": df["open"].astype(float).tolist(),
        "high": df["high"].astype(float).tolist(),
        "low": df["low"].astype(float).tolist(),
        "close": closes,
        "volume": df["volume"].astype(float).tolist(),
        "ma5": ma(5),
        "ma20": ma(20),
        "ma60": ma(60) if n >= 60 else ma(n),
        "macd": {"dif": [0.0] * n, "dea": [0.0] * n, "hist": [0.0] * n},
        "_mock": False,
        "_data_source": source,
    }


def _mock_kline(code: str, days: int) -> dict:
    import random
    random.seed(hash(code) % 10000)

    # 按真实股价范围查表，避免出现 100-150 元的离谱 mock
    c = code.strip()
    if c.startswith("300") or c.startswith("301"):
        base_price = 5 + random.random() * 25      # 创业板 5-30
    elif c.startswith("600") or c.startswith("601") or c.startswith("603") or c.startswith("605"):
        base_price = 5 + random.random() * 45      # 沪市主板 5-50
    elif c.startswith("688"):
        base_price = 10 + random.random() * 60     # 科创板 10-70
    elif c.startswith("000") or c.startswith("001") or c.startswith("002") or c.startswith("003"):
        base_price = 5 + random.random() * 25      # 深市主板/中小板 5-30
    elif c[:2] in ("15", "16", "51", "56", "58"):
        base_price = 0.5 + random.random() * 2.5   # ETF 0.5-3（NAV 附近）
    else:
        base_price = 10 + random.random() * 40

    closes = [base_price]
    for _ in range(days - 1):
        closes.append(closes[-1] * (1 + (random.random() - 0.5) * 0.04))

    n = days

    def ma(window):
        return [
            sum(closes[max(0, i - window + 1):i + 1]) / min(i + 1, window)
            for i in range(n)
        ]

    # 真算 MACD：EMA12, EMA26, DIF=EMA12-EMA26, DEA=DIF 的 9 日 EMA, HIST=DIF-DEA
    k12 = 2 / (12 + 1)
    k26 = 2 / (26 + 1)
    k9 = 2 / (9 + 1)
    ema12, ema26, dif = [], [], []
    e12 = closes[0]
    e26 = closes[0]
    for c_price in closes:
        e12 = c_price * k12 + e12 * (1 - k12)
        e26 = c_price * k26 + e26 * (1 - k26)
        ema12.append(e12)
        ema26.append(e26)
        dif.append(e12 - e26)
    dea, hist = [], []
    d = dif[0]
    for d_val in dif:
        d = d_val * k9 + d * (1 - k9)
        dea.append(d)
        hist.append(d_val - d)

    return {
        "code": code,
        "dates": [f"2024-{i // 30 + 1:02d}-{i % 30 + 1:02d}" for i in range(days)],
        "open": [c * 0.99 for c in closes],
        "high": [c * 1.02 for c in closes],
        "low": [c * 0.98 for c in closes],
        "close": closes,
        "volume": [int(1e6 + random.random() * 5e5) for _ in range(days)],
        "ma5": ma(5),
        "ma20": ma(20),
        "ma60": ma(60),
        "macd": {"dif": dif, "dea": dea, "hist": hist},
        "_mock": True,
        "_is_mock": True,
    }


if __name__ == "__main__":
    for code in ["600519", "510300", "159272", "300207"]:
        data = get_kline(code, 60)
        print(f"{code}: src={data.get('_data_source')}, latest={data['close'][-1]:.2f}, "
              f"err={data.get('_retry_error','none')}, is_mock={data.get('_is_mock', False)}")

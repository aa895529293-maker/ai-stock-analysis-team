# 数据适配器（Data Adapters）

每个 L2 分析师对应一个数据源 stub。**当前版本全部返回 mock 数据**，方便跑通链路。后续替换为真实接口时，**只需替换函数体，函数签名保持不变**，不影响 agent prompt。

## 接口约定

### 个股 / ETF 分流

- 个股：调用 `get_financials` + `get_sentiment` + `get_kline`
- ETF：调用 `get_etf_metrics` + `get_etf_flow` + `get_kline`（K 线通用）

主理人根据代码前缀（`15`/`16`/`51`/`56`/`58`）自动判断走 ETF 链路，调用方无需在 prompt 里 if-else。

### technical.py
```python
def get_kline(code: str, days: int = 60) -> dict:
    """
    返回 K 线 + 技术指标序列（个股 / ETF 通用）。
    返回格式：
    {
        "code": "600519",
        "dates": ["2024-01-01", ...],
        "open": [..], "high": [..], "low": [..], "close": [..],
        "volume": [..],
        "ma5": [..], "ma20": [..], "ma60": [..],
        "macd": {"dif": [..], "dea": [..], "hist": [..]}
    }
    """
    pass
```

### fundamental.py
```python
def get_financials(code: str) -> dict:
    """
    【个股】返回近 4 季度财报 + 行业平均估值。
    返回格式：
    {
        "code": "600519",
        "quarterly": [
            {"period": "2024Q1", "revenue": .., "net_profit": .., "gross_margin": .., "roe": ..},
            ...
        ],
        "industry_pe": 25.3,
        "industry_pb": 5.1
    }
    """
    pass

def get_etf_metrics(code: str) -> dict:
    """
    【ETF】返回跟踪指数估值 + 折溢价 + 跟踪误差 + 流动性。
    与 get_financials 互斥，由主理人按代码前缀自动路由。
    返回格式：
    {
        "code": "159272",
        "tracking_index": "国证半导体芯片指数",     # 不可识别时为 None
        "tracking_index_code": "980017",
        "index_pe": 58.3,                           # 跟踪指数 PE-TTM
        "index_pb": 5.2,                            # 跟踪指数 PB
        "index_pe_percentile_5y": 45.0,             # PE 近 5 年分位（%）
        "premium_discount": -0.15,                  # 折溢价率（%），负=折价对买方有利
        "tracking_error_annualized": 0.08,          # 跟踪误差年化（%），合同要求 ≤ 0.5%
        "avg_daily_amount": 8.5e8,                  # 近 20 日均成交额（元）
        "total_share": 1.2e10,                      # 基金份额
        "fund_manager": "华夏基金",
        "inception_date": "2020-01-22",
        "expense_ratio": 0.005
    }
    """
    pass
```

### sentiment.py
```python
def get_sentiment(code: str) -> dict:
    """
    【个股】返回公告 / 政策 / 资金流。
    返回格式：
    {
        "code": "600519",
        "announcements": [{"date": "..", "title": "..", "type": "policy|earnings|operational"}],
        "industry_news": [{"date": "..", "summary": "..", "impact": "positive|negative|neutral"}],
        "main_capital_flow_5d": +12.5,  # 亿元
        "north_bound_flow_5d": -3.2
    }
    """
    pass

def get_etf_flow(code: str) -> dict:
    """
    【ETF】返回份额变化 + 申赎方向 + 基金公告 + 成分股事件。
    与 get_sentiment 互斥。
    返回格式：
    {
        "code": "159272",
        "share_change_5d_pct": +0.8,         # 近 5 日份额变化 %（+ = 净申购）
        "share_change_20d_pct": +2.3,        # 近 20 日份额变化 %
        "net_inflow_5d": +1.2e8,             # 近 5 日净流入金额（元）
        "announcements": [{"date": "..", "title": "..", "type": "dividend|operational|policy"}],
        "industry_news": [{"date": "..", "summary": "..", "impact": "positive|negative|neutral"}]
    }
    """
    pass
```

## 后续替换方案

### 个股接口
- **akshare（免费）**：`ak.stock_zh_a_hist()` 拿 K 线，`ak.stock_financial_report_sina()` 拿财报
- **Tushare（付费）**：`ts.pro_bar()` + `ts.income()`，数据质量更稳
- **东方财富接口**（免费但有反爬）：适合做资金流

### ETF 接口
- **akshare**：
  - 跟踪指数 + 估值：`ak.stock_zh_index_spot_em()` 拿实时指数 PE/PB
  - 5 年分位：本地缓存近 5 年日频指数估值序列
  - 折溢价 / 跟踪误差 / 规模：`ak.fund_etf_fund_info_em()`
  - 基金公告：`ak.fund_announcement_em()`
- **Tushare ETF 专用接口**（需 5000 积分以上）：`ts.fund_basic()` + `ts.fund_daily()`
- **集思录 / 雪球 ETF 频道**（免费但有反爬）：折溢价实时数据质量更好

## 调度分流对照

| 维度 | 个股链路 | ETF 链路 |
|---|---|---|
| K 线 | `get_kline` | `get_kline`（共用） |
| 基本面 | `get_financials` | `get_etf_metrics` |
| 资金面 | `get_sentiment` | `get_etf_flow` |
| 估值锚 | PE / PB / DCF | 指数 PE 分位 + 折溢价 |
| 资金锚 | 主力 + 北向 | 份额变化 |

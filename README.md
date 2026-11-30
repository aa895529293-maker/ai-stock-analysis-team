# 多智能体投研系统（6 人团 · 第一阶段）

> 多 agent 协作的 A 股分析系统。**第一阶段只跑最小可行版本**：1 主理人 + 3 分析师 + 1 辩论裁判 + 1 交易员 = 6 个 agent。

## 项目结构

```
ai股票/
├── agents/                           # 各 agent 的 system prompt
│   ├── l1_director/
│   │   └── director.md               # 主理人（信息中枢）
│   ├── l2_analysts/
│   │   ├── technical/technical.md    # 技术分析师
│   │   ├── fundamental/fundamental.md# 基本面分析师
│   │   └── sentiment/sentiment.md    # 消息面分析师（新闻+政策+资金流）
│   ├── l3_debate/
│   │   └── debate_judge.md           # 辩论裁判（多头+空头+主管内部三方）
│   └── l4_trader/
│       └── trader.md                 # 交易员（1:1.5 风险回报硬规则）
├── data_adapters/                    # 数据接口 stub
│   ├── technical.py                  # K线+技术指标（mock）
│   ├── fundamental.py                # 财报+估值（mock）
│   ├── sentiment.py                  # 公告+政策+资金流（mock）
│   └── README.md                     # 接口约定 + 后续替换方案
├── examples/
│   ├── report_template.md            # 最终报告模板
│   └── demo_run.md                   # 手工跑通的全链路 demo
├── reports/                          # 实际生成的报告（按日期+股票+场景命名）
├── web.py                            # Web UI 后端（Flask，端口 5000）
├── templates/index.html              # Web UI 页面
└── static/                           # 静态资源（app.js / style.css）
```

## 怎么用

### 推荐：Web UI（浏览器交互）
```powershell
pip install flask              # 一次性
python web.py                  # 启动
# 浏览器打开 http://127.0.0.1:5000
```
左侧填「代码 / 场景 / 时间窗口」→ 点运行 → 右侧看到报告列表 + 自动预览最新一份。
- L4 session 熔断会弹在「运行日志」里（exit code 2）
- 历史报告点一下就在右侧预览
- akshare 真接口首次拉数据需要 5-30 秒，耐心等

### 当前阶段：手工跑（无代码）
1. 打开 6 个 agent 的 system prompt（`agents/` 下 6 个 .md 文件）
2. 给主理人输入：`600519 贵州茅台 中线 3个月`
3. 主理人按调度协议派发 L2 → 收到报告后做摘要 → 派发 L3 → 收到辩论 → 派发 L4 → 收到计划 → 整合成报告

**推荐工具**：用 6 个 ChatGPT/Claude 对话窗口分别加载 prompt，手动复制粘贴主理人输出。

### 下一阶段：代码跑（半自动）
- 替换 `data_adapters/` 下三个 stub 为 akshare / Tushare 真实接口
- 用 Python 写一个简单的调度器（顺序调用 6 个 LLM API）
- 主理人变成 orchestrator 脚本

### 后续阶段：自动化（全自动）
- 接入 LangGraph 把调度写成 DAG
- 接入股票池，每日盘后自动跑分析
- 生成报告自动 commit 到 `reports/`

## 团队升级路径

| 阶段 | 人数 | 成本/月 | 适用场景 |
|---|---|---|---|
| 第一阶段（当前） | 6 | ~8 元 | 验证对抗式辩论质量 |
| 第二阶段 | 7 | ~10 元 | 加入风险总管，准备轻仓实盘 |
| 第三阶段 | 11 | ~20 元 | 完整风控+独立辩论，重仓单股 |
| 完整版 | 13 | ~30 元 | 多账户多策略并行 |

## 关键铁律速查

| 层级 | 铁律 |
|---|---|
| L1 主理人 | 严禁成员直连；每层必做摘要压缩；不替 agent 做判断 |
| L2 分析师 | 各管一摊，不串岗；不给买卖建议；输出严格格式 |
| L3 辩论 | 绝不和稀泥；空头必须独立于多头；HOLD 需说明缺什么数据 |
| L4 交易员 | 风险回报 < 1:1.5 → PASS；止损必须量化；收盘前 30 分钟禁开仓 |

## 跑通 Demo

参考 `examples/demo_run.md`，包含完整的一次手工跑通示例（600519 贵州茅台中线分析）。

## Token 消耗实测

详见 `examples/demo_run.md` 末尾的估算表。
**第一阶段单轮约 13k tokens，~$0.06，年化约 100 元。**
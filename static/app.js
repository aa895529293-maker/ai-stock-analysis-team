// 多智能体投研系统 - 前端逻辑

const $ = (id) => document.getElementById(id);
const log = (msg, kind = "") => {
  const el = $("log");
  el.textContent = msg;
  el.className = "log " + kind;
};

// 信心度阈值 - 低于此值 BUY 显示为灰色 + 低信心度提示
const CONFIDENCE_THRESHOLD = 70;

// 加载报告列表
async function loadReports() {
  const r = await fetch("/api/reports");
  const data = await r.json();
  const ul = $("reportList");
  ul.innerHTML = "";
  if (data.reports.length === 0) {
    ul.innerHTML = '<li style="background:transparent;color:#6a7a8a;cursor:default">暂无报告</li>';
    return;
  }
  for (const rep of data.reports) {
    const li = document.createElement("li");
    li.dataset.name = rep.name;
    li.innerHTML = `<div class="name">${rep.name}</div>
                    <div class="meta">${rep.mtime.replace("T", " ")} · ${(rep.size/1024).toFixed(1)} KB</div>`;
    li.onclick = () => loadReport(rep.name, li);
    ul.appendChild(li);
  }
}

// 加载单个报告
async function loadReport(name, li) {
  document.querySelectorAll(".report-list li").forEach(x => x.classList.remove("active"));
  if (li) li.classList.add("active");
  const r = await fetch("/api/report/" + encodeURIComponent(name));
  const data = await r.json();
  renderReport(name, data.content);
}

// 报告 markdown -> 核心块渲染
function renderReport(name, md) {
  const preview = $("reportPreview");

  const { stockName, code, scenario, window: win, kind, nameDisplay } = parseHeader(name, md);
  const json = extractJsonSnapshot(md);
  const decision = extractDecision(md);
  const warnings = extractWarnings(md);

  // 状态
  let statusClass = "ok", statusText = "✓ 分析完成";
  if (md.includes("L4 session 熔断") || md.includes("触发 L4")) {
    statusClass = "warn"; statusText = "⛔ L4 熔断";
  }
  // 检查是否被 LLM 填充(无 [ ] 占位)
  const isMockFilled = md.includes("### 技术面分析报告") && !md.includes("- 趋势判断：");
  if (md.includes("⚠️") || isMockFilled) {
    // LLM 已填(可能 mock 可能真)
  }
  // 简单判断是否还是骨架(没被 LLM 填)
  if (md.match(/趋势判断：\s*\[\s*\]/)) {
    statusClass = "mock"; statusText = "○ 模板(未填)";
  }

  let html = `
    <div class="result-card">
      <div class="name-block">
        <div><span class="name">${nameDisplay}</span><span class="code">${code}</span></div>
        <div class="meta">${scenario} · ${win} · ${kind}</div>
      </div>
      <div class="status ${statusClass}">${statusText}</div>
    </div>
    <div class="core-blocks">
  `;

  // LLM 失败/降级提示
  // (由调用方在 response.llm_errors 里给,这里用全局缓存简单处理)
  if (window.__lastLlmErrors && Object.keys(window.__lastLlmErrors).length > 0) {
    const errs = Object.entries(window.__lastLlmErrors)
      .map(([k, v]) => `${k}: ${v.substring(0, 100)}`).join(" | ");
    html += `<div class="llm-fallback error">⚠️ LLM 部分失败,已降级。详情: ${escapeHtml(errs)}</div>`;
  }

  html += renderBlock("标的摘要", renderSummary(json));
  html += renderBlock("数据共识", renderConsensus(md));
  html += renderBlock("多空辩论", renderDebate(md));
  html += renderBlock("操作建议", renderDecision(decision));
  html += renderBlock("交易计划", renderTrader(md));

  if (warnings.length > 0) {
    html += renderBlock("风险提示", renderWarnings(warnings), "warnings");
  }

  html += "</div>";

  // 折叠原始报告
  html += `
    <details class="details" style="margin-top:20px">
      <summary>查看原始报告(完整 markdown)</summary>
      <pre style="padding:12px;font-size:11px;white-space:pre-wrap;word-break:break-word;color:#8a9bae;font-family:Consolas,monospace">${escapeHtml(md)}</pre>
    </details>
  `;

  preview.innerHTML = html;
}

function renderBlock(title, body, extraClass = "") {
  return `<div class="core-block ${extraClass}">
    <div class="title">${title}</div>
    <div class="body">${body}</div>
  </div>`;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function parseHeader(filename, md) {
  const m = filename.match(/^\d{4}-\d{2}-\d{2}-(\w+)-(.+?)(?:-\d+)?\.md$/);
  const code = m ? m[1] : "";
  const h1 = (md.match(/^#\s+(.+?)\s*分析报告/m) || ["", ""])[1];
  const nameDisplay = h1 || code;
  const stockName = h1.replace(/\s*\(\w+\)\s*$/, "").trim();
  const kind = md.includes("ETF（场内基金）") ? "ETF" : "个股";
  const win = (md.match(/\*\*时间窗口\*\*\s*[：:]\s*([^\n]+)/) || ["", ""])[1].trim();
  // 场景从文件名取
  const scenario = m ? m[2] : "";
  return { stockName, code, scenario, window: win, kind, nameDisplay };
}

function extractJsonSnapshot(md) {
  const m = md.match(/##\s*一、?\s*数据快照\s*\n+```json\s*\n([\s\S]+?)\n```/);
  if (!m) return null;
  try { return JSON.parse(m[1]); } catch (e) { return null; }
}

function extractDecision(md) {
  // 放宽:研究主管裁决 H3 容忍 emoji/前后缀
  const judgeMatch = md.match(/###\s*[^\n]*研究主管裁决[^\n]*\n([\s\S]+?)(?=\n##\s|$)/);
  const judge = judgeMatch ? judgeMatch[1] : "";
  if (!judge) {
    return { action: null, confidence: null };
  }
  // 操作建议匹配:容忍加粗/中英标点/方括号/换行变体。
  // 关键:必须取第一个 BUY/SELL/HOLD,且后面不能紧跟 "/"(避免把 "[BUY / SELL / HOLD]" 误判为 BUY)
  const opRegex = /操作建议[^\n]{0,30}?[：:]\s*(?:\*\*)?\s*\[?\s*(BUY|SELL|HOLD)(?:\s*\*\*)?(?![A-Z\/])/gi;
  let opMatch = null;
  let m;
  while ((m = opRegex.exec(judge)) !== null) {
    opMatch = m;
    break;
  }
  // 信心度:容忍 "信心度: 60%" / "**信心度**：60" / "信心度：[60%]" 等
  const confMatch = judge.match(/信心度[^\n]{0,30}?[：:]\s*(?:\*\*)?\s*\[?\s*(\d{1,3})\s*%?\s*\]?/);
  let conf = null;
  if (confMatch) {
    const n = parseInt(confMatch[1]);
    conf = (n >= 0 && n <= 100) ? n : null;
  }
  return {
    action: opMatch ? opMatch[1].toUpperCase() : null,
    confidence: conf,
  };
}

function extractWarnings(md) {
  const warnings = [];
  if (md.includes("L4 session 熔断")) warnings.push("触发 L4 session 熔断(当日同标的已分析 ≥2 次)");
  if (md.includes("跟踪指数无法识别") || md.includes("未知指数")) warnings.push("跟踪指数无法识别(置信度 -10%)");
  const m1 = md.match(/跟踪误差[^\d]*(\d+\.\d+)%/);
  if (m1 && parseFloat(m1[1]) > 0.5) warnings.push(`跟踪误差年化 ${m1[1]}% 偏高(>0.5%)`);
  const m2 = md.match(/折溢价率[^\d-]*(-?\d+\.\d+)%/);
  if (m2 && Math.abs(parseFloat(m2[1])) > 2) warnings.push(`折溢价率 ${m2[1]}% 异常(>2%)`);
  return warnings;
}

function renderSummary(json) {
  if (!json) return '<span class="placeholder">无数据快照</span>';
  const f = json.fundamental || {};
  const s = json.sentiment || {};
  const k = json.kline_summary || {};
  if (json.kind === "etf") {
    return `
      <div>跟踪指数: <strong>${f.tracking_index || "未识别"}</strong></div>
      <div>指数 PE: ${f.index_pe || "?"} (5年分位 ${f.index_pe_percentile_5y || "?"}%)</div>
      <div>折溢价率: <strong style="color:${(f.premium_discount || 0) < 0 ? "#5fdca0" : "#dcc75f"}">${f.premium_discount || "?"}%</strong>
        <span style="color:#8a9bae">(${(f.premium_discount || 0) < 0 ? "折价 - 对买方有利" : (f.premium_discount || 0) > 0 ? "溢价 - 对买方不利" : "平价"})</span></div>
      <div>资金信号: 5日份额 ${s.share_change_5d_pct > 0 ? "+" : ""}${s.share_change_5d_pct || 0}% (${(s.share_change_5d_pct || 0) > 0 ? "净申购" : "净赎回"})</div>
      <div>最新价: ${k.latest_close || "?"} (60日区间 ${k.low_60d || "?"} - ${k.high_60d || "?"})</div>
    `;
  } else {
    return `
      <div>PE-TTM: <strong>${f.pe_ttm || "?"}</strong> / PB: ${f.pb || "?"} / 市值: ${f.market_cap || "?"}亿</div>
      <div>资金信号: 主力 ${s.main_capital_flow_5d > 0 ? "+" : ""}${s.main_capital_flow_5d || 0}亿 / 北向 ${s.north_bound_flow_5d > 0 ? "+" : ""}${s.north_bound_flow_5d || 0}亿</div>
      <div>最新价: ${k.latest_close || "?"} (60日区间 ${k.low_60d || "?"} - ${k.high_60d || "?"})</div>
    `;
  }
}

function renderConsensus(md) {
  // 提取 ### 数据共识摘要 段
  const m = md.match(/###\s*数据共识摘要[^\n]*\n([\s\S]+?)(?=\n###|\n##\s|$)/);
  if (m) {
    const lines = m[1].trim().split("\n").filter(l => l.trim().startsWith("-"));
    if (lines.length > 0) {
      return lines.map(l => `<div>${escapeHtml(l.replace(/^-\s*/, "").trim())}</div>`).join("");
    }
  }
  return '<span class="placeholder">待 LLM 填写</span>';
}

function renderDebate(md) {
  // 放宽:容忍 emoji/前后缀(如 "### 🟢 多头立论")
  const bull = (md.match(/###\s*[^\n]*多头立论[^\n]*\n+([\s\S]+?)(?=\n###|\n##\s|$)/) || ["", ""])[1].trim();
  const bear = (md.match(/###\s*[^\n]*空头反驳[^\n]*\n+([\s\S]+?)(?=\n###|\n##\s|$)/) || ["", ""])[1].trim();
  // 净化"未填"占位
  const isPlaceholder = (t) => /^\(?(?:LLM 未填|未找到 [^)]+|未填|placeholder)/.test(t || "");
  if ((!bull || isPlaceholder(bull)) && (!bear || isPlaceholder(bear))) {
    return '<span class="placeholder">待 LLM 填写</span>';
  }
  return `
    <div style="margin-bottom:10px"><span style="color:#5fdca0;font-weight:600">多头:</span> ${escapeHtml(bull) || "(空)"}</div>
    <div><span style="color:#dc5f5f;font-weight:600">空头:</span> ${escapeHtml(bear) || "(空)"}</div>
  `;
}

function renderDecision(d) {
  if (!d.action) {
    return '<span class="placeholder">待 LLM 填写</span>';
  }
  // 阈值逻辑:仅对 BUY 检查信心度
  const isLowConf = d.action === "BUY" && d.confidence !== null && d.confidence < CONFIDENCE_THRESHOLD;
  const badgeClass = isLowConf ? `${d.action} low-confidence` : d.action;
  const warn = isLowConf ? `<span class="low-conf-warn">⚠️ 低于 ${CONFIDENCE_THRESHOLD}% 阈值,仓位建议 ≤10%</span>` : "";
  return `
    <div class="decision">
      <div class="badge ${badgeClass}">${d.action}</div>
      <div class="confidence">信心度 <span class="val">${d.confidence !== null ? d.confidence + "%" : "?"}</span></div>
      ${warn}
    </div>
  `;
}

function renderTrader(md) {
  // 来源 1: ## 交易执行计划 后代码块
  let m = md.match(/##\s*交易执行计划[^\n]*\n+```\w*\n([\s\S]+?)\n```/);
  // 来源 2: ## 五、L4 交易员计划 后代码块(模板 H2)
  if (!m) {
    m = md.match(/##\s*五、?\s*L4[^\n]*\n+```\w*\n([\s\S]+?)\n```/);
  }
  // 来源 3: ## 五、L4 交易员计划 整段(到下一个 ##)
  if (!m) {
    m = md.match(/##\s*五、?\s*L4[^\n]*\n([\s\S]+?)(?=\n##\s|$)/);
  }
  if (m) {
    let body = m[1].replace(/<think>[\s\S]*?<\/think>/g, "").trim();
    // 取前 12 行(避免 LLM 啰嗦)
    const lines = body.split("\n").filter(l => l.trim()).slice(0, 12);
    if (lines.length > 0) {
      return lines.map(l => {
        const idx = l.indexOf("：");
        if (idx < 0) return `<div>${escapeHtml(l.replace(/^[\-\s*]+/, "").trim())}</div>`;
        return `<div><span style="color:#8a9bae">${escapeHtml(l.slice(0, idx).trim())}</span> ${escapeHtml(l.slice(idx + 1).trim())}</div>`;
      }).join("");
    }
  }
  return '<span class="placeholder">待 LLM 填写</span>';
}

function renderWarnings(ws) {
  return `<ul>${ws.map(w => `<li>${w}</li>`).join("")}</ul>`;
}

// 提交分析
async function runAnalysis(e) {
  e.preventDefault();
  const btn = $("runBtn");
  btn.disabled = true;
  btn.textContent = "分析中...";
  window.__lastLlmErrors = null;
  log("正在调 run.py 拉数据,可能需要 5-30 秒...\n然后调 LLM 跑 6 人团(可能 30-90 秒)...", "");

  try {
    // 硬编码:本系统不接受跳过 LLM
    const useLlm = true;
    const apiKey = $("apiKey").value.trim();
    if (useLlm && !apiKey) {
      log("❌ 未填 API key。请在以上输入框中填入 MiniMax API Key 后重跑。", "error");
      btn.disabled = false;
      btn.textContent = "运行";
      return;
    }
    const r = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        code: $("code").value,
        scenario: $("scenario").value,
        window: $("window").value,
        use_llm: true,
        api_key: apiKey,
        base_url: "https://api.minimaxi.com/v1",
        model: "MiniMax-M3",
      }),
    });
    const data = await r.json();

    if (data.blocked) {
      log("⛔ L4 session 熔断\n\n" + (data.stdout || ""), "warn");
      return;
    }
    if (!data.ok) {
      log("ERROR: " + (data.error || "未知错误") + "\n" + (data.stderr || ""), "error");
      return;
    }

    // 缓存 LLM 错误供 renderReport 使用
    if (data.llm_errors && Object.keys(data.llm_errors).length > 0) {
      window.__lastLlmErrors = data.llm_errors;
    }

    // 显示运行详情
    // 无 mock 分支: llm_used 为 true 代表真实调了 LLM
    const llmNote = data.llm_used ? `🤖 LLM 已调用` : `❌ 未调用 LLM(报告保持原模板)`;
    log(llmNote + "\n\n" + (data.stdout || ""), data.llm_partial ? "warn" : "");

    loadReports();
    // 自动预览最新报告
    if (data.report_name) {
      setTimeout(() => {
        const items = document.querySelectorAll(".report-list li");
        for (const it of items) {
          if (it.dataset.name === data.report_name) {
            loadReport(data.report_name, it);
            break;
          }
        }
      }, 300);
    }
  } catch (err) {
    log("前端请求失败: " + err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "运行";
    // 清空 key(安全:不留痕)
    $("apiKey").value = "";
  }
}

$("runForm").addEventListener("submit", runAnalysis);
$("refreshBtn").addEventListener("click", loadReports);
loadReports();

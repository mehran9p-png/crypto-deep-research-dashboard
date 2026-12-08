const API_BASE = "/api/v1";

const state = {
  etfAsset: "BTC",
  etfDays: 7,
  isRefreshing: false,
};

function formatUsd(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "-";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: Number(val) >= 100 ? 2 : 4,
  }).format(Number(val));
}

function formatCompactUsd(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "-";
  const num = Number(val);
  if (Math.abs(num) >= 1e9) return `$${(num / 1e9).toFixed(2)}B`;
  if (Math.abs(num) >= 1e6) return `$${(num / 1e6).toFixed(2)}M`;
  return formatUsd(num);
}

function formatMillions(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "-";
  const num = Number(val);
  const sign = num > 0 ? "+" : "";
  return `${sign}${num.toFixed(2)}M$`;
}

function formatPercent(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "0.00%";
  const num = Number(val);
  const sign = num > 0 ? "+" : "";
  return `${sign}${num.toFixed(2)}%`;
}

function formatDateTimeFa(isoStr) {
  if (!isoStr) return "-";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr;
  return new Intl.DateTimeFormat("fa-IR", {
    timeZone: "Asia/Tehran",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(d);
}

function shortenAddress(addr) {
  if (!addr || addr.length <= 16) return addr || "-";
  return `${addr.slice(0, 8)}...${addr.slice(-6)}`;
}

function showBanner(message, type = "success") {
  const el = document.getElementById("status-banner");
  if (!el) return;
  el.textContent = message;
  el.className = `status-banner ${type}`;
}

function hideBanner() {
  const el = document.getElementById("status-banner");
  if (!el) return;
  el.className = "status-banner hidden";
  el.textContent = "";
}

function applyChangeStyle(el, val) {
  el.classList.remove("positive", "negative", "neutral");
  const num = Number(val);
  if (num > 0) el.classList.add("positive");
  else if (num < 0) el.classList.add("negative");
  else el.classList.add("neutral");
}

async function fetchJson(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, options);
  if (!res.ok) {
    let detail = `خطای سرور (${res.status})`;
    try {
      const errData = await res.json();
      if (errData.detail) detail = errData.detail;
    } catch (_) {
      // ignore json parse error
    }
    throw new Error(detail);
  }
  return res.json();
}

function renderOverview(data) {
  const lastSyncEl = document.getElementById("last-sync-text");
  lastSyncEl.textContent = formatDateTimeFa(data.last_sync);

  const market = data.market || {};
  const sourceBadge = document.getElementById("market-source-badge");
  const staleSuffix = market.stale ? " (کش قدیمی)" : "";
  sourceBadge.textContent = `منبع: ${market.source || "-"}${staleSuffix}`;

  if (market.btc) {
    document.getElementById("btc-price").textContent = formatUsd(market.btc.price_usd);
    const btcChg = document.getElementById("btc-change");
    btcChg.textContent = formatPercent(market.btc.change_24h_pct);
    applyChangeStyle(btcChg, market.btc.change_24h_pct);
    document.getElementById("btc-volume").textContent = formatCompactUsd(market.btc.volume_24h_usd);
    document.getElementById("btc-mcap").textContent = formatCompactUsd(market.btc.market_cap_usd);
  }

  if (market.eth) {
    document.getElementById("eth-price").textContent = formatUsd(market.eth.price_usd);
    const ethChg = document.getElementById("eth-change");
    ethChg.textContent = formatPercent(market.eth.change_24h_pct);
    applyChangeStyle(ethChg, market.eth.change_24h_pct);
    document.getElementById("eth-volume").textContent = formatCompactUsd(market.eth.volume_24h_usd);
    document.getElementById("eth-mcap").textContent = formatCompactUsd(market.eth.market_cap_usd);
  }

  const domEl = document.getElementById("btc-dominance");
  domEl.textContent =
    market.btc_dominance_pct !== null && market.btc_dominance_pct !== undefined
      ? `BTC Dom: ${Number(market.btc_dominance_pct).toFixed(2)}%`
      : "BTC Dom: -";

  const etfSummary = data.etf_summary || {};
  document.getElementById("etf-status-badge").textContent = `وضعیت ETF: ${etfSummary.status || "-"}`;
  document.getElementById("overview-btc-etf").textContent = formatMillions(etfSummary.btc_net_flow_m);
  document.getElementById("overview-eth-etf").textContent = formatMillions(etfSummary.eth_net_flow_m);
}

function renderBriefing(data) {
  const dateBadge = document.getElementById("briefing-date-badge");
  dateBadge.textContent = `تاریخ: ${data.briefing_date || "-"}`;

  const container = document.getElementById("briefing-container");
  const headlines = Array.isArray(data.top_headlines) ? data.top_headlines : [];

  const headlinesHtml =
    headlines.length > 0
      ? `<ul class="briefing-headlines">${headlines
          .map(
            (h) =>
              `<li><a href="${h.url}" target="_blank" rel="noopener noreferrer">${h.title_fa}</a></li>`
          )
          .join("")}</ul>`
      : `<p class="muted small-text">تیتر برگزیده‌ای ثبت نشده است.</p>`;

  container.innerHTML = `
    <div class="briefing-grid">
      <div class="briefing-box">
        <h4>۱. نبض بازار</h4>
        <p>${data.market_pulse_fa || "-"}</p>
      </div>
      <div class="briefing-box">
        <h4>۲. جریان ETFها</h4>
        <p>${data.etf_pulse_fa || "-"}</p>
      </div>
      <div class="briefing-box">
        <h4>۳. رادار نهنگ‌ها</h4>
        <p>${data.whale_watch_fa || "-"}</p>
      </div>
      <div class="briefing-box">
        <h4>۴. سه خبر مهم روز</h4>
        ${headlinesHtml}
      </div>
    </div>
  `;
}

function renderEtfFlows(data) {
  const asset = data.asset || state.etfAsset;
  document.getElementById("etf-chart-title").textContent =
    `خالص جریان روزانه ETFهای اسپات ${asset} (میلیون دلار)`;
  document.getElementById("etf-latest-meta").textContent =
    `تاریخ آخرین داده: ${data.latest_date || "-"} | منبع: ${data.source || "-"} | وضعیت: ${data.status || "-"}`;

  const totalEl = document.getElementById("etf-latest-total");
  totalEl.textContent = formatMillions(data.total_net_flow_m);
  applyChangeStyle(totalEl, data.total_net_flow_m);

  const history = Array.isArray(data.history) ? data.history : [];
  const chartEl = document.getElementById("etf-bar-chart");

  if (history.length === 0) {
    chartEl.innerHTML = `<p class="muted small-text">داده‌ای برای نمودار جریان ETF یافت نشد.</p>`;
  } else {
    const maxAbs = Math.max(
      ...history.map((item) => Math.abs(Number(item.total_net_flow_m || 0))),
      1
    );
    chartEl.innerHTML = history
      .map((item) => {
        const val = Number(item.total_net_flow_m || 0);
        const heightPct = Math.max(6, Math.round((Math.abs(val) / maxAbs) * 100));
        const cls = val >= 0 ? "pos" : "neg";
        return `
          <div class="bar-col">
            <span class="bar-val ${val >= 0 ? "positive" : "negative"}">${val.toFixed(1)}</span>
            <div class="bar-track">
              <div class="bar-fill ${cls}" style="height: ${heightPct}%;"></div>
            </div>
            <span class="bar-label">${item.date.slice(5)}</span>
          </div>
        `;
      })
      .join("");
  }

  const funds = Array.isArray(data.funds) ? data.funds : [];
  const tbody = document.getElementById("etf-funds-tbody");
  if (funds.length === 0) {
    tbody.innerHTML = `<tr><td colspan="3" class="muted">جزئیات صندوق‌ها موجود نیست.</td></tr>`;
    return;
  }

  tbody.innerHTML = funds
    .map((f) => {
      const val = Number(f.net_flow_m || 0);
      const colorClass = val > 0 ? "positive" : val < 0 ? "negative" : "neutral";
      return `
        <tr>
          <td><strong>${f.ticker}</strong></td>
          <td><span class="flow-total ${colorClass}">${formatMillions(val)}</span></td>
          <td>${f.status || "-"}</td>
        </tr>
      `;
    })
    .join("");
}

function renderWhales(data) {
  const tbody = document.getElementById("whales-tbody");
  const wallets = Array.isArray(data.wallets) ? data.wallets : [];

  if (wallets.length === 0) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">ولت نهنگ فعالی ثبت نشده است.</td></tr>`;
    return;
  }

  tbody.innerHTML = wallets
    .map((w) => {
      const txs = Array.isArray(w.recent_txs) ? w.recent_txs : [];
      const txHtml =
        txs.length > 0
          ? `<ul class="tx-mini-list">${txs
              .map((tx) => {
                const sign = tx.direction === "IN" ? "IN +" : "OUT -";
                const cls = tx.direction === "IN" ? "positive" : "negative";
                return `<li><span class="${cls}">${sign}${Number(tx.amount_native).toFixed(2)} ${w.chain}</span> (${formatCompactUsd(tx.amount_usd)})</li>`;
              })
              .join("")}</ul>`
          : `<span class="muted small-text">تراکنشی ثبت نشده</span>`;

      return `
        <tr>
          <td><strong>${w.chain}</strong></td>
          <td>
            <div><strong>${w.label}</strong></div>
            <div class="muted small-text">${w.category}</div>
          </td>
          <td>
            <a class="addr-code" href="${w.explorer_url}" target="_blank" rel="noopener noreferrer" title="${w.address}">
              ${shortenAddress(w.address)}
            </a>
          </td>
          <td>${Number(w.balance_native || 0).toLocaleString("en-US", { maximumFractionDigits: 2 })} ${w.chain}</td>
          <td>${formatCompactUsd(w.balance_usd)}</td>
          <td>${txHtml}</td>
        </tr>
      `;
    })
    .join("");
}

function renderNews(data) {
  const container = document.getElementById("news-list");
  const items = Array.isArray(data.items) ? data.items : [];

  if (items.length === 0) {
    container.innerHTML = `<article class="card"><p class="muted">خبری برای نمایش وجود ندارد.</p></article>`;
    return;
  }

  container.innerHTML = items
    .map(
      (item) => `
      <article class="card news-card">
        <div>
          <div class="news-meta">
            <span><strong>${item.source}</strong> · امتیاز: ${item.importance_score}</span>
            <span>${formatDateTimeFa(item.published_at)}</span>
          </div>
          <h4 class="news-title" style="margin-top: 8px;">
            <a href="${item.url}" target="_blank" rel="noopener noreferrer">${item.title}</a>
          </h4>
          ${item.summary_raw ? `<p class="news-summary" style="margin-top: 6px;">${item.summary_raw}</p>` : ""}
        </div>
      </article>
    `
    )
    .join("");
}

async function loadAllDashboardData() {
  const results = await Promise.allSettled([
    fetchJson("/dashboard/overview"),
    fetchJson("/briefing/today"),
    fetchJson(`/etf/flows?asset=${encodeURIComponent(state.etfAsset)}&days=${encodeURIComponent(state.etfDays)}`),
    fetchJson("/whales"),
    fetchJson("/news?limit=12"),
  ]);

  if (results[0].status === "fulfilled") renderOverview(results[0].value);
  if (results[1].status === "fulfilled") renderBriefing(results[1].value);
  if (results[2].status === "fulfilled") renderEtfFlows(results[2].value);
  if (results[3].status === "fulfilled") renderWhales(results[3].value);
  if (results[4].status === "fulfilled") renderNews(results[4].value);
}

async function handleManualRefresh() {
  if (state.isRefreshing) return;
  const btn = document.getElementById("refresh-btn");
  state.isRefreshing = true;
  btn.disabled = true;
  btn.textContent = "در حال بروزرسانی...";
  hideBanner();

  try {
    await fetchJson("/jobs/refresh", { method: "POST" });
    await loadAllDashboardData();
    showBanner("بروزرسانی داده‌های بازار، ETF، نهنگ‌ها، اخبار و بریفینگ با موفقیت انجام شد.", "success");
  } catch (err) {
    showBanner(err.message || "خطا در بروزرسانی دستی داده‌ها.", "error");
  } finally {
    state.isRefreshing = false;
    btn.disabled = false;
    btn.textContent = "بروزرسانی الآن";
  }
}

function bindEvents() {
  const refreshBtn = document.getElementById("refresh-btn");
  if (refreshBtn) {
    refreshBtn.addEventListener("click", handleManualRefresh);
  }

  document.querySelectorAll("[data-etf-asset]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      document.querySelectorAll("[data-etf-asset]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.etfAsset = btn.getAttribute("data-etf-asset") || "BTC";
      try {
        const etfData = await fetchJson(
          `/etf/flows?asset=${encodeURIComponent(state.etfAsset)}&days=${encodeURIComponent(state.etfDays)}`
        );
        renderEtfFlows(etfData);
      } catch (err) {
        showBanner(err.message || "خطا در دریافت داده‌های ETF.", "error");
      }
    });
  });

  const daysSelect = document.getElementById("etf-days-select");
  if (daysSelect) {
    daysSelect.addEventListener("change", async () => {
      state.etfDays = Number(daysSelect.value) || 7;
      try {
        const etfData = await fetchJson(
          `/etf/flows?asset=${encodeURIComponent(state.etfAsset)}&days=${encodeURIComponent(state.etfDays)}`
        );
        renderEtfFlows(etfData);
      } catch (err) {
        showBanner(err.message || "خطا در دریافت داده‌های ETF.", "error");
      }
    });
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  bindEvents();
  await loadAllDashboardData();
  setInterval(loadAllDashboardData, 60000);
});

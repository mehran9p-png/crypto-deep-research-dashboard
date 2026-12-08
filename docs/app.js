(() => {
  "use strict";

  const CONFIG = {
    REFRESH_INTERVAL_SEC: 60,
    PRICE_CACHE_TTL_MS: 60 * 1000,
    LARGE_TRANSFER_USD: 10_000_000,
    ETHERSCAN_KEY_STORAGE: "cdr_etherscan_api_key_v1",
    PRICE_CACHE_STORAGE: "cdr_price_cache_v1",
    MAX_RETRIES: 3,
    BASE_RETRY_DELAY_MS: 1000,
    REQUEST_TIMEOUT_MS: 12000
  };

  const BTC_WALLETS = [
    { address: "3M219KR5vEneNb47ewrPfWyb5jQ2DjxRP6", label: "Binance Cold Wallet" },
    { address: "bc1qgdjqv0av3q56jvd82tkdjpy7gdp9ut8tlqmgrpmv24sq90ecnvqqjwvw97", label: "Bitfinex Cold Wallet" },
    { address: "bc1ql49ydapnjafl5t2cp9zqpjwe6pdgmxy98859v2", label: "نهنگ ناشناس BTC #1" },
    { address: "bc1qjasf9z3h7w3jspkhtgatgpyvvzgpa2wwd2lr0eh5tx44reyn2k7sfc27a4", label: "نهنگ ناشناس BTC #2" },
    { address: "1FeexV6bAHb8ybZjqQMjJrcCrHGW9sb6uF", label: "Mt. Gox Hack Wallet" },
    { address: "3MgEAFWu1HKSnZ5ZsC8qf61ZW18xrP5pgd", label: "OKX Cold Wallet" }
  ];

  const ETH_WALLETS = [
    { address: "0xd8da6bf26964af9d7eed9e03e53415d37aa96045", label: "vitalik.eth" },
    { address: "0x000000000000000000000000000000000000dead", label: "Burn Address" }
  ];

  const NEWS_FEEDS = [
    { name: "CoinDesk", url: "https://www.coindesk.com/arc/outboundfeeds/rss/" },
    { name: "The Block", url: "https://www.theblock.co/rss.xml" },
    { name: "Decrypt", url: "https://decrypt.co/feed" },
    { name: "DL News", url: "https://www.dlnews.com/arc/outboundfeeds/rss/" },
    { name: "CoinMarketCap", url: "https://coinmarketcap.com/headlines/news/feed/" }
  ];

  const NEWS_KEYWORD_WEIGHTS = [
    { regex: /\b(etf|blackrock|fidelity|inflow|outflow)\b/i, weight: 25 },
    { regex: /\b(sec|fed|fomc|cpi|powell|regulation|treasury)\b/i, weight: 22 },
    { regex: /\b(hack|exploit|breach|liquidation|bankrupt)\b/i, weight: 24 },
    { regex: /\b(whale|billion|million|transfer|mt\.?\s?gox)\b/i, weight: 18 },
    { regex: /\b(bitcoin|btc|ethereum|eth|vitalik)\b/i, weight: 12 },
    { regex: /\b(binance|coinbase|okx|bitfinex|tether|usdt)\b/i, weight: 10 }
  ];

  const state = {
    prices: {
      btc: null,
      eth: null,
      source: null,
      updatedAt: null,
      stale: false,
      error: null
    },
    etf: {
      selectedAsset: "BTC",
      selectedRange: 7,
      liveRecords: [],
      source: null,
      error: null,
      loaded: false
    },
    whales: {
      btc: BTC_WALLETS.map((w) => ({
        ...w,
        network: "BTC",
        balance: null,
        txs: [],
        source: null,
        status: "loading",
        error: null
      })),
      eth: ETH_WALLETS.map((w) => ({
        ...w,
        network: "ETH",
        balance: null,
        txs: [],
        source: "Etherscan API",
        status: "loading",
        error: null
      })),
      alerts: []
    },
    news: {
      items: [],
      sourceHealth: {},
      selectedSource: "ALL",
      searchQuery: "",
      loaded: false
    },
    timers: {
      autoRefreshRemaining: CONFIG.REFRESH_INTERVAL_SEC,
      manualCooldownRemaining: 0,
      isRefreshing: false
    }
  };

  /* -------------------- Utilities -------------------- */

  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeUrl(url) {
    try {
      const parsed = new URL(url);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") {
        return parsed.href;
      }
      return "#";
    } catch {
      return "#";
    }
  }

  function formatUSD(amount, decimals = 2) {
    if (typeof amount !== "number" || !Number.isFinite(amount)) return "—";
    const sign = amount < 0 ? "-" : "";
    const abs = Math.abs(amount);
    return `${sign}$${abs.toLocaleString("en-US", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals
    })}`;
  }

  function formatMillions(amountUsd, signed = false) {
    if (typeof amountUsd !== "number" || !Number.isFinite(amountUsd)) return "—";
    const millions = amountUsd / 1_000_000;
    const sign = signed ? (millions > 0 ? "+" : millions < 0 ? "-" : "") : (millions < 0 ? "-" : "");
    return `${sign}${Math.abs(millions).toLocaleString("en-US", {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1
    })}M$`;
  }

  function formatPercent(val) {
    if (typeof val !== "number" || !Number.isFinite(val)) return "—";
    const sign = val > 0 ? "+" : "";
    return `${sign}${val.toFixed(2)}%`;
  }

  function formatCoinAmount(val, symbol, maxFrac = 4) {
    if (typeof val !== "number" || !Number.isFinite(val)) return "—";
    return `${val.toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: maxFrac
    })} ${symbol}`;
  }

  function formatPersianTime(timestampMs) {
    if (!timestampMs) return "—";
    try {
      return new Intl.DateTimeFormat("fa-IR", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit"
      }).format(new Date(timestampMs));
    } catch {
      return new Date(timestampMs).toLocaleTimeString();
    }
  }

  function formatShortAddress(addr) {
    if (!addr || addr.length < 14) return addr || "";
    return `${addr.slice(0, 8)}...${addr.slice(-6)}`;
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async function fetchWithRetry(url, options = {}, retries = CONFIG.MAX_RETRIES) {
    let lastError = null;

    for (let attempt = 0; attempt <= retries; attempt++) {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), CONFIG.REQUEST_TIMEOUT_MS);

      try {
        const response = await fetch(url, {
          ...options,
          signal: controller.signal
        });
        clearTimeout(timeoutId);

        if (response.status === 429) {
          if (attempt < retries) {
            const backoff = CONFIG.BASE_RETRY_DELAY_MS * Math.pow(2, attempt) + Math.floor(Math.random() * 250);
            await sleep(backoff);
            continue;
          }
          const err = new Error("محدودیت نرخ درخواست (429) از سوی سرور منبع.");
          err.status = 429;
          throw err;
        }

        if (!response.ok) {
          const err = new Error(`خطای HTTP ${response.status}`);
          err.status = response.status;
          throw err;
        }

        return response;
      } catch (err) {
        clearTimeout(timeoutId);
        lastError = err;

        const isRetryable = err.status === 429 || err.name === "AbortError";
        if (isRetryable && attempt < retries) {
          const backoff = CONFIG.BASE_RETRY_DELAY_MS * Math.pow(2, attempt);
          await sleep(backoff);
          continue;
        }
        break;
      }
    }

    throw lastError || new Error("خطای ناشناخته شبکه");
  }

  /* -------------------- 1. Prices (CoinGecko -> Binance) -------------------- */

  function readCachedPrices() {
    try {
      const raw = localStorage.getItem(CONFIG.PRICE_CACHE_STORAGE);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || !parsed.btc || !parsed.eth || !parsed.updatedAt) return null;
      return parsed;
    } catch {
      return null;
    }
  }

  function writeCachedPrices(payload) {
    try {
      localStorage.setItem(CONFIG.PRICE_CACHE_STORAGE, JSON.stringify(payload));
    } catch {
      // Ignore storage quota errors
    }
  }

  async function fetchPricesFromCoinGecko() {
    const simpleUrl =
      "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum&vs_currencies=usd&include_24hr_change=true&include_24hr_vol=true&include_market_cap=true&include_last_updated_at=true";
    const marketsUrl =
      "https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&ids=bitcoin,ethereum&order=market_cap_desc&sparkline=false&price_change_percentage=24h";

    const [simpleRes, marketsRes] = await Promise.allSettled([
      fetchWithRetry(simpleUrl).then((r) => r.json()),
      fetchWithRetry(marketsUrl).then((r) => r.json())
    ]);

    if (simpleRes.status !== "fulfilled" && marketsRes.status !== "fulfilled") {
      throw new Error("عدم دسترسی به CoinGecko");
    }

    const simple = simpleRes.status === "fulfilled" ? simpleRes.value : {};
    const markets = marketsRes.status === "fulfilled" && Array.isArray(marketsRes.value) ? marketsRes.value : [];
    const btcMarket = markets.find((m) => m.id === "bitcoin") || {};
    const ethMarket = markets.find((m) => m.id === "ethereum") || {};

    const btcPrice = simple.bitcoin?.usd ?? btcMarket.current_price;
    const ethPrice = simple.ethereum?.usd ?? ethMarket.current_price;

    if (typeof btcPrice !== "number" || typeof ethPrice !== "number") {
      throw new Error("داده قیمت CoinGecko ناقص است.");
    }

    return {
      source: "CoinGecko Public API",
      updatedAt: Date.now(),
      btc: {
        price: btcPrice,
        change24h: simple.bitcoin?.usd_24h_change ?? btcMarket.price_change_percentage_24h ?? null,
        volume24h: simple.bitcoin?.usd_24h_vol ?? btcMarket.total_volume ?? null,
        marketCap: simple.bitcoin?.usd_market_cap ?? btcMarket.market_cap ?? null,
        high24h: btcMarket.high_24h ?? null,
        low24h: btcMarket.low_24h ?? null
      },
      eth: {
        price: ethPrice,
        change24h: simple.ethereum?.usd_24h_change ?? ethMarket.price_change_percentage_24h ?? null,
        volume24h: simple.ethereum?.usd_24h_vol ?? ethMarket.total_volume ?? null,
        marketCap: simple.ethereum?.usd_market_cap ?? ethMarket.market_cap ?? null,
        high24h: ethMarket.high_24h ?? null,
        low24h: ethMarket.low_24h ?? null
      }
    };
  }

  async function fetchPricesFromBinance() {
    const url = 'https://api.binance.com/api/v3/ticker/24hr?symbols=["BTCUSDT","ETHUSDT"]';
    const data = await fetchWithRetry(url).then((r) => r.json());
    if (!Array.isArray(data)) throw new Error("پاسخ نامعتبر Binance");

    const btcRow = data.find((d) => d.symbol === "BTCUSDT");
    const ethRow = data.find((d) => d.symbol === "ETHUSDT");
    if (!btcRow || !ethRow) throw new Error("داده BTC/ETH در Binance یافت نشد.");

    return {
      source: "Binance Public REST (پشتیبان)",
      updatedAt: Date.now(),
      btc: {
        price: Number(btcRow.lastPrice),
        change24h: Number(btcRow.priceChangePercent),
        volume24h: Number(btcRow.quoteVolume),
        marketCap: null,
        high24h: Number(btcRow.highPrice),
        low24h: Number(btcRow.lowPrice)
      },
      eth: {
        price: Number(ethRow.lastPrice),
        change24h: Number(ethRow.priceChangePercent),
        volume24h: Number(ethRow.quoteVolume),
        marketCap: null,
        high24h: Number(ethRow.highPrice),
        low24h: Number(ethRow.lowPrice)
      }
    };
  }

  async function loadPrices(forceFresh = false) {
    const cached = readCachedPrices();
    const now = Date.now();

    if (!forceFresh && cached && now - cached.updatedAt < CONFIG.PRICE_CACHE_TTL_MS) {
      state.prices = { ...cached, stale: false, error: null };
      renderPrices();
      return;
    }

    try {
      let fresh;
      try {
        fresh = await fetchPricesFromCoinGecko();
      } catch {
        fresh = await fetchPricesFromBinance();
      }
      writeCachedPrices(fresh);
      state.prices = { ...fresh, stale: false, error: null };
    } catch {
      if (cached) {
        state.prices = {
          ...cached,
          stale: true,
          error: "دریافت قیمت زنده از CoinGecko و Binance با خطا مواجه شد؛ آخرین داده کش‌شده نمایش داده می‌شود."
        };
      } else {
        state.prices.error = "اتصال به CoinGecko و Binance ناموفق بود. لطفاً وضعیت اینترنت یا فیلترشکن خود را بررسی کنید.";
      }
    }

    renderPrices();
    renderWhales();
    renderBriefing();
  }

  function updateStaleIndicator() {
    if (!state.prices.updatedAt) return;
    const isStale = Date.now() - state.prices.updatedAt > CONFIG.PRICE_CACHE_TTL_MS;
    if (isStale !== state.prices.stale) {
      state.prices.stale = isStale;
      renderPrices();
    }
  }

  function renderPrices() {
    const metaEl = document.getElementById("prices-meta");
    const badgesEl = document.getElementById("prices-badges");
    const errEl = document.getElementById("prices-error");
    const gridEl = document.getElementById("prices-grid");
    const pulseEl = document.getElementById("market-pulse-bar");

    if (state.prices.error) {
      errEl.textContent = state.prices.error;
      errEl.classList.remove("hidden");
    } else {
      errEl.classList.add("hidden");
    }

    const sourceLabel = state.prices.source || "نامشخص";
    const updatedLabel = formatPersianTime(state.prices.updatedAt);
    metaEl.textContent = `منبع: ${sourceLabel} | آخرین بروزرسانی: ${updatedLabel}`;

    const badges = [];
    if (state.prices.source) {
      badges.push(`<span class="badge badge-info">${escapeHtml(state.prices.source)}</span>`);
    }
    if (state.prices.stale) {
      badges.push(`<span class="badge badge-warning">داده قدیمی (Stale)</span>`);
    } else if (state.prices.updatedAt) {
      badges.push(`<span class="badge badge-success">زنده</span>`);
    }
    badgesEl.innerHTML = badges.join("");

    if (!state.prices.btc || !state.prices.eth) {
      gridEl.innerHTML = `<div class="empty-state">داده قیمتی در دسترس نیست.</div>`;
      pulseEl.innerHTML = `<span class="muted">نبض بازار پس از دریافت قیمت‌ها محاسبه می‌شود.</span>`;
      return;
    }

    const renderCoinCard = (nameFa, symbol, data) => {
      const chgClass = data.change24h >= 0 ? "badge-success" : "badge-danger";
      return `
        <article class="price-card">
          <div class="price-card-top">
            <div>
              <span class="coin-name">${nameFa}</span>
              <span class="coin-symbol num-ltr">${symbol}</span>
            </div>
            <span class="badge ${chgClass} num-ltr">${formatPercent(data.change24h)}</span>
          </div>
          <div class="price-value num-ltr">${formatUSD(data.price, 2)}</div>
          <div class="price-metrics">
            <div>
              <span class="metric-label">حجم ۲۴ ساعته</span>
              <strong class="num-ltr">${formatMillions(data.volume24h)}</strong>
            </div>
            <div>
              <span class="metric-label">${data.marketCap ? "ارزش بازار" : "سقف / کف ۲۴ ساعته"}</span>
              <strong class="num-ltr">${
                data.marketCap
                  ? formatMillions(data.marketCap)
                  : `${formatUSD(data.high24h, 0)} / ${formatUSD(data.low24h, 0)}`
              }</strong>
            </div>
          </div>
        </article>
      `;
    };

    gridEl.innerHTML =
      renderCoinCard("بیت‌کوین", "BTC", state.prices.btc) +
      renderCoinCard("اتریوم", "ETH", state.prices.eth);

    const ethBtcRatio = state.prices.eth.price / state.prices.btc.price;
    const avgChange = ((state.prices.btc.change24h || 0) + (state.prices.eth.change24h || 0)) / 2;
    let pulseText = "خنثی و متعادل";
    let pulseClass = "text-warn";
    if (avgChange >= 2) {
      pulseText = "صعودی پرقدرت";
      pulseClass = "text-pos";
    } else if (avgChange > 0.3) {
      pulseText = "متمایل به صعود";
      pulseClass = "text-pos";
    } else if (avgChange <= -2) {
      pulseText = "فشار فروش سنگین";
      pulseClass = "text-neg";
    } else if (avgChange < -0.3) {
      pulseText = "متمایل به نزول";
      pulseClass = "text-neg";
    }

    pulseEl.innerHTML = `
      <span>نبض فعلی بازار: <strong class="${pulseClass}">${pulseText}</strong></span>
      <span>نسبت <span class="num-ltr">ETH/BTC</span>: <strong class="num-ltr">${ethBtcRatio.toFixed(5)}</strong></span>
      <span>میانگین تغییر ۲۴ ساعته: <strong class="num-ltr ${avgChange >= 0 ? "text-pos" : "text-neg"}">${formatPercent(avgChange)}</strong></span>
    `;
  }

  /* -------------------- 2. Spot ETF Flows (Farside -> SoSoValue) -------------------- */

  async function tryFetchFarside(asset) {
    const slug = asset === "ETH" ? "eth" : "btc";
    const url = `https://farside.co.uk/${slug}/`;
    const res = await fetchWithRetry(url, { mode: "cors" }, 1);
    const html = await res.text();
    const records = parseFarsideHtml(html, asset);
    if (!records.length) {
      throw new Error("ساختار جدول Farside قابل استخراج نبود.");
    }
    return { source: "Farside Investors", records };
  }

  function parseFarsideHtml(html, asset) {
    const parser = new DOMParser();
    const doc = parser.parseFromString(html, "text/html");
    const rows = Array.from(doc.querySelectorAll("table tr"));
    const records = [];

    for (const row of rows) {
      const cells = Array.from(row.querySelectorAll("td")).map((td) => td.textContent.trim());
      if (cells.length < 3) continue;
      const dateStr = cells[0];
      if (!/\d{1,2}\s+[A-Za-z]{3}\s+\d{4}/.test(dateStr)) continue;
      const totalRaw = cells[cells.length - 1].replace(/,/g, "");
      if (!totalRaw || totalRaw === "-" || totalRaw === "—") continue;
      const isNeg = totalRaw.startsWith("(") && totalRaw.endsWith(")");
      const num = parseFloat(totalRaw.replace(/[()$]/g, ""));
      if (!Number.isFinite(num)) continue;
      const flowMillion = isNeg ? -Math.abs(num) : num;
      records.push({
        date: dateStr,
        asset,
        flowUsd: flowMillion * 1_000_000,
        source: "Farside Investors"
      });
    }
    return records;
  }

  async function tryFetchSoSoValue(asset) {
    const type = asset === "ETH" ? "eth-spot" : "btc-spot";
    const url = `https://api.sosovalue.xyz/openapi/v2/etf/historicalInflowChart?type=${type}`;
    const res = await fetchWithRetry(url, { mode: "cors" }, 1);
    const json = await res.json();
    const list = json?.data?.list || json?.data || [];
    if (!Array.isArray(list) || !list.length) {
      throw new Error("پاسخ SoSoValue خالی یا نیازمند کلید است.");
    }
    const records = list
      .map((item) => {
        const val = Number(item.totalNetInflow ?? item.netInflow);
        if (!Number.isFinite(val)) return null;
        return {
          date: item.date || item.timestamp || "—",
          asset,
          flowUsd: val,
          source: "SoSoValue Public API"
        };
      })
      .filter(Boolean);

    if (!records.length) throw new Error("داده معتبر ETF در SoSoValue یافت نشد.");
    return { source: "SoSoValue Public API", records };
  }

  async function loadETF() {
    const asset = state.etf.selectedAsset;
    state.etf.loaded = false;
    state.etf.error = null;
    state.etf.liveRecords = [];

    try {
      const farside = await tryFetchFarside(asset);
      state.etf.liveRecords = farside.records;
      state.etf.source = farside.source;
    } catch {
      try {
        const soso = await tryFetchSoSoValue(asset);
        state.etf.liveRecords = soso.records;
        state.etf.source = soso.source;
      } catch {
        state.etf.source = null;
        state.etf.liveRecords = [];
        state.etf.error =
          "داده زنده در دسترس نیست: دسترسی مستقیم مرورگر به Farside و SoSoValue به‌دلیل محدودیت CORS یا مسدودسازی سرور (403/نیاز به کلید) ممکن نشد.";
      }
    }

    state.etf.loaded = true;
    renderETF();
    renderBriefing();
  }

  function renderETF() {
    const metaEl = document.getElementById("etf-meta");
    const bannerEl = document.getElementById("etf-status-banner");
    const chartEl = document.getElementById("etf-chart-container");
    const tbodyEl = document.getElementById("etf-tbody");

    const range = state.etf.selectedRange;
    const asset = state.etf.selectedAsset;

    if (!state.etf.liveRecords.length) {
      metaEl.textContent = `دارایی انتخابی: ${asset} | بازه: ${range} روزه | منبع زنده: ناموجود`;
      bannerEl.textContent = state.etf.error || "داده زنده در دسترس نیست.";
      bannerEl.classList.remove("hidden");
      chartEl.innerHTML = `<div class="empty-state">داده زنده در دسترس نیست — نمودار بدون داده ساختگی نمایش داده نمی‌شود.</div>`;
      tbodyEl.innerHTML = `
        <tr>
          <td colspan="5" class="text-center muted">داده زنده در دسترس نیست.</td>
        </tr>
      `;
      return;
    }

    bannerEl.classList.add("hidden");
    metaEl.textContent = `منبع زنده: ${state.etf.source} | دارایی: ${asset} | بازه: ${range} روزه`;

    const sliced = state.etf.liveRecords.slice(-range);
    renderETFBarChart(chartEl, sliced);

    tbodyEl.innerHTML = sliced
      .slice()
      .reverse()
      .map((row) => {
        const isPos = row.flowUsd >= 0;
        return `
          <tr>
            <td class="num-ltr">${escapeHtml(row.date)}</td>
            <td class="num-ltr">${escapeHtml(row.asset)}</td>
            <td class="num-ltr ${isPos ? "text-pos" : "text-neg"}"><strong>${formatMillions(row.flowUsd, true)}</strong></td>
            <td><span class="badge ${isPos ? "badge-success" : "badge-danger"}">${isPos ? "ورود سرمایه" : "خروج سرمایه"}</span></td>
            <td>${escapeHtml(row.source)}</td>
          </tr>
        `;
      })
      .join("");
  }

  function renderETFBarChart(container, records) {
    const width = 760;
    const height = 210;
    const padX = 24;
    const padY = 26;
    const midY = height / 2;
    const maxAbs = Math.max(...records.map((r) => Math.abs(r.flowUsd)), 1);
    const usableW = width - padX * 2;
    const barSlot = usableW / records.length;
    const barW = Math.max(8, Math.min(34, barSlot * 0.65));

    const barsSvg = records
      .map((r, i) => {
        const ratio = Math.abs(r.flowUsd) / maxAbs;
        const barH = Math.max(3, ratio * (midY - padY));
        const x = padX + i * barSlot + (barSlot - barW) / 2;
        const isPos = r.flowUsd >= 0;
        const y = isPos ? midY - barH : midY;
        const color = isPos ? "#10b981" : "#ef4444";
        const label = `${r.date}: ${formatMillions(r.flowUsd, true)}`;

        return `
          <g>
            <title>${escapeHtml(label)}</title>
            <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${barH.toFixed(1)}" rx="3" fill="${color}" />
          </g>
        `;
      })
      .join("");

    container.innerHTML = `
      <svg class="etf-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="نمودار میله‌ای ورود و خروج روزانه ETF">
        <line x1="${padX}" y1="${midY}" x2="${width - padX}" y2="${midY}" stroke="#33466b" stroke-width="1" stroke-dasharray="4 4" />
        ${barsSvg}
      </svg>
    `;
  }

  /* -------------------- 3. Whale Radar (6 BTC + 2 ETH) -------------------- */

  async function fetchBtcWalletMempool(address) {
    const infoUrl = `https://mempool.space/api/address/${address}`;
    const txsUrl = `https://mempool.space/api/address/${address}/txs`;

    const [info, txsRaw] = await Promise.all([
      fetchWithRetry(infoUrl).then((r) => r.json()),
      fetchWithRetry(txsUrl).then((r) => r.json())
    ]);

    const funded = info?.chain_stats?.funded_txo_sum || 0;
    const spent = info?.chain_stats?.spent_txo_sum || 0;
    const balanceBtc = (funded - spent) / 1e8;

    const txs = (Array.isArray(txsRaw) ? txsRaw.slice(0, 3) : []).map((tx) => {
      let received = 0;
      let sent = 0;
      if (Array.isArray(tx.vout)) {
        for (const out of tx.vout) {
          if (out.scriptpubkey_address === address) received += out.value || 0;
        }
      }
      if (Array.isArray(tx.vin)) {
        for (const inp of tx.vin) {
          if (inp.prevout?.scriptpubkey_address === address) sent += inp.prevout.value || 0;
        }
      }
      const netSats = received - sent;
      return {
        hash: tx.txid,
        direction: netSats >= 0 ? "ورودی" : "خروجی",
        amountCoin: Math.abs(netSats) / 1e8,
        timestamp: tx.status?.block_time ? tx.status.block_time * 1000 : null,
        explorerUrl: `https://mempool.space/tx/${tx.txid}`
      };
    });

    return { balance: balanceBtc, txs, source: "mempool.space" };
  }

  async function fetchBtcWalletBlockchair(address) {
    const url = `https://api.blockchair.com/bitcoin/dashboards/address/${address}?limit=3`;
    const json = await fetchWithRetry(url).then((r) => r.json());
    const entry = json?.data?.[address];
    if (!entry || !entry.address) throw new Error("پاسخ Blockchair معتبر نیست.");

    const balanceBtc = (entry.address.balance || 0) / 1e8;
    const txHashes = Array.isArray(entry.transactions) ? entry.transactions.slice(0, 3) : [];
    const txs = txHashes.map((hash) => ({
      hash,
      direction: "تراکنش",
      amountCoin: null,
      timestamp: null,
      explorerUrl: `https://blockchair.com/bitcoin/transaction/${hash}`
    }));

    return { balance: balanceBtc, txs, source: "Blockchair (پشتیبان)" };
  }

  async function loadSingleBtcWallet(index) {
    const w = state.whales.btc[index];
    try {
      let data;
      try {
        data = await fetchBtcWalletMempool(w.address);
      } catch {
        data = await fetchBtcWalletBlockchair(w.address);
      }
      state.whales.btc[index] = {
        ...w,
        balance: data.balance,
        txs: data.txs,
        source: data.source,
        status: "ok",
        error: null
      };
    } catch {
      state.whales.btc[index] = {
        ...w,
        status: "error",
        error: "خطا در دریافت از mempool.space و Blockchair"
      };
    }
    renderWhales();
  }

  async function loadSingleEthWallet(index) {
    const w = state.whales.eth[index];
    const apiKey = getSavedEtherscanKey();
    const keyParam = apiKey ? `&apikey=${encodeURIComponent(apiKey)}` : "";

    const balUrl = `https://api.etherscan.io/v2/api?chainid=1&module=account&action=balance&address=${w.address}&tag=latest${keyParam}`;
    const txUrl = `https://api.etherscan.io/v2/api?chainid=1&module=account&action=txlist&address=${w.address}&page=1&offset=3&sort=desc${keyParam}`;

    try {
      const [balJson, txJson] = await Promise.all([
        fetchWithRetry(balUrl).then((r) => r.json()),
        fetchWithRetry(txUrl).then((r) => r.json())
      ]);

      const balFailed = balJson.status === "0" && balJson.message === "NOTOK";
      const balResultStr = String(balJson.result || "");
      const needsKey =
        !apiKey &&
        (balFailed || /api\s?key|missing|invalid|rate limit/i.test(balResultStr));

      if (needsKey) {
        state.whales.eth[index] = {
          ...w,
          balance: null,
          txs: [],
          status: "needs_key",
          error: "نیاز به کلید Etherscan"
        };
        renderWhales();
        return;
      }

      if (balFailed || !/^\d+$/.test(balResultStr)) {
        throw new Error(balResultStr || "خطا در پاسخ Etherscan");
      }

      const balanceEth = Number(BigInt(balResultStr) / 10n ** 12n) / 1e6;
      const rawTxs = Array.isArray(txJson.result) ? txJson.result.slice(0, 3) : [];
      const txs = rawTxs.map((tx) => {
        const weiStr = String(tx.value || "0");
        const ethVal = /^\d+$/.test(weiStr) ? Number(BigInt(weiStr) / 10n ** 12n) / 1e6 : 0;
        const isIncoming = (tx.to || "").toLowerCase() === w.address.toLowerCase();
        return {
          hash: tx.hash,
          direction: isIncoming ? "ورودی" : "خروجی",
          amountCoin: ethVal,
          timestamp: tx.timeStamp ? Number(tx.timeStamp) * 1000 : null,
          explorerUrl: `https://etherscan.io/tx/${tx.hash}`
        };
      });

      state.whales.eth[index] = {
        ...w,
        balance: balanceEth,
        txs,
        source: "Etherscan API",
        status: "ok",
        error: null
      };
    } catch {
      state.whales.eth[index] = {
        ...w,
        balance: null,
        txs: [],
        status: apiKey ? "error" : "needs_key",
        error: apiKey ? "خطا در اتصال یا اعتبار کلید Etherscan" : "نیاز به کلید Etherscan"
      };
    }

    renderWhales();
  }

  async function loadWhales() {
    const btcPromises = state.whales.btc.map(async (_, idx) => {
      await sleep(idx * 220);
      return loadSingleBtcWallet(idx);
    });
    const ethPromises = state.whales.eth.map(async (_, idx) => {
      await sleep(idx * 350);
      return loadSingleEthWallet(idx);
    });

    await Promise.allSettled([...btcPromises, ...ethPromises]);
    renderBriefing();
  }

  function renderWhales() {
    const tbody = document.getElementById("whales-tbody");
    const alertsPanel = document.getElementById("whale-alerts-panel");
    const alertsList = document.getElementById("whale-alerts-list");
    const badgesEl = document.getElementById("whales-badges");

    const btcPrice = state.prices.btc?.price ?? null;
    const ethPrice = state.prices.eth?.price ?? null;
    const allWallets = [...state.whales.btc, ...state.whales.eth];
    const largeAlerts = [];

    const rowsHtml = allWallets
      .map((w) => {
        const coinPrice = w.network === "BTC" ? btcPrice : ethPrice;
        const usdVal = w.balance !== null && coinPrice !== null ? w.balance * coinPrice : null;

        let hasLargeTx = false;
        let txsHtml = `<span class="muted">—</span>`;

        if (w.status === "loading") {
          txsHtml = `<span class="muted">در حال دریافت...</span>`;
        } else if (w.status === "needs_key") {
          txsHtml = `<span class="badge badge-warning">نیاز به کلید Etherscan</span>`;
        } else if (w.status === "error") {
          txsHtml = `<span class="text-neg">${escapeHtml(w.error)}</span>`;
        } else if (w.txs.length) {
          txsHtml = `<ul class="tx-list">${w.txs
            .map((tx) => {
              const txUsd = tx.amountCoin !== null && coinPrice !== null ? tx.amountCoin * coinPrice : null;
              const isLarge = txUsd !== null && txUsd >= CONFIG.LARGE_TRANSFER_USD;
              if (isLarge) {
                hasLargeTx = true;
                largeAlerts.push({
                  walletLabel: w.label,
                  network: w.network,
                  direction: tx.direction,
                  amountCoin: tx.amountCoin,
                  txUsd,
                  explorerUrl: tx.explorerUrl
                });
              }
              return `
                <li class="tx-item ${isLarge ? "tx-large" : ""}">
                  <span class="badge ${tx.direction === "ورودی" ? "badge-success" : tx.direction === "خروجی" ? "badge-danger" : "badge-info"}">${escapeHtml(tx.direction)}</span>
                  <span class="num-ltr">${tx.amountCoin !== null ? formatCoinAmount(tx.amountCoin, w.network, 2) : "جزئیات در اکسپلورر"}</span>
                  ${txUsd !== null ? `<strong class="num-ltr">(${formatMillions(txUsd)})</strong>` : ""}
                  ${isLarge ? `<span class="badge badge-danger">انتقال بزرگ ≥ 10M$</span>` : ""}
                  <a href="${safeUrl(tx.explorerUrl)}" target="_blank" rel="noopener noreferrer" class="num-ltr" aria-label="مشاهده تراکنش در اکسپلورر">${escapeHtml(tx.hash.slice(0, 8))}↗</a>
                </li>
              `;
            })
            .join("")}</ul>`;
        } else {
          txsHtml = `<span class="muted">تراکنش اخیری یافت نشد</span>`;
        }

        let statusBadge = `<span class="badge badge-info">در حال بارگذاری</span>`;
        if (w.status === "ok") {
          statusBadge = `<span class="badge badge-success">${escapeHtml(w.source)}</span>`;
        } else if (w.status === "needs_key") {
          statusBadge = `<span class="badge badge-warning">نیاز به کلید Etherscan</span>`;
        } else if (w.status === "error") {
          statusBadge = `<span class="badge badge-danger">خطای منبع</span>`;
        }

        const explorerAddrUrl =
          w.network === "BTC"
            ? `https://mempool.space/address/${w.address}`
            : `https://etherscan.io/address/${w.address}`;

        return `
          <tr class="${hasLargeTx ? "row-alert" : ""}">
            <td>
              <strong>${escapeHtml(w.label)}</strong>
              <a class="wallet-addr num-ltr" href="${safeUrl(explorerAddrUrl)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(w.address)}">
                ${escapeHtml(formatShortAddress(w.address))}
              </a>
            </td>
            <td><span class="badge badge-info num-ltr">${w.network}</span></td>
            <td class="num-ltr">${w.balance !== null ? formatCoinAmount(w.balance, w.network, 2) : "—"}</td>
            <td class="num-ltr">${usdVal !== null ? formatMillions(usdVal) : "—"}</td>
            <td>${txsHtml}</td>
            <td>${statusBadge}</td>
          </tr>
        `;
      })
      .join("");

    tbody.innerHTML = rowsHtml;
    state.whales.alerts = largeAlerts;

    const okCount = allWallets.filter((w) => w.status === "ok").length;
    badgesEl.innerHTML = `
      <span class="badge badge-info">فعال: ${okCount} از ${allWallets.length}</span>
      ${largeAlerts.length ? `<span class="badge badge-danger">هشدار بزرگ: ${largeAlerts.length}</span>` : ""}
    `;

    if (largeAlerts.length) {
      alertsPanel.classList.remove("hidden");
      alertsList.innerHTML = largeAlerts
        .map(
          (a) => `
          <li>
            <strong>${escapeHtml(a.walletLabel)}</strong> (${escapeHtml(a.direction)}):
            <span class="num-ltr">${formatCoinAmount(a.amountCoin, a.network, 2)}</span>
            معادل <strong class="num-ltr text-neg">${formatMillions(a.txUsd)}</strong>
            — <a href="${safeUrl(a.explorerUrl)}" target="_blank" rel="noopener noreferrer">مشاهده تراکنش</a>
          </li>
        `
        )
        .join("");
    } else {
      alertsPanel.classList.add("hidden");
    }
  }

  function getSavedEtherscanKey() {
    try {
      return (localStorage.getItem(CONFIG.ETHERSCAN_KEY_STORAGE) || "").trim();
    } catch {
      return "";
    }
  }

  function initEtherscanKeyControls() {
    const input = document.getElementById("etherscan-key-input");
    const saveBtn = document.getElementById("save-etherscan-key-btn");
    const clearBtn = document.getElementById("clear-etherscan-key-btn");
    const statusEl = document.getElementById("etherscan-key-status");

    const existing = getSavedEtherscanKey();
    if (existing) {
      input.value = existing;
      statusEl.textContent = "کلید شخصی شما در حافظه محلی مرورگر (localStorage) ذخیره شده است.";
    } else {
      statusEl.textContent = "بدون کلید، ولت‌های اتریوم با وضعیت «نیاز به کلید Etherscan» نمایش داده می‌شوند.";
    }

    saveBtn.addEventListener("click", async () => {
      const val = input.value.trim();
      try {
        if (val) {
          localStorage.setItem(CONFIG.ETHERSCAN_KEY_STORAGE, val);
          statusEl.textContent = "کلید ذخیره شد. در حال بروزرسانی ولت‌های اتریوم...";
        } else {
          localStorage.removeItem(CONFIG.ETHERSCAN_KEY_STORAGE);
          statusEl.textContent = "کلید خالی بود و حذف شد.";
        }
      } catch {
        statusEl.textContent = "مرورگر اجازه ذخیره در localStorage را نداد.";
      }
      await Promise.allSettled(state.whales.eth.map((_, idx) => loadSingleEthWallet(idx)));
      renderBriefing();
    });

    clearBtn.addEventListener("click", async () => {
      input.value = "";
      try {
        localStorage.removeItem(CONFIG.ETHERSCAN_KEY_STORAGE);
      } catch {
        // ignore
      }
      statusEl.textContent = "کلید از حافظه مرورگر پاک شد.";
      await Promise.allSettled(state.whales.eth.map((_, idx) => loadSingleEthWallet(idx)));
      renderBriefing();
    });
  }

  /* -------------------- 4. News via rss2json -------------------- */

  function stripHtml(html) {
    const div = document.createElement("div");
    div.innerHTML = html || "";
    return (div.textContent || div.innerText || "").replace(/\s+/g, " ").trim();
  }

  function computeNewsScore(title, snippet, pubDateMs) {
    const text = `${title} ${snippet}`;
    let score = 10;
    for (const kw of NEWS_KEYWORD_WEIGHTS) {
      if (kw.regex.test(text)) score += kw.weight;
    }
    const ageHours = Math.max(0, (Date.now() - pubDateMs) / (1000 * 60 * 60));
    const recencyBonus = Math.max(0, 35 - ageHours * 1.4);
    return Math.round(score + recencyBonus);
  }

  async function loadNews() {
    const results = await Promise.allSettled(
      NEWS_FEEDS.map(async (feed) => {
        const proxyUrl = `https://api.rss2json.com/v1/api.json?rss_url=${encodeURIComponent(feed.url)}`;
        const json = await fetchWithRetry(proxyUrl).then((r) => r.json());
        if (json.status !== "ok" || !Array.isArray(json.items)) {
          throw new Error(json.message || "خطا در تبدیل RSS");
        }
        return {
          source: feed.name,
          items: json.items.slice(0, 10).map((item) => {
            const pubDateMs = Date.parse(item.pubDate) || Date.now();
            const title = (item.title || "").trim();
            const snippet = stripHtml(item.description || "").slice(0, 180);
            return {
              source: feed.name,
              title,
              snippet,
              link: safeUrl(item.link),
              pubDateMs,
              score: computeNewsScore(title, snippet, pubDateMs)
            };
          })
        };
      })
    );

    const merged = [];
    const health = {};

    results.forEach((res, idx) => {
      const feedName = NEWS_FEEDS[idx].name;
      if (res.status === "fulfilled") {
        health[feedName] = "ok";
        merged.push(...res.value.items);
      } else {
        health[feedName] = "error";
      }
    });

    merged.sort((a, b) => b.score - a.score || b.pubDateMs - a.pubDateMs);

    state.news.items = merged;
    state.news.sourceHealth = health;
    state.news.loaded = true;

    renderNews();
    renderBriefing();
  }

  function renderNews() {
    const healthEl = document.getElementById("news-source-health");
    const errEl = document.getElementById("news-error");
    const listEl = document.getElementById("news-list");

    const healthBadges = NEWS_FEEDS.map((f) => {
      const st = state.news.sourceHealth[f.name];
      const cls = st === "ok" ? "badge-success" : st === "error" ? "badge-danger" : "badge-info";
      const icon = st === "ok" ? "●" : st === "error" ? "✕" : "…";
      return `<span class="badge ${cls}">${icon} ${escapeHtml(f.name)}</span>`;
    });
    healthEl.innerHTML = healthBadges.join("");

    const failedFeeds = NEWS_FEEDS.filter((f) => state.news.sourceHealth[f.name] === "error").map((f) => f.name);
    if (failedFeeds.length && state.news.items.length) {
      errEl.textContent = `برخی فیدها پاسخ ندادند (${failedFeeds.join("، ")})؛ اخبار سایر منابع بدون اختلال نمایش داده می‌شوند.`;
      errEl.classList.remove("hidden");
    } else if (state.news.loaded && !state.news.items.length) {
      errEl.textContent = "هیچ فید خبری از طریق api.rss2json.com قابل دریافت نبود (احتمال محدودیت سهمیه یا شبکه).";
      errEl.classList.remove("hidden");
    } else {
      errEl.classList.add("hidden");
    }

    const q = state.news.searchQuery.trim().toLowerCase();
    const filtered = state.news.items.filter((item) => {
      const matchSource = state.news.selectedSource === "ALL" || item.source === state.news.selectedSource;
      const matchQuery =
        !q ||
        item.title.toLowerCase().includes(q) ||
        item.snippet.toLowerCase().includes(q) ||
        item.source.toLowerCase().includes(q);
      return matchSource && matchQuery;
    });

    if (!filtered.length) {
      listEl.innerHTML = `<div class="empty-state">خبری مطابق با فیلتر یا جستجوی فعلی یافت نشد.</div>`;
      return;
    }

    listEl.innerHTML = filtered
      .slice(0, 24)
      .map((item) => {
        const importanceClass = item.score >= 55 ? "badge-danger" : item.score >= 38 ? "badge-warning" : "badge-info";
        return `
          <article class="news-item">
            <div>
              <div class="news-item-top">
                <span class="badge badge-info">${escapeHtml(item.source)}</span>
                <span class="badge ${importanceClass}">امتیاز اهمیت: ${item.score}</span>
              </div>
              <h3 class="news-title">
                <a href="${item.link}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>
              </h3>
              <p class="news-snippet">${escapeHtml(item.snippet)}</p>
            </div>
            <div class="news-footer">
              <span>زمان انتشار: ${formatPersianTime(item.pubDateMs)}</span>
              <a href="${item.link}" target="_blank" rel="noopener noreferrer">مطالعه منبع ↗</a>
            </div>
          </article>
        `;
      })
      .join("");
  }

  /* -------------------- 5. Rule-Based Persian Morning Briefing -------------------- */

  function renderBriefing() {
    const container = document.getElementById("briefing-content");
    const bullets = [];

    if (state.prices.btc && state.prices.eth) {
      const btc = state.prices.btc;
      const eth = state.prices.eth;
      const btcDir = btc.change24h >= 0 ? "رشد" : "افت";
      const ethDir = eth.change24h >= 0 ? "رشد" : "افت";
      const staleNote = state.prices.stale ? " (توجه: داده قیمت فعلاً قدیمی است)" : "";
      bullets.push(
        `<strong>وضعیت بازار:</strong> بیت‌کوین در محدوده <span class="num-ltr">${formatUSD(btc.price, 2)}</span> با ${btcDir} <span class="num-ltr">${formatPercent(btc.change24h)}</span> و اتریوم در سطح <span class="num-ltr">${formatUSD(eth.price, 2)}</span> با ${ethDir} <span class="num-ltr">${formatPercent(eth.change24h)}</span> معامله می‌شوند (منبع: ${escapeHtml(state.prices.source)})${staleNote}.`
      );
    } else {
      bullets.push(`<strong>وضعیت بازار:</strong> داده‌های زنده قیمت هنوز دریافت نشده یا در دسترس نیستند.`);
    }

    if (state.etf.liveRecords.length) {
      const latest = state.etf.liveRecords[state.etf.liveRecords.length - 1];
      const flowDir = latest.flowUsd >= 0 ? "ورود خالص سرمایه" : "خروج خالص سرمایه";
      bullets.push(
        `<strong>جریان ETF اسپات (${escapeHtml(latest.asset)}):</strong> آخرین رکورد زنده ثبت‌شده در تاریخ <span class="num-ltr">${escapeHtml(latest.date)}</span> نشان‌دهنده ${flowDir} به میزان <strong class="num-ltr">${formatMillions(latest.flowUsd, true)}</strong> است.`
      );
    } else {
      bullets.push(
        `<strong>جریان ETF اسپات:</strong> داده زنده ETF در حال حاضر به‌دلیل محدودیت CORS/بلاک از سمت مرورگر در دسترس نیست؛ برای تحلیل نهادی به منابع رسمی مراجعه کنید.`
      );
    }

    const activeBtc = state.whales.btc.filter((w) => w.status === "ok").length;
    const ethNeedsKey = state.whales.eth.some((w) => w.status === "needs_key");
    if (state.whales.alerts.length) {
      const topAlert = state.whales.alerts[0];
      bullets.push(
        `<strong>رادار نهنگ‌ها (هشدار فعال):</strong> تعداد ${state.whales.alerts.length} انتقال بزرگ (≥ 10M$) شناسایی شده است؛ شاخص‌ترین مورد مربوط به <strong>${escapeHtml(topAlert.walletLabel)}</strong> (${escapeHtml(topAlert.direction)} به ارزش <span class="num-ltr">${formatMillions(topAlert.txUsd)}</span>).`
      );
    } else {
      bullets.push(
        `<strong>رادار نهنگ‌ها:</strong> از ۶ ولت بیت‌کوین، ${activeBtc} ولت با موفقیت پایش شد و در ۳ تراکنش اخیر آن‌ها انتقال بزرگ بالای ۱۰ میلیون دلار ثبت نشده است.${
          ethNeedsKey ? " (ولت‌های اتریوم برای نمایش داده زنده به کلید شخصی Etherscan نیاز دارند.)" : ""
        }`
      );
    }

    if (state.news.items.length) {
      const topNews = state.news.items[0];
      bullets.push(
        `<strong>تیتر داغ خبری:</strong> مهم‌ترین خبر رصدشده از <strong>${escapeHtml(topNews.source)}</strong> (امتیاز ${topNews.score}): <span class="num-ltr">«${escapeHtml(topNews.title)}»</span>.`
      );
    } else if (state.news.loaded) {
      bullets.push(`<strong>اخبار:</strong> در حال حاضر هیچ فید خبری در دسترس نیست.`);
    }

    const nowText = formatPersianTime(Date.now());
    container.innerHTML = `
      <p><strong>خلاصه وضعیت در ساعت ${nowText}:</strong></p>
      <ul class="briefing-list">
        ${bullets.map((b) => `<li>${b}</li>`).join("")}
      </ul>
    `;
  }

  /* -------------------- Global Orchestrator & Timers -------------------- */

  function setGlobalStatus(mode, text) {
    const dot = document.getElementById("global-status-dot");
    const label = document.getElementById("global-status-text");
    dot.classList.remove("ok", "err");
    if (mode === "ok") dot.classList.add("ok");
    if (mode === "err") dot.classList.add("err");
    label.textContent = text;
  }

  async function refreshAll(forceFreshPrices = false) {
    if (state.timers.isRefreshing) return;
    state.timers.isRefreshing = true;
    setGlobalStatus("loading", "در حال همگام‌سازی زنده بخش‌ها...");

    const tasks = [
      loadPrices(forceFreshPrices),
      loadETF(),
      loadWhales(),
      loadNews()
    ];

    const settled = await Promise.allSettled(tasks);
    const hasHardFailure = settled.every((r) => r.status === "rejected");

    if (hasHardFailure) {
      setGlobalStatus("err", "خطا در دریافت داده‌ها");
    } else {
      setGlobalStatus("ok", `آخرین همگام‌سازی: ${formatPersianTime(Date.now())}`);
    }

    state.timers.isRefreshing = false;
    state.timers.autoRefreshRemaining = CONFIG.REFRESH_INTERVAL_SEC;
    renderBriefing();
  }

  function initControls() {
    // Manual refresh button with 60s cooldown
    const manualBtn = document.getElementById("manual-refresh-btn");
    manualBtn.addEventListener("click", () => {
      if (state.timers.manualCooldownRemaining > 0 || state.timers.isRefreshing) return;
      state.timers.manualCooldownRemaining = CONFIG.REFRESH_INTERVAL_SEC;
      updateRefreshButtonUI();
      refreshAll(true);
    });

    // ETF asset switch
    document.querySelectorAll("[data-etf-asset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const asset = btn.getAttribute("data-etf-asset");
        if (asset === state.etf.selectedAsset) return;
        state.etf.selectedAsset = asset;
        document.querySelectorAll("[data-etf-asset]").forEach((b) => b.classList.toggle("active", b === btn));
        loadETF();
      });
    });

    // ETF range switch
    document.querySelectorAll("[data-etf-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const range = Number(btn.getAttribute("data-etf-range"));
        if (range === state.etf.selectedRange) return;
        state.etf.selectedRange = range;
        document.querySelectorAll("[data-etf-range]").forEach((b) => b.classList.toggle("active", b === btn));
        renderETF();
      });
    });

    // News source filter
    document.querySelectorAll("[data-news-source]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.news.selectedSource = btn.getAttribute("data-news-source");
        document.querySelectorAll("[data-news-source]").forEach((b) => b.classList.toggle("active", b === btn));
        renderNews();
      });
    });

    // News text search
    const searchInput = document.getElementById("news-search-input");
    searchInput.addEventListener("input", (e) => {
      state.news.searchQuery = e.target.value;
      renderNews();
    });

    initEtherscanKeyControls();
  }

  function updateRefreshButtonUI() {
    const manualBtn = document.getElementById("manual-refresh-btn");
    if (state.timers.manualCooldownRemaining > 0) {
      manualBtn.disabled = true;
      manualBtn.textContent = `صبر کنید (${state.timers.manualCooldownRemaining}s)`;
    } else {
      manualBtn.disabled = false;
      manualBtn.textContent = "بروزرسانی الآن";
    }
  }

  function startScheduler() {
    const timerEl = document.getElementById("auto-refresh-timer");

    setInterval(() => {
      if (state.timers.manualCooldownRemaining > 0) {
        state.timers.manualCooldownRemaining -= 1;
        updateRefreshButtonUI();
      }

      if (!state.timers.isRefreshing) {
        state.timers.autoRefreshRemaining -= 1;
        if (state.timers.autoRefreshRemaining <= 0) {
          state.timers.autoRefreshRemaining = CONFIG.REFRESH_INTERVAL_SEC;
          refreshAll(true);
        }
      }

      timerEl.textContent = `${state.timers.autoRefreshRemaining}s`;
      updateStaleIndicator();
    }, 1000);
  }

  document.addEventListener("DOMContentLoaded", () => {
    initControls();
    renderWhales();
    startScheduler();
    refreshAll(false);
  });
})();

"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {
  buildAssistantAnswer,
  parseTimeWindow,
  classifyOutOfScope,
  summaryHasClearEvidenceForTicker,
  sanitizeHttpUrl,
  formatStampFull,
} = require("./site/app.js");

const SNAPSHOT_ISO = "2026-12-20T07:45:01+00:00"; // 14:45 20/12/2026 ICT
const NOW_DATE = new Date("2026-12-20T07:45:01+00:00");

const FIXTURE_REGISTRY = [
  {
    key: "us:NVDA",
    market: "us",
    symbol: "NVDA",
    exchange: "NASDAQ",
    name: "Nvidia",
    full_name: "NVIDIA Corporation",
    aliases: ["Nvidia", "NVIDIA Corporation"],
    ambiguous_symbol: false,
    ambiguous_aliases: [],
  },
  {
    key: "us:AMD",
    market: "us",
    symbol: "AMD",
    exchange: "NASDAQ",
    name: "AMD",
    full_name: "Advanced Micro Devices, Inc.",
    aliases: ["Advanced Micro Devices"],
    ambiguous_symbol: true,
    ambiguous_aliases: [],
  },
  {
    key: "vn:DCL",
    market: "vn",
    symbol: "DCL",
    exchange: "HOSE",
    name: "Dược Cửu Long",
    full_name: "Công ty Cổ phần Dược phẩm Cửu Long",
    aliases: ["Dược Cửu Long", "Dược phẩm Cửu Long"],
    ambiguous_symbol: true,
    ambiguous_aliases: [],
  },
  {
    key: "vn:FPT",
    market: "vn",
    symbol: "FPT",
    exchange: "HOSE",
    name: "FPT",
    full_name: "Công ty Cổ phần FPT",
    aliases: ["Tập đoàn FPT", "CTCP FPT"],
    ambiguous_symbol: true,
    ambiguous_aliases: [],
  },
  {
    key: "vn:PNJ",
    market: "vn",
    symbol: "PNJ",
    exchange: "HOSE",
    name: "PNJ",
    full_name: "Công ty Cổ phần Vàng bạc Đá quý Phú Nhuận",
    aliases: ["Vàng bạc Đá quý Phú Nhuận"],
    ambiguous_symbol: true,
    ambiguous_aliases: [],
  },
  {
    key: "vn:VNM",
    market: "vn",
    symbol: "VNM",
    exchange: "HOSE",
    name: "Vinamilk",
    full_name: "Công ty Cổ phần Sữa Việt Nam",
    aliases: ["Vinamilk", "Sữa Việt Nam"],
    ambiguous_symbol: true,
    ambiguous_aliases: [],
  },
  {
    key: "vn:ABC",
    market: "vn",
    symbol: "ABC",
    exchange: "HOSE",
    name: "ABC Việt Nam",
    full_name: "Công ty Cổ phần ABC Việt Nam",
    aliases: ["ABC Việt Nam"],
    ambiguous_symbol: true,
    ambiguous_aliases: [],
  },
  {
    key: "us:ABC",
    market: "us",
    symbol: "ABC",
    exchange: "NASDAQ",
    name: "ABC Corp",
    full_name: "ABC Corporation",
    aliases: ["ABC Corp"],
    ambiguous_symbol: true,
    ambiguous_aliases: [],
  },
];

const FIXTURE_ARTICLES = [
  {
    title: "NVDA-1: Nghị sĩ Mỹ nắm cổ phiếu Nvidia",
    url: "https://example.com/nvda-1",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-19T01:32:35+00:00",
    summary: "Tổng giá trị cổ phiếu Nvidia nhóm 9 nghị sĩ kê khai từ 1,5 đến 7 triệu USD.",
    tickers: ["us:NVDA"],
  },
  {
    title: "NVDA-2: Cập nhật kết quả kinh doanh Nvidia",
    url: "https://example.com/nvda-2",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-18T02:00:00+00:00",
    summary: "Nvidia công bố doanh thu tăng mạnh trong quý.",
    tickers: ["us:NVDA"],
  },
  {
    title: "NVDA-3: Nvidia phục hồi 3,4%",
    url: "https://example.com/nvda-3",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-17T03:40:05+00:00",
    summary: "Cổ phiếu Nvidia phục hồi 3,4%, đạt hơn 123 USD/cổ phiếu.",
    tickers: ["us:NVDA"],
  },
  {
    title: "NVDA-4: Cổ phiếu Nvidia giảm hơn 3%",
    url: "https://example.com/nvda-4",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-16T01:42:54+00:00",
    summary: "Cổ phiếu Nvidia giảm hơn 3% trong phiên.",
    tickers: ["us:NVDA"],
  },
  {
    title: "DCL-1: Nhà đầu tư bắt đáy cổ phiếu Dược Cửu Long",
    url: "https://example.com/dcl-1",
    publisher: "VnExpress",
    market: "vn",
    published_at: "2026-12-18T08:34:43+00:00",
    summary: "Mã DCL lập tức tăng 6,9% lên mức cao nhất phiên.",
    tickers: ["vn:DCL"],
  },
  {
    title: "PNJ-1: Tin PNJ chỉ có tiêu đề (null summary)",
    url: "https://example.com/pnj-1",
    publisher: "VnExpress",
    market: "vn",
    published_at: "2026-12-19T17:13:43+00:00",
    summary: null,
    tickers: ["vn:PNJ"],
  },
  {
    title: "VNM-1: Tin Vinamilk thiếu key summary",
    url: "https://example.com/vnm-1",
    publisher: "VnEconomy",
    market: "vn",
    published_at: "2026-12-19T10:00:00+00:00",
    tickers: ["vn:VNM"],
  },
  {
    title: "ABC-VN: Tin ABC Việt Nam",
    url: "https://example.com/abc-vn",
    publisher: "VnExpress",
    market: "vn",
    published_at: "2026-12-19T08:00:00+00:00",
    summary: "ABC Việt Nam mở rộng nhà máy mới.",
    tickers: ["vn:ABC"],
  },
  {
    title: "ABC-US: Tin ABC Corp",
    url: "https://example.com/abc-us",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-19T09:00:00+00:00",
    summary: "ABC Corp công bố hợp đồng cung ứng.",
    tickers: ["us:ABC"],
  },
];

function ask(query, overrides = {}) {
  return buildAssistantAnswer(query, {
    registry: FIXTURE_REGISTRY,
    allArticles: FIXTURE_ARTICLES,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
    ...overrides,
  });
}

test("Case 1 & 2: NVDA returns top 3 newest with exact matching URLs and snapshot stamp", () => {
  const res = ask("NVDA có tin gì mới?");
  assert.equal(res.status, "answered");
  assert.equal(res.meta, "Hiển thị 3/4 tin mới nhất");
  assert.deepEqual(
    res.items.map((x) => x.safeUrl),
    ["https://example.com/nvda-1", "https://example.com/nvda-2", "https://example.com/nvda-3"]
  );
  assert.ok(res.items.every((x) => x.showSummary === true));
  assert.ok(res.snapshotLine.includes("20/12/2026 · 14:45 (ICT)"));
});

test("Case 3 & 4: Dược Cửu Long with and without diacritics returns identical DCL-1", () => {
  const accented = ask("Dược Cửu Long có tin gì trong 3 ngày qua?");
  const plain = ask("duoc cuu long co tin gi trong 3 ngay qua?");
  assert.equal(accented.status, "answered");
  assert.equal(plain.status, "answered");
  assert.equal(accented.ticker.key, "vn:DCL");
  assert.equal(plain.ticker.key, "vn:DCL");
  assert.equal(accented.items.length, 1);
  assert.equal(plain.items.length, 1);
  assert.equal(accented.items[0].safeUrl, "https://example.com/dcl-1");
  assert.equal(plain.items[0].safeUrl, accented.items[0].safeUrl);
  assert.equal(formatStampFull(accented.items[0].published_at), "18/12/2026 · 15:34");
  assert.equal(accented.items[0].showSummary, true);
});

test("Case 5: Dược Cửu Long today returns valid_no_news and does not pull DCL-1", () => {
  const res = ask("Dược Cửu Long có tin gì hôm nay?");
  assert.equal(res.status, "valid_no_news");
  assert.equal(res.items.length, 0);
  assert.ok(res.message.includes("DCL (HOSE)"));
  assert.ok(res.message.includes("hôm nay (theo giờ Việt Nam)"));
  assert.ok(res.snapshotLine.includes("20/12/2026 · 14:45 (ICT)"));
});

test("Case 6: FPT valid ticker with no news", () => {
  const res = ask("FPT có tin gì mới?");
  assert.equal(res.status, "valid_no_news");
  assert.ok(res.message.includes("FPT (HOSE)"));
});

test("Case 7 & near-miss: XYZ and NVD return unsupported_ticker, never auto-pick NVDA", () => {
  const xyz = ask("XYZ có tin gì mới?");
  assert.equal(xyz.status, "unsupported_ticker");
  assert.ok(xyz.message.includes("XYZ"));

  const nvd = ask("NVD có tin gì mới?");
  assert.equal(nvd.status, "unsupported_ticker");
  assert.ok(nvd.message.includes("NVD"));
});

test("Case 8: Duplicate symbol ABC asks user to choose and keeps 3-day timeWindow", () => {
  const res = ask("ABC có tin gì trong 3 ngày qua?");
  assert.equal(res.status, "ambiguous");
  assert.equal(res.candidates.length, 2);
  assert.equal(res.timeWindow.requestedLabel, "3 ngày qua");

  const vnPick = ask("ABC có tin gì trong 3 ngày qua?", {
    selectedTickerKey: "vn:ABC",
    forcedTimeWindow: res.timeWindow,
  });
  assert.equal(vnPick.status, "answered");
  assert.equal(vnPick.items.length, 1);
  assert.equal(vnPick.items[0].safeUrl, "https://example.com/abc-vn");

  const usPick = ask("ABC có tin gì trong 3 ngày qua?", {
    selectedTickerKey: "us:ABC",
    forcedTimeWindow: res.timeWindow,
  });
  assert.equal(usPick.status, "answered");
  assert.equal(usPick.items.length, 1);
  assert.equal(usPick.items[0].safeUrl, "https://example.com/abc-us");
});

test("Section 8.2: Two distinct entities in one question ask user to choose and keep timeWindow", () => {
  const res = ask("NVDA và DCL có tin gì trong 3 ngày qua?");
  assert.equal(res.status, "ambiguous");
  const keys = res.candidates.map((c) => c.key).sort();
  assert.deepEqual(keys, ["us:NVDA", "vn:DCL"]);
  assert.equal(res.timeWindow.requestedLabel, "3 ngày qua");

  const picked = ask("NVDA và DCL có tin gì trong 3 ngày qua?", {
    selectedTickerKey: "vn:DCL",
    forcedTimeWindow: res.timeWindow,
  });
  assert.equal(picked.status, "answered");
  assert.equal(picked.items[0].safeUrl, "https://example.com/dcl-1");
});

test("Case 9: Null or missing summary shows title and link without summary", () => {
  const pnj = ask("PNJ có tin gì?");
  assert.equal(pnj.status, "answered");
  assert.equal(pnj.items[0].showSummary, false);
  assert.equal(pnj.items[0].summary, null);
  assert.equal(pnj.items[0].safeUrl, "https://example.com/pnj-1");

  const vnm = ask("VNM có tin gì?");
  assert.equal(vnm.status, "answered");
  assert.equal(vnm.items[0].showSummary, false);
  assert.equal(vnm.items[0].summary, null);
  assert.equal(vnm.items[0].safeUrl, "https://example.com/vnm-1");
});

test("Section 8.3: Summary talking about another ticker is suppressed", () => {
  const articles = [
    {
      title: "Nvidia công bố chiến lược AI mới",
      url: "https://example.com/nvda-other-summary",
      publisher: "VnEconomy",
      market: "us",
      published_at: "2026-12-19T05:00:00+00:00",
      summary: "Ở chiều ngược lại, cổ phiếu AMD giảm 2% trong phiên tối qua.",
      tickers: ["us:NVDA"],
    },
  ];
  const res = ask("NVDA có tin gì?", { allArticles: articles });
  assert.equal(res.status, "answered");
  assert.equal(res.items.length, 1);
  assert.equal(res.items[0].showSummary, false);
  assert.equal(res.items[0].summary, null);
  assert.equal(res.items[0].title, "Nvidia công bố chiến lược AI mới");
  assert.equal(res.items[0].safeUrl, "https://example.com/nvda-other-summary");
});

test("Section 8.3: Invalid URLs are excluded via new URL check", () => {
  assert.equal(sanitizeHttpUrl("javascript:alert(1)"), null);
  assert.equal(sanitizeHttpUrl("/relative/path"), null);
  assert.equal(sanitizeHttpUrl(""), null);
  assert.equal(sanitizeHttpUrl("https://example.com/ok"), "https://example.com/ok");

  const articles = [
    {
      title: "Bad JS link",
      url: "javascript:alert(1)",
      publisher: "VnEconomy",
      market: "us",
      published_at: "2026-12-19T05:00:00+00:00",
      summary: "Nvidia bad link",
      tickers: ["us:NVDA"],
    },
    {
      title: "Valid link",
      url: "https://example.com/valid",
      publisher: "VnEconomy",
      market: "us",
      published_at: "2026-12-19T04:00:00+00:00",
      summary: "Nvidia valid link",
      tickers: ["us:NVDA"],
    },
  ];
  const res = ask("NVDA có tin gì?", { allArticles: articles });
  assert.equal(res.items.length, 1);
  assert.equal(res.items[0].safeUrl, "https://example.com/valid");
});

test("Case 10: > 7 days window is clamped and reports coverage note", () => {
  const res30 = ask("NVDA có tin gì trong 30 ngày qua?");
  assert.equal(res30.status, "answered");
  assert.equal(res30.timeWindow.clamped, true);
  assert.ok(res30.coverageNote.includes("7 ngày"));

  const resMonth = ask("NVDA có tin gì trong 1 tháng qua?");
  assert.equal(resMonth.status, "answered");
  assert.equal(resMonth.timeWindow.clamped, true);
  assert.ok(resMonth.coverageNote.includes("7 ngày"));
});

test("Section 8.1: ICT midnight boundary when snapshot is from previous day", () => {
  const nowAfterMidnight = new Date("2026-12-20T17:30:00+00:00"); // 00:30 21/12/2026 ICT
  const snapshotBeforeMidnight = "2026-12-20T16:50:00+00:00"; // 23:50 20/12/2026 ICT
  const articles = [
    {
      title: "NVDA late night 20/12 ICT",
      url: "https://example.com/nvda-20dec",
      publisher: "VnEconomy",
      market: "us",
      published_at: "2026-12-20T16:30:00+00:00", // 23:30 20/12/2026 ICT
      summary: "Nvidia giao dịch tích cực.",
      tickers: ["us:NVDA"],
    },
  ];

  const today = ask("NVDA có tin gì hôm nay?", {
    nowDate: nowAfterMidnight,
    snapshotUpdatedAt: snapshotBeforeMidnight,
    allArticles: articles,
  });
  assert.equal(today.status, "valid_no_news");
  assert.equal(today.timeWindow.noOverlap, true);
  assert.ok(today.coverageNote.includes("chưa có dữ liệu"));

  const yesterday = ask("NVDA có tin gì hôm qua?", {
    nowDate: nowAfterMidnight,
    snapshotUpdatedAt: snapshotBeforeMidnight,
    allArticles: articles,
  });
  assert.equal(yesterday.status, "answered");
  assert.equal(yesterday.items.length, 1);
  assert.equal(yesterday.items[0].safeUrl, "https://example.com/nvda-20dec");
});

test("Section 8.1: Future-dated articles are never returned (no +15m build tolerance)", () => {
  const articles = [
    {
      title: "Future article +5m",
      url: "https://example.com/nvda-future",
      publisher: "VnEconomy",
      market: "us",
      published_at: "2026-12-20T07:50:01+00:00", // 5 min after snapshot & now
      summary: "Nvidia trong tương lai.",
      tickers: ["us:NVDA"],
    },
  ];
  const res = ask("NVDA có tin gì mới?", { allArticles: articles });
  assert.equal(res.status, "valid_no_news");
  assert.equal(res.items.length, 0);
});

test("Section 8.1: Invalid, conflicting, absolute date, and calendar week expressions", () => {
  assert.equal(ask("NVDA có tin gì trong 0 ngày qua?").status, "invalid_time");
  assert.equal(ask("NVDA có tin gì trong 1,5 ngày qua?").status, "invalid_time");
  assert.equal(ask("NVDA có tin gì hôm nay và 3 ngày qua?").status, "invalid_time");
  assert.equal(ask("NVDA có tin gì ngày 18/12?").status, "invalid_time");

  const week = ask("NVDA có tin gì tuần này?");
  assert.equal(week.status, "invalid_time");
  assert.ok(week.message.includes("7 ngày qua"));
});

test("Section 8.1: Missing or invalid snapshot metadata warns without claiming full coverage", () => {
  const tw = parseTimeWindow("NVDA có tin gì trong 3 ngày qua?", NOW_DATE, "not-a-date");
  assert.equal(tw.snapshotKnown, false);
  assert.ok(tw.snapshotLine.includes("không xác định"));
  assert.ok(tw.coverageNote.includes("không thể đảm bảo độ phủ"));

  const res = ask("NVDA có tin gì?", { snapshotUpdatedAt: null });
  assert.ok(res.snapshotLine.includes("không xác định"));
  assert.ok(res.coverageNote.includes("không thể đảm bảo độ phủ"));
});

test("Case 11 & Section 8.2: Out-of-scope vs legitimate news with 'chốt lời' / 'hợp đồng'", () => {
  assert.equal(ask("Có nên mua NVDA lúc này không?").status, "out_of_scope");
  assert.equal(ask("Dự báo giá FPT tuần tới").status, "out_of_scope");
  assert.equal(ask("Thời tiết hôm nay?").status, "out_of_scope");
  assert.equal(ask("Tranh chấp hợp đồng FPT").status, "out_of_scope");
  assert.equal(ask("xin chào").status, "out_of_scope");

  assert.equal(classifyOutOfScope("FPT có tin hợp đồng mới không?"), false);
  assert.equal(classifyOutOfScope("DCL có tin cổ phiếu chốt lời không?"), false);

  const contractNews = ask("FPT có tin hợp đồng mới không?");
  assert.equal(contractNews.status, "valid_no_news");

  const profitTakingNews = ask("DCL có tin cổ phiếu chốt lời không?");
  assert.equal(profitTakingNews.status, "answered");
  assert.equal(profitTakingNews.ticker.key, "vn:DCL");
});

test("Section 8.2: Overlapping longer alias matches cleanly once", () => {
  const res = ask("Công ty Cổ phần Dược phẩm Cửu Long có tin gì?");
  assert.equal(res.status, "answered");
  assert.equal(res.ticker.key, "vn:DCL");
});

const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function createFrozenDate(fixedDate) {
  const RealDate = Date;
  const fixedMs = fixedDate.getTime();
  function FrozenDate(...args) {
    if (!new.target) {
      return new RealDate(fixedMs).toString();
    }
    if (args.length === 0) {
      return new RealDate(fixedMs);
    }
    return new RealDate(...args);
  }
  FrozenDate.prototype = RealDate.prototype;
  FrozenDate.now = () => fixedMs;
  FrozenDate.parse = RealDate.parse;
  FrozenDate.UTC = RealDate.UTC;
  return FrozenDate;
}

function createMockDomEnvironment() {
  function makeEl(tag, id) {
    const listeners = {};
    return {
      tagName: (tag || "div").toUpperCase(),
      id: id || "",
      className: "",
      textContent: "",
      value: "",
      hidden: false,
      children: [],
      attrs: {},
      get firstChild() {
        return this.children[0] || null;
      },
      appendChild(child) {
        this.children.push(child);
        return child;
      },
      removeChild(child) {
        this.children = this.children.filter((x) => x !== child);
        return child;
      },
      setAttribute(k, v) {
        this.attrs[k] = v;
      },
      addEventListener(type, fn) {
        if (!listeners[type]) listeners[type] = [];
        listeners[type].push(fn);
      },
      dispatch(type, ev = {}) {
        for (const fn of listeners[type] || []) {
          fn({ preventDefault() {}, ...ev });
        }
      },
      focus() {},
    };
  }

  function collectText(node) {
    return (node.textContent || "") + node.children.map(collectText).join(" ");
  }

  const els = {
    "ticker-search-form": makeEl("form", "ticker-search-form"),
    "ticker-search-input": makeEl("input", "ticker-search-input"),
    "ticker-search-clear": makeEl("button", "ticker-search-clear"),
    "search-results": makeEl("div", "search-results"),
    "bulletin-markets": makeEl("div", "bulletin-markets"),
    "assistant-form": makeEl("form", "assistant-form"),
    "assistant-input": makeEl("input", "assistant-input"),
    "assistant-clear": makeEl("button", "assistant-clear"),
    "assistant-output": makeEl("div", "assistant-output"),
  };
  els["search-results"].hidden = true;
  els["ticker-search-clear"].hidden = true;
  els["assistant-output"].hidden = true;
  els["assistant-clear"].hidden = true;

  let resolveBulletin;
  let resolveTickers;
  const bulletinPromise = new Promise((res) => {
    resolveBulletin = res;
  });
  const tickersPromise = new Promise((res) => {
    resolveTickers = res;
  });

  const code = fs.readFileSync(path.join(__dirname, "site", "app.js"), "utf8");
  const sandbox = {
    Date: createFrozenDate(NOW_DATE),
    Intl,
    URL,
    Promise,
    Set,
    Map,
    Array,
    Object,
    String,
    Number,
    Boolean,
    RegExp,
    Error,
    document: {
      getElementById: (id) => els[id] || null,
      createElement: (tag) => makeEl(tag),
      createTextNode: (text) => {
        const n = makeEl("#text");
        n.textContent = text;
        return n;
      },
    },
    fetch: (url) => (String(url).includes("bulletin.json") ? bulletinPromise : tickersPromise),
  };
  vm.runInNewContext(code, sandbox);

  return { els, collectText, resolveBulletin, resolveTickers };
}

test("Section 8.4: Submitting during load processes after fetch resolves", async () => {
  const env = createMockDomEnvironment();
  env.els["assistant-input"].value = "NVDA có tin gì mới?";
  env.els["assistant-form"].dispatch("submit");
  assert.ok(env.collectText(env.els["assistant-output"]).includes("Đang tải dữ liệu bản tin"));

  env.resolveBulletin({
    ok: true,
    json: async () => ({ updated_at: SNAPSHOT_ISO, articles: { vn: [], us: FIXTURE_ARTICLES.slice(0, 1) } }),
  });
  env.resolveTickers({ ok: true, json: async () => FIXTURE_REGISTRY });
  await new Promise((r) => setTimeout(r, 20));

  const out = env.collectText(env.els["assistant-output"]);
  assert.ok(out.includes("NVDA · Nvidia"));
  assert.ok(out.includes("NVDA-1"));
});

test("Section 8.4: Clicking Clear while loading cancels queued question", async () => {
  const env = createMockDomEnvironment();
  env.els["assistant-input"].value = "NVDA có tin gì mới?";
  env.els["assistant-form"].dispatch("submit");
  assert.ok(env.collectText(env.els["assistant-output"]).includes("Đang tải dữ liệu bản tin"));

  env.els["assistant-clear"].dispatch("click");
  assert.equal(env.els["assistant-output"].hidden, true);
  assert.equal(env.els["assistant-input"].value, "");

  env.resolveBulletin({
    ok: true,
    json: async () => ({ updated_at: SNAPSHOT_ISO, articles: { vn: [], us: FIXTURE_ARTICLES.slice(0, 1) } }),
  });
  env.resolveTickers({ ok: true, json: async () => FIXTURE_REGISTRY });
  await new Promise((r) => setTimeout(r, 20));

  assert.equal(env.els["assistant-output"].hidden, true);
  assert.equal(env.collectText(env.els["assistant-output"]).trim(), "");
});

test("Case 12: bulletin.json HTTP 500 keeps bulletin visible and reports error in both panels", async () => {
  const env = createMockDomEnvironment();
  env.resolveBulletin({ ok: false, status: 500, json: async () => ({}) });
  env.resolveTickers({ ok: true, json: async () => FIXTURE_REGISTRY });
  await new Promise((r) => setTimeout(r, 20));

  assert.equal(env.els["bulletin-markets"].hidden, false);
  assert.ok(env.collectText(env.els["search-results"]).includes("Không thể tải dữ liệu tìm kiếm"));

  env.els["assistant-input"].value = "NVDA có tin gì mới?";
  env.els["assistant-form"].dispatch("submit");
  assert.ok(env.collectText(env.els["assistant-output"]).includes("Không thể tải dữ liệu hỏi đáp"));
});

test("Case 12: tickers.json HTTP 404 keeps bulletin visible and reports error in both panels", async () => {
  const env = createMockDomEnvironment();
  env.resolveBulletin({
    ok: true,
    json: async () => ({ updated_at: SNAPSHOT_ISO, articles: { vn: [], us: [] } }),
  });
  env.resolveTickers({ ok: false, status: 404, json: async () => ({}) });
  await new Promise((r) => setTimeout(r, 20));

  assert.equal(env.els["bulletin-markets"].hidden, false);
  assert.ok(env.collectText(env.els["search-results"]).includes("Không thể tải dữ liệu tìm kiếm"));

  env.els["assistant-input"].value = "NVDA có tin gì mới?";
  env.els["assistant-form"].dispatch("submit");
  assert.ok(env.collectText(env.els["assistant-output"]).includes("Không thể tải dữ liệu hỏi đáp"));
});

test("Regression 1: Price lookup questions (accented & unaccented) are rejected with clear guidance", () => {
  const accented = ask("Giá NVDA bao nhiêu?");
  assert.equal(accented.status, "out_of_scope");
  assert.equal(accented.items, undefined);
  assert.ok(accented.title.includes("giá"));
  assert.ok(accented.message.includes("chưa hỗ trợ tra giá"));
  assert.ok(accented.message.includes("NVDA có tin gì mới?"));

  const unaccented = ask("gia nvda bao nhieu?");
  assert.equal(unaccented.status, "out_of_scope");
  assert.equal(unaccented.items, undefined);
  assert.ok(unaccented.message.includes("chưa hỗ trợ tra giá"));

  const otherPrice = ask("Giá cổ phiếu Nvidia hiện tại bao nhiêu?");
  assert.equal(otherPrice.status, "out_of_scope");
  assert.equal(otherPrice.items, undefined);

  const checkPrice = ask("Xem giá FPT");
  assert.equal(checkPrice.status, "out_of_scope");
  assert.equal(checkPrice.items, undefined);

  // Control: asking for news ABOUT a stock price drop must stay valid!
  const newsControl = ask("NVDA có tin gì về việc giá cổ phiếu giảm?");
  assert.equal(newsControl.status, "answered");
  assert.equal(newsControl.ticker.key, "us:NVDA");
  assert.equal(newsControl.items.length, 3);

  const newsControlPlain = ask("nvda co tin gi ve viec gia co phieu giam?");
  assert.equal(newsControlPlain.status, "answered");
  assert.equal(newsControlPlain.ticker.key, "us:NVDA");
});

test("Regression 2: Ambiguous alias 'Amazon' requires directly attached company/stock context", () => {
  const amzn = {
    key: "us:AMZN",
    market: "us",
    symbol: "AMZN",
    exchange: "NASDAQ",
    name: "Amazon",
    full_name: "Amazon.com, Inc.",
    aliases: ["Amazon.com", "Amazon Inc", "Amazon.com, Inc."],
    ambiguous_symbol: false,
    ambiguous_aliases: ["Amazon"],
  };
  const nvda = FIXTURE_REGISTRY.find((t) => t.key === "us:NVDA");
  const reg = [...FIXTURE_REGISTRY, amzn];

  const rainforest = {
    title: "Tin thời sự môi trường liên quan AMZN",
    url: "https://example.com/amzn-rainforest",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-19T05:00:00+00:00",
    summary: "Rừng Amazon đối mặt mùa khô kỷ lục.",
    tickers: ["us:AMZN"],
  };
  const financeElsewhere = {
    title: "Tin tổng hợp AMZN",
    url: "https://example.com/amzn-elsewhere",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-19T04:00:00+00:00",
    summary: "Doanh thu quý tăng mạnh nhưng rừng Amazon đối mặt mùa khô kỷ lục.",
    tickers: ["us:AMZN"],
  };
  const validStock = {
    title: "Cổ phiếu AMZN tăng điểm",
    url: "https://example.com/amzn-stock",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-19T06:00:00+00:00",
    summary: "Cổ phiếu Amazon tăng sau khi công ty công bố doanh thu.",
    tickers: ["us:AMZN"],
  };

  assert.equal(summaryHasClearEvidenceForTicker(rainforest, amzn, reg), false);
  assert.equal(summaryHasClearEvidenceForTicker(financeElsewhere, amzn, reg), false);
  assert.equal(summaryHasClearEvidenceForTicker(validStock, amzn, reg), true);

  // Unambiguous name like Nvidia still passes without prefix context
  assert.equal(
    summaryHasClearEvidenceForTicker({ summary: "Nvidia công bố doanh thu quý tăng mạnh." }, nvda, reg),
    true
  );

  // End-to-end check: rainforest article stays in results with title + link, summary omitted
  const res = ask("AMZN có tin gì mới?", {
    registry: reg,
    allArticles: [rainforest, validStock],
  });
  assert.equal(res.status, "answered");
  assert.equal(res.items.length, 2);

  const stockItem = res.items.find((i) => i.safeUrl === "https://example.com/amzn-stock");
  const forestItem = res.items.find((i) => i.safeUrl === "https://example.com/amzn-rainforest");
  assert.ok(stockItem);
  assert.equal(stockItem.showSummary, true);
  assert.equal(stockItem.summary, "Cổ phiếu Amazon tăng sau khi công ty công bố doanh thu.");

  assert.ok(forestItem);
  assert.equal(forestItem.title, "Tin thời sự môi trường liên quan AMZN");
  assert.equal(forestItem.safeUrl, "https://example.com/amzn-rainforest");
  assert.equal(forestItem.showSummary, false);
  assert.equal(forestItem.summary, null);
});

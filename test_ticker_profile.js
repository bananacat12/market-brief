"use strict";

const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const assert = require("node:assert/strict");

const {
  buildProfileUrl,
  parseProfileParams,
  resolveProfileTicker,
  selectProfileArticles,
  buildTickerProfile,
  buildAssistantAnswer,
} = require("./site/app.js");

const SNAPSHOT_ISO = "2026-12-20T15:00:00+00:00"; // 22:00 20/12/2026 ICT
const SNAPSHOT_MS = Date.parse(SNAPSHOT_ISO);
const DAY_MS = 24 * 3600 * 1000;
const NOW_DATE = new Date("2026-12-20T15:00:00+00:00");

const FIXTURE_REGISTRY = [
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
    title: "NVDA newest (with summary)",
    url: "https://vneconomy.vn/nvda-newest.htm",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-20T14:00:00+00:00",
    summary: "Cổ phiếu Nvidia tăng mạnh sau báo cáo doanh thu.",
    tickers: ["us:NVDA"],
  },
  {
    title: "NVDA boundary exact snapshot",
    url: "https://vneconomy.vn/nvda-at-snapshot.htm",
    publisher: "VnEconomy",
    market: "us",
    published_at: SNAPSHOT_ISO,
    summary: "Nvidia công bố hợp tác trung tâm dữ liệu mới.",
    tickers: ["us:NVDA"],
  },
  {
    title: "NVDA boundary exact 7 days ago",
    url: "https://vneconomy.vn/nvda-at-7d.htm",
    publisher: "VnEconomy",
    market: "us",
    published_at: new Date(SNAPSHOT_MS - 7 * DAY_MS).toISOString(),
    summary: "Cổ phiếu Nvidia dẫn dắt nhóm bán dẫn.",
    tickers: ["us:NVDA"],
  },
  {
    title: "NVDA too old (7d + 1ms)",
    url: "https://vneconomy.vn/nvda-too-old.htm",
    publisher: "VnEconomy",
    market: "us",
    published_at: new Date(SNAPSHOT_MS - 7 * DAY_MS - 1).toISOString(),
    summary: "Bài quá hạn 7 ngày.",
    tickers: ["us:NVDA"],
  },
  {
    title: "NVDA future (snapshot + 1ms)",
    url: "https://vneconomy.vn/nvda-future.htm",
    publisher: "VnEconomy",
    market: "us",
    published_at: new Date(SNAPSHOT_MS + 1).toISOString(),
    summary: "Bài tương lai so với mốc snapshot.",
    tickers: ["us:NVDA"],
  },
  {
    title: "NVDA invalid javascript URL",
    url: "javascript:alert(1)",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-20T12:00:00+00:00",
    summary: "Không được hiển thị.",
    tickers: ["us:NVDA"],
  },
  {
    title: "NVDA relative invalid URL",
    url: "/relative/path.htm",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-20T12:00:00+00:00",
    tickers: ["us:NVDA"],
  },
  {
    title: "NVDA 4th valid (empty summary)",
    url: "https://vneconomy.vn/nvda-empty-summary.htm",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-18T10:00:00+00:00",
    summary: "   ",
    tickers: ["us:NVDA"],
  },
  {
    title: "DCL null summary",
    url: "https://vnexpress.net/dcl-null.html",
    publisher: "VnExpress",
    market: "vn",
    published_at: "2026-12-19T08:30:00+00:00",
    summary: null,
    tickers: ["vn:DCL"],
  },
  {
    title: "DCL missing summary key",
    url: "https://vnexpress.net/dcl-missing-summary.html",
    publisher: "VnExpress",
    market: "vn",
    published_at: "2026-12-18T08:30:00+00:00",
    tickers: ["vn:DCL"],
  },
  {
    title: "DCL duplicate URL should collapse",
    url: "https://vnexpress.net/dcl-null.html",
    publisher: "VnExpress",
    market: "vn",
    published_at: "2026-12-19T08:30:00+00:00",
    summary: "Bản trùng URL.",
    tickers: ["vn:DCL"],
  },
  {
    title: "ABC VN article",
    url: "https://vnexpress.net/abc-vn.html",
    publisher: "VnExpress",
    market: "vn",
    published_at: "2026-12-19T07:00:00+00:00",
    summary: "ABC Việt Nam mở rộng nhà máy.",
    tickers: ["vn:ABC"],
  },
  {
    title: "ABC US article",
    url: "https://vneconomy.vn/abc-us.htm",
    publisher: "VnEconomy",
    market: "us",
    published_at: "2026-12-19T09:00:00+00:00",
    summary: "ABC Corp ký hợp đồng cung ứng.",
    tickers: ["us:ABC"],
  },
  {
    title: "Legacy article missing tickers field",
    url: "https://vneconomy.vn/legacy.htm",
    publisher: "VnEconomy",
    market: "vn",
    published_at: "2026-12-19T05:00:00+00:00",
    summary: "Bài cũ không có trường tickers.",
  },
];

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

function createProfileDomEnvironment(searchString, options = {}) {
  function makeEl(tag, id) {
    const listeners = {};
    const attrs = {};
    const node = {
      tagName: String(tag || "div").toUpperCase(),
      id: id || "",
      className: "",
      textContent: "",
      value: "",
      placeholder: "",
      hidden: false,
      href: "",
      target: "",
      rel: "",
      type: "",
      children: [],
      focused: false,
      scrolled: false,
      get firstChild() {
        return node.children[0] || null;
      },
      appendChild(child) {
        node.children.push(child);
        return child;
      },
      removeChild(child) {
        const idx = node.children.indexOf(child);
        if (idx >= 0) {
          node.children.splice(idx, 1);
        }
        return child;
      },
      setAttribute(name, val) {
        attrs[name] = String(val);
      },
      getAttribute(name) {
        return attrs[name] !== undefined ? attrs[name] : null;
      },
      addEventListener(type, fn) {
        if (!listeners[type]) {
          listeners[type] = [];
        }
        listeners[type].push(fn);
      },
      dispatch(type, ev = {}) {
        for (const fn of listeners[type] || []) {
          fn({ preventDefault() {}, ...ev });
        }
      },
      focus() {
        node.focused = true;
      },
      scrollIntoView() {
        node.scrolled = true;
      },
    };
    return node;
  }

  function collectText(node) {
    return (node.textContent || "") + node.children.map(collectText).join(" ");
  }

  function findById(node, targetId) {
    if (node.id === targetId) {
      return node;
    }
    for (const child of node.children) {
      const found = findById(child, targetId);
      if (found) {
        return found;
      }
    }
    return null;
  }

  function findAll(node, predicate, acc = []) {
    if (predicate(node)) {
      acc.push(node);
    }
    for (const child of node.children) {
      findAll(child, predicate, acc);
    }
    return acc;
  }

  const els = {
    "ticker-profile": makeEl("section", "ticker-profile"),
    "assistant-panel": makeEl("section", "assistant-panel"),
    "assistant-form": makeEl("form", "assistant-form"),
    "assistant-context": makeEl("div", "assistant-context"),
    "assistant-input": makeEl("input", "assistant-input"),
    "assistant-clear": makeEl("button", "assistant-clear"),
    "assistant-output": makeEl("div", "assistant-output"),
  };
  els["assistant-context"].hidden = true;
  els["assistant-clear"].hidden = true;
  els["assistant-output"].hidden = true;
  els["assistant-input"].placeholder = "Default placeholder";

  const replacedUrls = [];
  const doc = {
    title: "Initial",
    getElementById: (id) => els[id] || findById(els["ticker-profile"], id) || findById(els["assistant-output"], id) || findById(els["assistant-context"], id) || null,
    createElement: (tag) => makeEl(tag),
    createTextNode: (text) => {
      const n = makeEl("#text");
      n.textContent = text;
      return n;
    },
  };

  const fetchImpl = options.fetchImpl || (async (url) => {
    if (String(url).includes("bulletin.json")) {
      return {
        ok: true,
        json: async () => ({
          updated_at: SNAPSHOT_ISO,
          unavailable: options.unavailable || [],
          articles: {
            vn: (options.articles || FIXTURE_ARTICLES).filter((a) => a.market === "vn"),
            us: (options.articles || FIXTURE_ARTICLES).filter((a) => a.market === "us"),
          },
        }),
      };
    }
    return { ok: true, json: async () => options.registry || FIXTURE_REGISTRY };
  });

  const code = fs.readFileSync(path.join(__dirname, "site", "app.js"), "utf8");
  const sandbox = {
    Date: createFrozenDate(NOW_DATE),
    Intl,
    URL,
    URLSearchParams,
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
    document: doc,
    window: {
      location: {
        pathname: "/market-brief/ticker.html",
        search: searchString,
      },
      history: {
        replaceState(_s, _t, url) {
          replacedUrls.push(url);
        },
      },
    },
    fetch: fetchImpl,
  };
  vm.runInNewContext(code, sandbox);

  return { els, doc, replacedUrls, collectText, findById, findAll };
}

test("URL parsing normalizes market/symbol, rejects missing market and supports ?key= fallback", () => {
  const vn = parseProfileParams("?market=VN&symbol=fpt");
  assert.equal(vn.valid, true);
  assert.equal(vn.key, "vn:FPT");
  assert.equal(vn.canonicalUrl, "./ticker.html?market=vn&symbol=FPT");
  assert.equal(vn.normalizedFromKey, false);

  const keyFallback = parseProfileParams("?key=us:nvda");
  assert.equal(keyFallback.valid, true);
  assert.equal(keyFallback.key, "us:NVDA");
  assert.equal(keyFallback.normalizedFromKey, true);
  assert.equal(keyFallback.canonicalUrl, "./ticker.html?market=us&symbol=NVDA");

  const missingMarket = parseProfileParams("?symbol=FPT");
  assert.equal(missingMarket.valid, false);
  assert.equal(missingMarket.reason, "missing_market");

  const resolvedMissing = resolveProfileTicker(missingMarket, FIXTURE_REGISTRY);
  assert.equal(resolvedMissing.status, "invalid_params");
  assert.deepEqual(resolvedMissing.suggestions.map((t) => t.key), ["vn:FPT"]);

  const badMarket = parseProfileParams("?market=eu&symbol=FPT");
  assert.equal(badMarket.valid, false);

  const empty = parseProfileParams("");
  assert.equal(empty.valid, false);

  assert.equal(buildProfileUrl({ market: "us", symbol: "NVDA" }), "./ticker.html?market=us&symbol=NVDA");
});

test("7-day window boundary, invalid URLs, deduplication and summary handling", () => {
  const nvda = FIXTURE_REGISTRY.find((t) => t.key === "us:NVDA");
  const selected = selectProfileArticles(FIXTURE_ARTICLES, nvda, SNAPSHOT_ISO, NOW_DATE);
  assert.deepEqual(
    selected.items.map((x) => x.safeUrl),
    [
      "https://vneconomy.vn/nvda-at-snapshot.htm",
      "https://vneconomy.vn/nvda-newest.htm",
      "https://vneconomy.vn/nvda-empty-summary.htm",
      "https://vneconomy.vn/nvda-at-7d.htm",
    ]
  );
  // 4 articles returned (profile page does NOT truncate to 3 like assistant)
  assert.equal(selected.items.length, 4);
  assert.equal(selected.items[0].summary, "Nvidia công bố hợp tác trung tâm dữ liệu mới.");
  assert.equal(selected.items[2].summary, null);

  const dcl = FIXTURE_REGISTRY.find((t) => t.key === "vn:DCL");
  const dclSelected = selectProfileArticles(FIXTURE_ARTICLES, dcl, SNAPSHOT_ISO, NOW_DATE);
  assert.deepEqual(
    dclSelected.items.map((x) => x.safeUrl),
    [
      "https://vnexpress.net/dcl-null.html",
      "https://vnexpress.net/dcl-missing-summary.html",
    ]
  );
  assert.equal(dclSelected.items[0].summary, null);
  assert.equal(dclSelected.items[1].summary, null);
});

test("Duplicate symbols ABC across VN and US never mix articles", () => {
  const vnProfile = buildTickerProfile("?market=vn&symbol=ABC", {
    registry: FIXTURE_REGISTRY,
    allArticles: FIXTURE_ARTICLES,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
  });
  assert.equal(vnProfile.status, "has_articles");
  assert.equal(vnProfile.ticker.key, "vn:ABC");
  assert.deepEqual(vnProfile.items.map((x) => x.safeUrl), ["https://vnexpress.net/abc-vn.html"]);

  const usProfile = buildTickerProfile("?market=us&symbol=ABC", {
    registry: FIXTURE_REGISTRY,
    allArticles: FIXTURE_ARTICLES,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
  });
  assert.equal(usProfile.status, "has_articles");
  assert.equal(usProfile.ticker.key, "us:ABC");
  assert.deepEqual(usProfile.items.map((x) => x.safeUrl), ["https://vneconomy.vn/abc-us.htm"]);
});

test("Valid ticker with no news and legacy snapshot missing tickers field", () => {
  const fpt = buildTickerProfile("?market=vn&symbol=FPT", {
    registry: FIXTURE_REGISTRY,
    allArticles: FIXTURE_ARTICLES,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
  });
  assert.equal(fpt.status, "valid_no_news");
  assert.equal(fpt.items.length, 0);
  assert.equal(fpt.allMissingTickers, false);

  const legacyOnly = [
    {
      title: "Old story",
      url: "https://vneconomy.vn/old-story.htm",
      publisher: "VnEconomy",
      market: "vn",
      published_at: "2026-12-19T05:00:00+00:00",
    },
  ];
  const fptLegacy = buildTickerProfile("?market=vn&symbol=FPT", {
    registry: FIXTURE_REGISTRY,
    allArticles: legacyOnly,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
  });
  assert.equal(fptLegacy.status, "valid_no_news");
  assert.equal(fptLegacy.allMissingTickers, true);
});

test("Assistant checks out-of-scope and invalid_time BEFORE selectedTickerKey and detects ticker conflict", () => {
  const price = buildAssistantAnswer("Giá bao nhiêu?", {
    registry: FIXTURE_REGISTRY,
    allArticles: FIXTURE_ARTICLES,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
    selectedTickerKey: "us:NVDA",
  });
  assert.equal(price.status, "out_of_scope");
  assert.ok(price.message.includes("chưa hỗ trợ tra giá"));

  const advice = buildAssistantAnswer("Có nên mua không?", {
    registry: FIXTURE_REGISTRY,
    allArticles: FIXTURE_ARTICLES,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
    selectedTickerKey: "us:NVDA",
  });
  assert.equal(advice.status, "out_of_scope");

  const forecast = buildAssistantAnswer("Dự báo giá năm sau thế nào?", {
    registry: FIXTURE_REGISTRY,
    allArticles: FIXTURE_ARTICLES,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
    selectedTickerKey: "us:NVDA",
  });
  assert.equal(forecast.status, "out_of_scope");

  const invalidTime = buildAssistantAnswer("tuần này có tin gì?", {
    registry: FIXTURE_REGISTRY,
    allArticles: FIXTURE_ARTICLES,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
    selectedTickerKey: "us:NVDA",
  });
  assert.equal(invalidTime.status, "invalid_time");

  const conflict = buildAssistantAnswer("NVDA có tin gì mới?", {
    registry: FIXTURE_REGISTRY,
    allArticles: FIXTURE_ARTICLES,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
    selectedTickerKey: "vn:FPT",
  });
  assert.equal(conflict.status, "selected_ticker_conflict");
  assert.ok(conflict.message.includes("FPT"));
  assert.ok(conflict.message.includes("NVDA"));

  const valid = buildAssistantAnswer("3 ngày qua có tin gì?", {
    registry: FIXTURE_REGISTRY,
    allArticles: FIXTURE_ARTICLES,
    snapshotUpdatedAt: SNAPSHOT_ISO,
    nowDate: NOW_DATE,
    selectedTickerKey: "us:NVDA",
  });
  assert.equal(valid.status, "answered");
  assert.equal(valid.items.length, 3);
  assert.ok(valid.items.every((item) => item.safeUrl.startsWith("https://")));
});

test("Profile DOM: renders US NVDA, normalizes ?key=, pre-selects assistant without auto-send and supports unselect", async () => {
  const env = createProfileDomEnvironment("?key=us:NVDA");
  await new Promise((r) => setTimeout(r, 20));

  assert.deepEqual(env.replacedUrls, ["./ticker.html?market=us&symbol=NVDA"]);
  assert.ok(env.doc.title.includes("NVDA · Nvidia (NASDAQ)"));

  const profileText = env.collectText(env.els["ticker-profile"]);
  assert.ok(profileText.includes("NVDA · Nvidia"));
  assert.ok(profileText.includes("NASDAQ — Hoa Kỳ"));
  assert.ok(profileText.includes("4 tin trong 7 ngày"));
  assert.ok(profileText.includes("Tóm tắt BARTpho"));
  assert.ok(!profileText.includes("javascript:alert(1)"));
  assert.ok(!profileText.includes("too old"));
  assert.ok(!profileText.includes("future"));

  // Click "Hỏi trợ lý về NVDA (NASDAQ)"
  const openBtn = env.findById(env.els["ticker-profile"], "profile-open-assistant");
  assert.ok(openBtn);
  openBtn.dispatch("click");

  // Pre-selected context bar shown, input focused, assistant output STILL hidden (no auto-send)
  assert.equal(env.els["assistant-context"].hidden, false);
  assert.ok(env.collectText(env.els["assistant-context"]).includes("NVDA"));
  assert.equal(env.els["assistant-input"].focused, true);
  assert.equal(env.els["assistant-output"].hidden, true);

  // Ask about a different ticker while NVDA is selected -> conflict notice with unselect button
  env.els["assistant-input"].value = "FPT có tin gì?";
  env.els["assistant-form"].dispatch("submit");
  assert.equal(env.els["assistant-output"].hidden, false);
  const conflictText = env.collectText(env.els["assistant-output"]);
  assert.ok(conflictText.includes("Đang chọn sẵn"));
  assert.ok(conflictText.includes("NVDA"));
  assert.ok(conflictText.includes("FPT"));

  // Click "Bỏ chọn mã" in context bar
  const clearBtn = env.findAll(
    env.els["assistant-context"],
    (n) => n.tagName === "BUTTON" && n.textContent === "Bỏ chọn mã"
  )[0];
  assert.ok(clearBtn);
  clearBtn.dispatch("click");
  assert.equal(env.els["assistant-context"].hidden, true);

  // Now asking about FPT works normally and returns valid_no_news
  env.els["assistant-form"].dispatch("submit");
  assert.ok(env.collectText(env.els["assistant-output"]).includes("Chưa có tin gắn mã FPT"));
});

test("Profile DOM: load_error (HTTP 500 and invalid JSON) stays distinct from valid_no_news", async () => {
  const env500 = createProfileDomEnvironment("?market=vn&symbol=FPT", {
    fetchImpl: async (url) => {
      if (String(url).includes("bulletin.json")) {
        return { ok: false, status: 500, json: async () => ({}) };
      }
      return { ok: true, json: async () => FIXTURE_REGISTRY };
    },
  });
  await new Promise((r) => setTimeout(r, 20));

  const errText = env500.collectText(env500.els["ticker-profile"]);
  assert.ok(errText.includes("Không thể tải dữ liệu hồ sơ"));
  assert.ok(!errText.includes("Chưa có tin gắn mã"));
  assert.ok(env500.findAll(env500.els["ticker-profile"], (n) => n.getAttribute("role") === "alert").length > 0);

  const envBadSchema = createProfileDomEnvironment("?market=vn&symbol=FPT", {
    fetchImpl: async (url) => {
      if (String(url).includes("bulletin.json")) {
        return { ok: true, json: async () => ({ broken: true }) };
      }
      return { ok: true, json: async () => FIXTURE_REGISTRY };
    },
  });
  await new Promise((r) => setTimeout(r, 20));
  const badSchemaText = envBadSchema.collectText(envBadSchema.els["ticker-profile"]);
  assert.ok(badSchemaText.includes("Không thể tải dữ liệu hồ sơ"));
  assert.ok(!badSchemaText.includes("Chưa có tin gắn mã"));
});

test("Profile DOM: unsupported ticker shows clear message and back link", async () => {
  const env = createProfileDomEnvironment("?market=vn&symbol=XYZ");
  await new Promise((r) => setTimeout(r, 20));

  const text = env.collectText(env.els["ticker-profile"]);
  assert.ok(text.includes("Không tìm thấy mã hỗ trợ"));
  assert.ok(text.includes("vn:XYZ"));
  assert.equal(env.findById(env.els["ticker-profile"], "profile-open-assistant"), null);
});

test("Profile DOM: articles missing vn/us or wrong market type shows load_error, while empty arrays show valid_no_news", async () => {
  const invalidPayloads = [
    { updated_at: SNAPSHOT_ISO, articles: {} },
    { updated_at: SNAPSHOT_ISO, articles: { vn: [] } },
    { updated_at: SNAPSHOT_ISO, articles: { us: [] } },
    { updated_at: SNAPSHOT_ISO, articles: { vn: [], us: "invalid" } },
    { updated_at: SNAPSHOT_ISO, articles: { vn: {}, us: [] } },
  ];

  for (const payload of invalidPayloads) {
    const env = createProfileDomEnvironment("?market=vn&symbol=FPT", {
      fetchImpl: async (url) => {
        if (String(url).includes("bulletin.json")) {
          return { ok: true, json: async () => payload };
        }
        return { ok: true, json: async () => FIXTURE_REGISTRY };
      },
    });
    await new Promise((r) => setTimeout(r, 20));

    const text = env.collectText(env.els["ticker-profile"]);
    assert.ok(text.includes("Không thể tải dữ liệu hồ sơ"));
    assert.ok(!text.includes("Chưa có tin gắn mã"));
    assert.ok(
      env.findAll(env.els["ticker-profile"], (n) => n.getAttribute("role") === "alert").length > 0
    );
    assert.ok(
      env.findAll(
        env.els["ticker-profile"],
        (n) => n.tagName === "BUTTON" && n.textContent === "Thử tải lại"
      ).length > 0
    );
  }

  // Control: valid empty arrays still render valid_no_news
  const validEmptyEnv = createProfileDomEnvironment("?market=vn&symbol=FPT", {
    fetchImpl: async (url) => {
      if (String(url).includes("bulletin.json")) {
        return {
          ok: true,
          json: async () => ({ updated_at: SNAPSHOT_ISO, articles: { vn: [], us: [] } }),
        };
      }
      return { ok: true, json: async () => FIXTURE_REGISTRY };
    },
  });
  await new Promise((r) => setTimeout(r, 20));

  const emptyText = validEmptyEnv.collectText(validEmptyEnv.els["ticker-profile"]);
  assert.ok(emptyText.includes("Chưa có tin gắn mã FPT (HOSE)"));
  assert.ok(!emptyText.includes("Không thể tải dữ liệu hồ sơ"));
});

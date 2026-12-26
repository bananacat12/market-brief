"use strict";

const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const assert = require("node:assert/strict");

const {
  WATCHLIST_KEY,
  WATCHLIST_VERSION,
  normalizeWatchlistKey,
  dedupeWatchlistKeys,
  getSafeLocalStorage,
  readWatchlist,
  writeWatchlist,
  selectWatchlistArticles,
  resolveWatchlistState,
} = require("./site/app.js");

const APP_JS = fs.readFileSync(path.join(__dirname, "site", "app.js"), "utf8");
const TEMPLATE_HTML = fs.readFileSync(path.join(__dirname, "template.html"), "utf8");
const INDEX_HTML = fs.readFileSync(path.join(__dirname, "site", "index.html"), "utf8");

const SNAPSHOT_ISO = "2026-12-20T15:00:00+00:00";
const SNAPSHOT_MS = Date.parse(SNAPSHOT_ISO);
const DAY_MS = 24 * 3600 * 1000;
const NOW_DATE = new Date(SNAPSHOT_ISO);

const FIXTURE_REGISTRY = [
  {
    key: "vn:FPT",
    market: "vn",
    symbol: "FPT",
    exchange: "HOSE",
    name: "FPT",
    full_name: "Công ty Cổ phần FPT",
    aliases: ["Tập đoàn FPT", "CTCP FPT"],
  },
  {
    key: "vn:HPG",
    market: "vn",
    symbol: "HPG",
    exchange: "HOSE",
    name: "Hòa Phát",
    full_name: "Công ty Cổ phần Tập đoàn Hòa Phát",
    aliases: ["Hòa Phát"],
  },
  {
    key: "vn:DCL",
    market: "vn",
    symbol: "DCL",
    exchange: "HOSE",
    name: "Dược Cửu Long",
    full_name: "Công ty Cổ phần Dược phẩm Cửu Long",
    aliases: ["Dược Cửu Long"],
  },
  {
    key: "us:NVDA",
    market: "us",
    symbol: "NVDA",
    exchange: "NASDAQ",
    name: "Nvidia",
    full_name: "NVIDIA Corporation",
    aliases: ["Nvidia"],
  },
  {
    key: "vn:ABC",
    market: "vn",
    symbol: "ABC",
    exchange: "HOSE",
    name: "ABC Việt Nam",
    full_name: "Công ty Cổ phần ABC Việt Nam",
    aliases: ["ABC Việt Nam"],
  },
  {
    key: "us:ABC",
    market: "us",
    symbol: "ABC",
    exchange: "NASDAQ",
    name: "ABC Corp",
    full_name: "ABC Corporation",
    aliases: ["ABC Corp"],
  },
];

function createMemoryStorage(initialEntries) {
  const map = new Map(Object.entries(initialEntries || {}));
  return {
    getItem(key) {
      return map.has(key) ? map.get(key) : null;
    },
    setItem(key, value) {
      map.set(key, String(value));
    },
    removeItem(key) {
      map.delete(key);
    },
    clear() {
      map.clear();
    },
    _dump() {
      return Object.fromEntries(map.entries());
    },
  };
}

function createFakeElement(tag, ownerDoc) {
  const attrs = new Map();
  const listeners = new Map();
  const node = {
    tagName: String(tag || "div").toUpperCase(),
    className: "",
    id: "",
    value: "",
    type: "",
    href: "",
    rel: "",
    target: "",
    placeholder: "",
    hidden: false,
    textContent: "",
    children: [],
    parentNode: null,
    get firstChild() {
      return this.children.length > 0 ? this.children[0] : null;
    },
    appendChild(child) {
      if (child.parentNode) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx >= 0) {
          child.parentNode.children.splice(idx, 1);
        }
      }
      child.parentNode = this;
      this.children.push(child);
      if (ownerDoc && child.id) {
        ownerDoc._ids.set(child.id, child);
      }
      return child;
    },
    removeChild(child) {
      const idx = this.children.indexOf(child);
      if (idx >= 0) {
        this.children.splice(idx, 1);
        child.parentNode = null;
      }
      return child;
    },
    setAttribute(name, val) {
      attrs.set(name, String(val));
      if (name === "id") {
        this.id = String(val);
        if (ownerDoc) {
          ownerDoc._ids.set(this.id, this);
        }
      }
    },
    getAttribute(name) {
      return attrs.has(name) ? attrs.get(name) : null;
    },
    addEventListener(event, fn) {
      if (!listeners.has(event)) {
        listeners.set(event, []);
      }
      listeners.get(event).push(fn);
    },
    dispatchEvent(eventObj) {
      const list = listeners.get(eventObj.type) || [];
      for (const fn of list) {
        fn.call(this, eventObj);
      }
    },
    click() {
      this.dispatchEvent({ type: "click", preventDefault() {} });
    },
    focus() {},
    scrollIntoView() {},
  };
  return node;
}

function collectNodes(root, predicate, out) {
  if (!root || root.nodeType === 3) {
    return out;
  }
  if (predicate(root)) {
    out.push(root);
  }
  for (const child of root.children || []) {
    collectNodes(child, predicate, out);
  }
  return out;
}

function getAllText(node) {
  if (!node) {
    return "";
  }
  let text = node.textContent || "";
  for (const child of node.children || []) {
    text += " " + getAllText(child);
  }
  return text.replace(/\s+/g, " ").trim();
}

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

function createMockApp(options) {
  const opts = options || {};
  const page = opts.page || "home";
  const storage = "storage" in opts ? opts.storage : createMemoryStorage();
  const registry = opts.registry || FIXTURE_REGISTRY;
  const bulletin =
    "bulletin" in opts
      ? opts.bulletin
      : {
          updated_at: SNAPSHOT_ISO,
          unavailable: [],
          articles: { vn: [], us: [] },
        };

  const doc = {
    title: "",
    _ids: new Map(),
    createElement(tag) {
      return createFakeElement(tag, doc);
    },
    createTextNode(text) {
      return {
        nodeType: 3,
        textContent: String(text),
        children: [],
        parentNode: null,
      };
    },
    getElementById(id) {
      return doc._ids.get(id) || null;
    },
    querySelectorAll(selector) {
      const results = [];
      for (const root of doc._ids.values()) {
        if (selector === "[data-watchlist-key]") {
          collectNodes(
            root,
            (n) => typeof n.getAttribute === "function" && n.getAttribute("data-watchlist-key") !== null,
            results
          );
        }
      }
      return Array.from(new Set(results));
    },
  };

  function registerId(id, tag) {
    const el = createFakeElement(tag || "div", doc);
    el.id = id;
    doc._ids.set(id, el);
    return el;
  }

  if (page === "home") {
    registerId("ticker-search-form", "form");
    registerId("ticker-search-input", "input");
    registerId("ticker-search-clear", "button");
    registerId("search-results", "div");
    registerId("bulletin-markets", "div");
    registerId("watchlist-panel", "section");
    registerId("watchlist-meta", "span");
    registerId("watchlist-feedback", "div");
    registerId("watchlist-content", "div");
  } else {
    registerId("ticker-profile", "section");
  }

  const windowListeners = new Map();
  const win = {
    location: { search: opts.search || "" },
    history: { replaceState() {} },
    addEventListener(event, fn) {
      if (!windowListeners.has(event)) {
        windowListeners.set(event, []);
      }
      windowListeners.get(event).push(fn);
    },
    dispatchEvent(eventObj) {
      const list = windowListeners.get(eventObj.type) || [];
      for (const fn of list) {
        fn.call(win, eventObj);
      }
    },
  };

  if (opts.storageGetterThrows) {
    Object.defineProperty(win, "localStorage", {
      get() {
        const err = new Error("Blocked localStorage");
        err.name = "SecurityError";
        throw err;
      },
    });
  } else {
    win.localStorage = storage;
  }

  const fetchImpl =
    opts.fetchImpl ||
    function (url) {
      if (String(url).includes("bulletin.json")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve(bulletin),
        });
      }
      if (String(url).includes("tickers.json")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve(registry),
        });
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    };

  const sandbox = {
    window: win,
    document: doc,
    fetch: fetchImpl,
    URL,
    URLSearchParams,
    Intl,
    Date: createFrozenDate(NOW_DATE),
    Set,
    Map,
    Array,
    Object,
    String,
    Number,
    Boolean,
    RegExp,
    JSON,
    Error,
    Promise,
    Math,
    encodeURIComponent,
    decodeURIComponent,
  };
  sandbox.globalThis = sandbox;

  vm.runInNewContext(APP_JS, sandbox, { filename: "site/app.js" });

  return {
    doc,
    win,
    storage,
    flush() {
      return new Promise((resolve) => setImmediate(resolve)).then(
        () => new Promise((resolve) => setImmediate(resolve))
      );
    },
  };
}

test("normalizeWatchlistKey and dedupeWatchlistKeys preserve order and market scope", () => {
  assert.equal(normalizeWatchlistKey("vn:dcl"), "vn:DCL");
  assert.equal(normalizeWatchlistKey("  US:nvda  "), "us:NVDA");
  assert.equal(normalizeWatchlistKey("jp:7203"), null);
  assert.equal(normalizeWatchlistKey("DCL"), null);
  assert.equal(normalizeWatchlistKey("vn:TOO_LONG_SYMBOL"), null);

  assert.deepEqual(
    dedupeWatchlistKeys(["vn:dcl", "vn:DCL", "bad:KEY", "us:nvda", "vn:abc", "us:abc", null]),
    ["vn:DCL", "us:NVDA", "vn:ABC", "us:ABC"]
  );
});

test("template.html and site/index.html place watchlist panel below search and keep nav unchanged", () => {
  for (const html of [TEMPLATE_HTML, INDEX_HTML]) {
    const searchIdx = html.indexOf('id="search-results"');
    const watchIdx = html.indexOf('id="watchlist-panel"');
    const legalIdx = html.indexOf('id="legal-search-panel"');
    assert.ok(searchIdx > 0 && watchIdx > searchIdx && legalIdx > watchIdx);
    const navMatch = html.match(/<nav[^>]*>([\s\S]*?)<\/nav>/);
    assert.ok(navMatch);
    assert.ok(!navMatch[1].includes("watchlist-panel"));
  }
});

test("add, remove, and reload persist schema version 1 in localStorage", async () => {
  const sharedStorage = createMemoryStorage();

  // Tab 1: add DCL from profile page
  const profileApp = createMockApp({
    page: "profile",
    search: "?market=vn&symbol=DCL",
    storage: sharedStorage,
  });
  await profileApp.flush();

  const profileBtn = profileApp.doc.getElementById("profile-watchlist-toggle");
  assert.ok(profileBtn);
  assert.equal(profileBtn.getAttribute("aria-pressed"), "false");
  assert.equal(profileBtn.textContent, "+ Theo dõi");

  profileBtn.click();
  assert.equal(profileBtn.getAttribute("aria-pressed"), "true");
  assert.equal(profileBtn.textContent, "✓ Đang theo dõi");

  // Reload on home page and add NVDA from search result
  const homeApp1 = createMockApp({ page: "home", storage: sharedStorage });
  await homeApp1.flush();

  const savedAfterDcl = JSON.parse(sharedStorage.getItem(WATCHLIST_KEY));
  assert.equal(savedAfterDcl.version, WATCHLIST_VERSION);
  assert.deepEqual(savedAfterDcl.keys, ["vn:DCL"]);
  assert.ok(Number.isFinite(Date.parse(savedAfterDcl.updatedAt)));

  const searchInput = homeApp1.doc.getElementById("ticker-search-input");
  searchInput.value = "NVDA";
  homeApp1.doc.getElementById("ticker-search-form").dispatchEvent({
    type: "submit",
    preventDefault() {},
  });

  const nvdaBtn = collectNodes(
    homeApp1.doc.getElementById("search-results"),
    (n) => n.getAttribute("data-watchlist-key") === "us:NVDA",
    []
  )[0];
  assert.ok(nvdaBtn);
  assert.equal(nvdaBtn.getAttribute("aria-pressed"), "false");
  nvdaBtn.click();
  assert.equal(nvdaBtn.getAttribute("aria-pressed"), "true");

  // Reload again and verify both remain
  const homeApp2 = createMockApp({ page: "home", storage: sharedStorage });
  await homeApp2.flush();
  const contentText = getAllText(homeApp2.doc.getElementById("watchlist-content"));
  assert.match(contentText, /DCL · HOSE/);
  assert.match(contentText, /NVDA · NASDAQ/);

  // Remove vn:DCL and reload
  const removeDcl = collectNodes(
    homeApp2.doc.getElementById("watchlist-content"),
    (n) => n.getAttribute("data-watchlist-remove") === "vn:DCL",
    []
  )[0];
  assert.ok(removeDcl);
  removeDcl.click();

  const homeApp3 = createMockApp({ page: "home", storage: sharedStorage });
  await homeApp3.flush();
  assert.deepEqual(JSON.parse(sharedStorage.getItem(WATCHLIST_KEY)).keys, ["us:NVDA"]);
});

test("two tabs operating sequentially do not overwrite newer changes with stale state", async () => {
  const sharedStorage = createMemoryStorage();
  writeWatchlist(sharedStorage, ["vn:DCL"]);

  const tabA = createMockApp({ page: "home", storage: sharedStorage });
  const tabB = createMockApp({ page: "home", storage: sharedStorage });
  await tabA.flush();
  await tabB.flush();

  // Tab B adds us:NVDA
  const inputB = tabB.doc.getElementById("ticker-search-input");
  inputB.value = "NVDA";
  tabB.doc.getElementById("ticker-search-form").dispatchEvent({
    type: "submit",
    preventDefault() {},
  });
  const btnB = collectNodes(
    tabB.doc.getElementById("search-results"),
    (n) => n.getAttribute("data-watchlist-key") === "us:NVDA",
    []
  )[0];
  btnB.click();

  // Tab A has NOT received storage event yet, then adds vn:FPT
  const inputA = tabA.doc.getElementById("ticker-search-input");
  inputA.value = "FPT";
  tabA.doc.getElementById("ticker-search-form").dispatchEvent({
    type: "submit",
    preventDefault() {},
  });
  const btnA = collectNodes(
    tabA.doc.getElementById("search-results"),
    (n) => n.getAttribute("data-watchlist-key") === "vn:FPT",
    []
  )[0];
  btnA.click();

  const finalSaved = JSON.parse(sharedStorage.getItem(WATCHLIST_KEY));
  assert.deepEqual(finalSaved.keys, ["vn:DCL", "us:NVDA", "vn:FPT"]);
});

test("storage event syncs UI on remote update and full storage clear", async () => {
  const sharedStorage = createMemoryStorage();
  writeWatchlist(sharedStorage, ["vn:DCL"]);

  const homeApp = createMockApp({ page: "home", storage: sharedStorage });
  await homeApp.flush();

  const searchInput = homeApp.doc.getElementById("ticker-search-input");
  searchInput.value = "DCL";
  homeApp.doc.getElementById("ticker-search-form").dispatchEvent({
    type: "submit",
    preventDefault() {},
  });

  const dclToggle = collectNodes(
    homeApp.doc.getElementById("search-results"),
    (n) => n.getAttribute("data-watchlist-key") === "vn:DCL",
    []
  )[0];
  assert.equal(dclToggle.getAttribute("aria-pressed"), "true");

  // Remote tab removes vn:DCL
  writeWatchlist(sharedStorage, []);
  homeApp.win.dispatchEvent({ type: "storage", key: WATCHLIST_KEY });
  assert.equal(dclToggle.getAttribute("aria-pressed"), "false");
  assert.equal(dclToggle.textContent, "+ Theo dõi");
  assert.match(getAllText(homeApp.doc.getElementById("watchlist-content")), /Chưa theo dõi mã nào/);

  // Remote tab adds us:NVDA then clears entire storage (key === null)
  writeWatchlist(sharedStorage, ["us:NVDA"]);
  homeApp.win.dispatchEvent({ type: "storage", key: WATCHLIST_KEY });
  assert.match(getAllText(homeApp.doc.getElementById("watchlist-content")), /NVDA · NASDAQ/);

  sharedStorage.clear();
  homeApp.win.dispatchEvent({ type: "storage", key: null });
  assert.match(getAllText(homeApp.doc.getElementById("watchlist-content")), /Chưa theo dõi mã nào/);
});

test("same symbol in different markets stays strictly separated in buttons and news", async () => {
  const sharedStorage = createMemoryStorage();
  const bulletin = {
    updated_at: SNAPSHOT_ISO,
    unavailable: [],
    articles: {
      vn: [
        {
          title: "Tin riêng ABC Việt Nam",
          url: "https://vneconomy.vn/vn-abc.htm",
          publisher: "VnEconomy",
          market: "vn",
          published_at: "2026-12-20T12:00:00+00:00",
          summary: "Tóm tắt ABC HOSE.",
          tickers: ["vn:ABC"],
        },
      ],
      us: [
        {
          title: "Tin riêng ABC Corp Mỹ",
          url: "https://vneconomy.vn/us-abc.htm",
          publisher: "VnEconomy",
          market: "us",
          published_at: "2026-12-20T13:00:00+00:00",
          summary: "Tóm tắt ABC NASDAQ.",
          tickers: ["us:ABC"],
        },
      ],
    },
  };

  const app = createMockApp({ page: "home", storage: sharedStorage, bulletin });
  await app.flush();

  const searchInput = app.doc.getElementById("ticker-search-input");
  searchInput.value = "ABC";
  app.doc.getElementById("ticker-search-form").dispatchEvent({
    type: "submit",
    preventDefault() {},
  });

  const vnBtn = collectNodes(
    app.doc.getElementById("search-results"),
    (n) => n.getAttribute("data-watchlist-key") === "vn:ABC",
    []
  )[0];
  const usBtn = collectNodes(
    app.doc.getElementById("search-results"),
    (n) => n.getAttribute("data-watchlist-key") === "us:ABC",
    []
  )[0];
  assert.ok(vnBtn && usBtn);
  vnBtn.click();

  assert.equal(vnBtn.getAttribute("aria-pressed"), "true");
  assert.equal(usBtn.getAttribute("aria-pressed"), "false");

  const panelText = getAllText(app.doc.getElementById("watchlist-content"));
  assert.match(panelText, /Tin riêng ABC Việt Nam/);
  assert.doesNotMatch(panelText, /Tin riêng ABC Corp Mỹ/);
});

test("single article tagging multiple watched tickers appears once with all matched chips", () => {
  const articles = [
    {
      title: "Bài chung FPT và Hòa Phát",
      url: "https://vneconomy.vn/multi.htm",
      publisher: "VnEconomy",
      market: "vn",
      published_at: "2026-12-20T14:00:00+00:00",
      summary: "Cả FPT và HPG tăng trưởng.",
      tickers: ["vn:FPT", "vn:HPG", "vn:VCB"],
    },
    {
      title: "Bài đúng mốc snapshot",
      url: "https://vneconomy.vn/at-snap.htm",
      publisher: "VnEconomy",
      market: "vn",
      published_at: SNAPSHOT_ISO,
      summary: null,
      tickers: ["vn:FPT"],
    },
    {
      title: "Bài đúng mốc 7 ngày trước",
      url: "https://vneconomy.vn/at-7d.htm",
      publisher: "VnEconomy",
      market: "vn",
      published_at: new Date(SNAPSHOT_MS - 7 * DAY_MS).toISOString(),
      tickers: ["vn:HPG"],
    },
    {
      title: "Bài quá hạn 7 ngày + 1ms",
      url: "https://vneconomy.vn/too-old.htm",
      publisher: "VnEconomy",
      market: "vn",
      published_at: new Date(SNAPSHOT_MS - 7 * DAY_MS - 1).toISOString(),
      tickers: ["vn:FPT"],
    },
    {
      title: "Bài tương lai snapshot + 1ms",
      url: "https://vneconomy.vn/future.htm",
      publisher: "VnEconomy",
      market: "vn",
      published_at: new Date(SNAPSHOT_MS + 1).toISOString(),
      tickers: ["vn:FPT"],
    },
    {
      title: "Bài URL không an toàn",
      url: "javascript:alert(1)",
      publisher: "Bad",
      market: "vn",
      published_at: "2026-12-20T14:30:00+00:00",
      tickers: ["vn:FPT"],
    },
  ];

  const selected = selectWatchlistArticles(articles, ["vn:FPT", "vn:HPG"], SNAPSHOT_ISO, NOW_DATE);
  assert.equal(selected.items.length, 3);
  assert.deepEqual(
    selected.items.map((item) => item.safeUrl),
    [
      "https://vneconomy.vn/at-snap.htm",
      "https://vneconomy.vn/multi.htm",
      "https://vneconomy.vn/at-7d.htm",
    ]
  );
  assert.deepEqual(selected.items[1].matchedKeys, ["vn:FPT", "vn:HPG"]);
  assert.equal(selected.items[1].summary, "Cả FPT và HPG tăng trưởng.");
});

test("corrupted JSON and unsupported version preserve original data until explicit reset", async () => {
  for (const [raw, expectedType] of [
    ["{broken json", "corrupted_data"],
    ['{"version":99,"keys":["vn:FPT"]}', "unsupported_version"],
    ['{"version":1,"keys":"not-an-array"}', "corrupted_data"],
  ]) {
    const storage = createMemoryStorage({ [WATCHLIST_KEY]: raw });
    const parsed = readWatchlist(storage);
    assert.equal(parsed.corrupted, true);
    assert.equal(parsed.errorType, expectedType);
    assert.deepEqual(parsed.keys, []);
    assert.equal(storage.getItem(WATCHLIST_KEY), raw);

    const app = createMockApp({ page: "home", storage });
    await app.flush();

    // Attempting to add a ticker must NOT overwrite original raw value
    const input = app.doc.getElementById("ticker-search-input");
    input.value = "DCL";
    app.doc.getElementById("ticker-search-form").dispatchEvent({
      type: "submit",
      preventDefault() {},
    });
    const dclBtn = collectNodes(
      app.doc.getElementById("search-results"),
      (n) => n.getAttribute("data-watchlist-key") === "vn:DCL",
      []
    )[0];
    dclBtn.click();
    assert.equal(storage.getItem(WATCHLIST_KEY), raw);
    assert.equal(dclBtn.getAttribute("aria-pressed"), "false");

    // Clicking explicit reset button overwrites with valid empty schema v1
    const resetBtn = collectNodes(
      app.doc.getElementById("watchlist-feedback"),
      (n) => n.tagName === "BUTTON" && n.textContent === "Đặt lại danh sách",
      []
    )[0];
    assert.ok(resetBtn);
    resetBtn.click();
    assert.deepEqual(JSON.parse(storage.getItem(WATCHLIST_KEY)).keys, []);
    assert.equal(JSON.parse(storage.getItem(WATCHLIST_KEY)).version, 1);
  }
});

test("blocked localStorage getter and quota exceeded write keep saved state and report error", async () => {
  assert.equal(
    getSafeLocalStorage({
      get localStorage() {
        throw new Error("SecurityError");
      },
    }),
    null
  );

  const blockedApp = createMockApp({ page: "home", storageGetterThrows: true });
  await blockedApp.flush();
  const feedbackText = getAllText(blockedApp.doc.getElementById("watchlist-feedback"));
  assert.match(feedbackText, /localStorage/);

  // QuotaExceededError on setItem preserves previously saved list
  const backing = createMemoryStorage();
  writeWatchlist(backing, ["vn:DCL"]);
  const quotaStorage = {
    getItem: (k) => backing.getItem(k),
    setItem() {
      const err = new Error("Quota exceeded");
      err.name = "QuotaExceededError";
      throw err;
    },
  };
  const writeResult = writeWatchlist(quotaStorage, ["vn:DCL", "us:NVDA"]);
  assert.equal(writeResult.ok, false);
  assert.equal(writeResult.errorType, "write_error");
  assert.equal(writeResult.errorReason, "quota_exceeded");
  assert.deepEqual(JSON.parse(backing.getItem(WATCHLIST_KEY)).keys, ["vn:DCL"]);

  const quotaApp = createMockApp({ page: "home", storage: quotaStorage });
  await quotaApp.flush();
  const input = quotaApp.doc.getElementById("ticker-search-input");
  input.value = "NVDA";
  quotaApp.doc.getElementById("ticker-search-form").dispatchEvent({
    type: "submit",
    preventDefault() {},
  });
  const nvdaBtn = collectNodes(
    quotaApp.doc.getElementById("search-results"),
    (n) => n.getAttribute("data-watchlist-key") === "us:NVDA",
    []
  )[0];
  nvdaBtn.click();
  assert.equal(nvdaBtn.getAttribute("aria-pressed"), "false");
  assert.match(getAllText(quotaApp.doc.getElementById("watchlist-feedback")), /chưa được lưu/i);
  assert.deepEqual(JSON.parse(backing.getItem(WATCHLIST_KEY)).keys, ["vn:DCL"]);
});

test("bulletin load error keeps saved tickers visible, offers retry, and does not mark unsupported", async () => {
  const storage = createMemoryStorage();
  writeWatchlist(storage, ["vn:DCL", "us:NVDA"]);

  const state = resolveWatchlistState(readWatchlist(storage), {
    registry: [],
    allArticles: [],
    dataLoaded: false,
    loadError: new Error("HTTP 500"),
  });
  assert.equal(state.status, "load_error");
  assert.equal(state.entries.every((e) => e.supported === null), true);

  let shouldFail = true;
  const app = createMockApp({
    page: "home",
    storage,
    fetchImpl(url) {
      if (shouldFail) {
        return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({}) });
      }
      if (String(url).includes("bulletin.json")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({ updated_at: SNAPSHOT_ISO, unavailable: [], articles: { vn: [], us: [] } }),
        });
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve(FIXTURE_REGISTRY),
      });
    },
  });
  await app.flush();

  const content = app.doc.getElementById("watchlist-content");
  const errorText = getAllText(content);
  assert.match(errorText, /DCL · HOSE|vn:DCL/);
  assert.match(errorText, /NVDA · NASDAQ|us:NVDA/);
  assert.match(errorText, /Không thể tải dữ liệu bản tin/);
  assert.doesNotMatch(errorText, /Không còn trong danh mục hỗ trợ/);

  const retryBtn = collectNodes(
    content,
    (n) => n.tagName === "BUTTON" && n.textContent === "Thử tải lại",
    []
  )[0];
  assert.ok(retryBtn);

  shouldFail = false;
  retryBtn.click();
  await app.flush();
  const afterRetry = getAllText(content);
  assert.match(afterRetry, /Chưa có tin mới trong cửa sổ 7 ngày/);
});

test("ticker removed from catalog is preserved and marked unsupported only after valid load", async () => {
  const storage = createMemoryStorage();
  writeWatchlist(storage, ["vn:OLD", "vn:DCL"]);

  const app = createMockApp({
    page: "home",
    storage,
    registry: FIXTURE_REGISTRY.filter((t) => t.key === "vn:DCL"),
  });
  await app.flush();

  const contentText = getAllText(app.doc.getElementById("watchlist-content"));
  assert.match(contentText, /vn:OLD · Không còn trong danh mục hỗ trợ/);
  assert.match(contentText, /DCL · HOSE/);
  assert.deepEqual(JSON.parse(storage.getItem(WATCHLIST_KEY)).keys, ["vn:OLD", "vn:DCL"]);

  const removeOld = collectNodes(
    app.doc.getElementById("watchlist-content"),
    (n) => n.getAttribute("data-watchlist-remove") === "vn:OLD",
    []
  )[0];
  assert.ok(removeOld);
  removeOld.click();
  assert.deepEqual(JSON.parse(storage.getItem(WATCHLIST_KEY)).keys, ["vn:DCL"]);
});

test("regression: failed getItem after initial load preserves last valid watchlist and button state", async () => {
  const backing = createMemoryStorage();
  writeWatchlist(backing, ["vn:DCL"]);

  let failReads = false;
  let setItemCalls = 0;
  const flakyStorage = {
    getItem(key) {
      if (failReads) {
        const err = new Error("Read blocked");
        err.name = "SecurityError";
        throw err;
      }
      return backing.getItem(key);
    },
    setItem(key, value) {
      setItemCalls += 1;
      backing.setItem(key, value);
    },
    removeItem(key) {
      backing.removeItem(key);
    },
  };

  const app = createMockApp({ page: "home", storage: flakyStorage });
  await app.flush();

  const contentEl = app.doc.getElementById("watchlist-content");
  const feedbackEl = app.doc.getElementById("watchlist-feedback");
  const searchInput = app.doc.getElementById("ticker-search-input");
  const searchForm = app.doc.getElementById("ticker-search-form");

  assert.match(getAllText(contentEl), /DCL · HOSE/);

  // Simulate getItem() failure when user tries to add NVDA
  failReads = true;
  searchInput.value = "NVDA";
  searchForm.dispatchEvent({ type: "submit", preventDefault() {} });

  const nvdaBtn = collectNodes(
    app.doc.getElementById("search-results"),
    (n) => n.getAttribute("data-watchlist-key") === "us:NVDA",
    []
  )[0];
  assert.ok(nvdaBtn);
  assert.equal(nvdaBtn.getAttribute("aria-pressed"), "false");

  nvdaBtn.click();
  assert.equal(setItemCalls, 0);
  assert.equal(nvdaBtn.getAttribute("aria-pressed"), "false");
  assert.match(getAllText(contentEl), /DCL · HOSE/);
  assert.doesNotMatch(getAllText(contentEl), /NVDA · NASDAQ/);
  assert.match(getAllText(feedbackEl), /chưa được lưu/i);
  assert.match(getAllText(feedbackEl), /localStorage/i);
  assert.deepEqual(JSON.parse(backing.getItem(WATCHLIST_KEY)).keys, ["vn:DCL"]);

  // Simulate storage event while getItem() is still failing
  searchInput.value = "DCL";
  searchForm.dispatchEvent({ type: "submit", preventDefault() {} });
  const dclBtn = collectNodes(
    app.doc.getElementById("search-results"),
    (n) => n.getAttribute("data-watchlist-key") === "vn:DCL",
    []
  )[0];
  assert.ok(dclBtn);
  assert.equal(dclBtn.getAttribute("aria-pressed"), "true");

  app.win.dispatchEvent({ type: "storage", key: WATCHLIST_KEY });
  assert.equal(setItemCalls, 0);
  assert.match(getAllText(contentEl), /DCL · HOSE/);
  assert.equal(dclBtn.getAttribute("aria-pressed"), "true");
  assert.equal(dclBtn.textContent, "✓ Đang theo dõi");
  assert.match(getAllText(feedbackEl), /Không thể đọc danh sách theo dõi/i);

  // Storage recovers with remote update -> UI syncs and warning clears
  failReads = false;
  writeWatchlist(backing, ["vn:DCL", "us:NVDA"]);
  app.win.dispatchEvent({ type: "storage", key: WATCHLIST_KEY });
  assert.equal(feedbackEl.hidden, true);
  assert.match(getAllText(contentEl), /DCL · HOSE/);
  assert.match(getAllText(contentEl), /NVDA · NASDAQ/);
  assert.equal(dclBtn.getAttribute("aria-pressed"), "true");

  // Remote tab validly deletes key -> UI syncs to empty list
  backing.removeItem(WATCHLIST_KEY);
  app.win.dispatchEvent({ type: "storage", key: WATCHLIST_KEY });
  assert.equal(feedbackEl.hidden, true);
  assert.match(getAllText(contentEl), /Chưa theo dõi mã nào/);
  assert.equal(dclBtn.getAttribute("aria-pressed"), "false");
  assert.equal(dclBtn.textContent, "+ Theo dõi");
});

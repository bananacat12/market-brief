(function () {
  "use strict";

  const form = document.getElementById("ticker-search-form");
  const input = document.getElementById("ticker-search-input");
  const clearBtn = document.getElementById("ticker-search-clear");
  const resultsEl = document.getElementById("search-results");
  const marketsEl = document.getElementById("bulletin-markets");

  if (!form || !input || !clearBtn || !resultsEl || !marketsEl) {
    return;
  }

  let registry = [];
  let allArticles = [];
  let loadError = null;
  let dataLoaded = false;

  const ictFormatter = new Intl.DateTimeFormat("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh",
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });

  function foldText(value) {
    return String(value || "")
      .normalize("NFD")
      .replace(/\p{Diacritic}/gu, "")
      .replace(/đ/g, "d")
      .replace(/Đ/g, "D")
      .toLowerCase()
      .replace(/\s+/g, " ")
      .trim();
  }

  function formatStamp(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) {
      return "";
    }
    const parts = Object.fromEntries(
      ictFormatter.formatToParts(date).map((p) => [p.type, p.value])
    );
    return `${parts.day}/${parts.month} · ${parts.hour}:${parts.minute}`;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function restoreBulletin() {
    resultsEl.hidden = true;
    clearNode(resultsEl);
    marketsEl.hidden = false;
    clearBtn.hidden = input.value.trim().length === 0;
  }

  function renderLoadError() {
    clearNode(resultsEl);
    const box = el(
      "p",
      "search-error",
      "Không thể tải dữ liệu tìm kiếm (bulletin.json hoặc tickers.json). Bạn vẫn có thể đọc bản tin đầy đủ bên dưới."
    );
    resultsEl.appendChild(box);
    resultsEl.hidden = false;
    marketsEl.hidden = false;
    clearBtn.hidden = input.value.trim().length === 0;
  }

  function searchableFields(ticker) {
    const list = [
      ticker.key,
      ticker.symbol,
      ticker.name,
      ticker.full_name,
      ...(Array.isArray(ticker.aliases) ? ticker.aliases : []),
      ...(Array.isArray(ticker.ambiguous_aliases) ? ticker.ambiguous_aliases : []),
    ];
    return list.filter(Boolean).map(foldText);
  }

  function findTickers(rawQuery) {
    const query = foldText(rawQuery);
    if (!query) {
      return [];
    }
    const exactKey = registry.filter((t) => foldText(t.key) === query);
    if (exactKey.length > 0) {
      return exactKey;
    }
    const exactSymbol = registry.filter((t) => foldText(t.symbol) === query);
    if (exactSymbol.length > 0) {
      return exactSymbol;
    }
    return registry.filter((t) =>
      searchableFields(t).some((field) => field === query || field.includes(query))
    );
  }

  function buildStoryCard(item) {
    const li = el("li", "story");
    const byline = el("p", "byline");
    byline.appendChild(el("span", null, item.publisher || ""));

    const time = document.createElement("time");
    if (item.published_at) {
      time.setAttribute("datetime", item.published_at);
      time.textContent = formatStamp(item.published_at);
    }
    byline.appendChild(time);
    li.appendChild(byline);

    const link = document.createElement("a");
    link.href = item.url || "#";
    link.rel = "noopener noreferrer";
    link.target = "_blank";
    link.appendChild(document.createTextNode(item.title || ""));
    const arrow = el("span", null, "↗");
    arrow.setAttribute("aria-hidden", "true");
    link.appendChild(arrow);
    li.appendChild(link);

    if (typeof item.summary === "string" && item.summary.trim().length > 0) {
      const summary = el("p", "verified-summary");
      summary.appendChild(el("strong", null, "Tóm tắt BARTpho"));
      summary.appendChild(el("span", null, item.summary));
      li.appendChild(summary);
    }
    return li;
  }

  function renderTickerArticles(ticker) {
    clearNode(resultsEl);
    marketsEl.hidden = true;
    resultsEl.hidden = false;
    clearBtn.hidden = false;

    const matches = allArticles
      .filter((item) => Array.isArray(item.tickers) && item.tickers.includes(ticker.key))
      .sort((a, b) => String(b.published_at || "").localeCompare(String(a.published_at || "")));

    const header = el("header", "search-results-header");
    header.appendChild(el("h2", null, `${ticker.symbol} · ${ticker.name}`));
    header.appendChild(
      el("span", "search-results-meta", `${ticker.exchange} · ${matches.length} tin`)
    );
    resultsEl.appendChild(header);

    if (matches.length === 0) {
      resultsEl.appendChild(
        el(
          "p",
          "empty",
          `Chưa có tin gắn mã ${ticker.symbol} (${ticker.exchange}) trong bảy ngày gần nhất.`
        )
      );
      return;
    }

    const list = el("ul", "stories");
    for (const item of matches) {
      list.appendChild(buildStoryCard(item));
    }
    resultsEl.appendChild(list);
  }

  function renderChoices(matches, rawQuery) {
    clearNode(resultsEl);
    marketsEl.hidden = true;
    resultsEl.hidden = false;
    clearBtn.hidden = false;

    const header = el("header", "search-results-header");
    header.appendChild(el("h2", null, `Nhiều mã khớp “${rawQuery}”`));
    header.appendChild(el("span", "search-results-meta", `${matches.length} lựa chọn`));
    resultsEl.appendChild(header);

    const list = el("ul", "ticker-choices");
    for (const ticker of matches) {
      const li = document.createElement("li");
      const btn = el("button", "ticker-choice");
      btn.type = "button";
      btn.appendChild(el("strong", null, ticker.symbol));
      btn.appendChild(document.createTextNode(` · ${ticker.name} · ${ticker.exchange}`));
      btn.addEventListener("click", function () {
        input.value = ticker.symbol;
        renderTickerArticles(ticker);
      });
      li.appendChild(btn);
      list.appendChild(li);
    }
    resultsEl.appendChild(list);
  }

  function renderNotFound(rawQuery) {
    clearNode(resultsEl);
    marketsEl.hidden = true;
    resultsEl.hidden = false;
    clearBtn.hidden = false;

    const header = el("header", "search-results-header");
    header.appendChild(el("h2", null, "Không tìm thấy mã hỗ trợ"));
    resultsEl.appendChild(header);

    resultsEl.appendChild(
      el(
        "p",
        "empty",
        `Mã hoặc tên “${rawQuery}” chưa có trong danh mục hỗ trợ (10 mã VN trên HOSE và 10 mã Mỹ trên NASDAQ).`
      )
    );
  }

  function runSearch() {
    const rawQuery = input.value.trim();
    if (!rawQuery) {
      restoreBulletin();
      return;
    }
    if (loadError) {
      renderLoadError();
      return;
    }
    if (!dataLoaded) {
      return;
    }
    const matches = findTickers(rawQuery);
    if (matches.length === 0) {
      renderNotFound(rawQuery);
    } else if (matches.length === 1) {
      renderTickerArticles(matches[0]);
    } else {
      renderChoices(matches, rawQuery);
    }
  }

  Promise.all([
    fetch("./bulletin.json", { cache: "no-store" }).then((r) => {
      if (!r.ok) {
        throw new Error(`HTTP ${r.status}`);
      }
      return r.json();
    }),
    fetch("./tickers.json", { cache: "no-store" }).then((r) => {
      if (!r.ok) {
        throw new Error(`HTTP ${r.status}`);
      }
      return r.json();
    }),
  ])
    .then(([bulletin, tickers]) => {
      if (!bulletin || typeof bulletin !== "object" || !bulletin.articles || !Array.isArray(tickers)) {
        throw new Error("Invalid data format");
      }
      registry = tickers;
      const vn = Array.isArray(bulletin.articles.vn) ? bulletin.articles.vn : [];
      const us = Array.isArray(bulletin.articles.us) ? bulletin.articles.us : [];
      allArticles = [...vn, ...us];
      dataLoaded = true;
      if (input.value.trim()) {
        runSearch();
      }
    })
    .catch((err) => {
      loadError = err;
      renderLoadError();
    });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    runSearch();
  });

  input.addEventListener("input", function () {
    if (!input.value.trim()) {
      restoreBulletin();
    } else if (dataLoaded || loadError) {
      runSearch();
    }
  });

  clearBtn.addEventListener("click", function () {
    input.value = "";
    restoreBulletin();
    input.focus();
  });
})();

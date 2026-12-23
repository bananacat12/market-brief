(function (root) {
  "use strict";

  const HOUR_MS = 3600 * 1000;
  const DAY_MS = 24 * HOUR_MS;
  const ICT_OFFSET_MS = 7 * HOUR_MS;
  const MAX_WINDOW_DAYS = 7;
  const MAX_ASSISTANT_ITEMS = 3;
  const COVERAGE_GRACE_MS = 60 * 1000;

  const ictFormatter = new Intl.DateTimeFormat("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh",
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });

  const ictFullFormatter = new Intl.DateTimeFormat("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });

  const WORD_CHAR_RE = /[\p{L}\p{N}_]/u;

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

  function parseValidTimestamp(value) {
    if (value instanceof Date) {
      const ms = value.getTime();
      return Number.isFinite(ms) ? ms : null;
    }
    if (typeof value === "number") {
      return Number.isFinite(value) ? value : null;
    }
    if (typeof value !== "string" || !value.trim()) {
      return null;
    }
    const ms = Date.parse(value.trim());
    return Number.isFinite(ms) ? ms : null;
  }

  function formatStamp(iso) {
    const ms = parseValidTimestamp(iso);
    if (ms === null) {
      return "";
    }
    const parts = Object.fromEntries(
      ictFormatter.formatToParts(new Date(ms)).map((p) => [p.type, p.value])
    );
    return `${parts.day}/${parts.month} · ${parts.hour}:${parts.minute}`;
  }

  function formatStampFull(value) {
    const ms = parseValidTimestamp(value);
    if (ms === null) {
      return "";
    }
    const parts = Object.fromEntries(
      ictFullFormatter.formatToParts(new Date(ms)).map((p) => [p.type, p.value])
    );
    return `${parts.day}/${parts.month}/${parts.year} · ${parts.hour}:${parts.minute}`;
  }

  function sanitizeHttpUrl(raw) {
    if (typeof raw !== "string" || !raw.trim()) {
      return null;
    }
    try {
      const parsed = new URL(raw.trim());
      if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
        return null;
      }
      return parsed.href;
    } catch (_err) {
      return null;
    }
  }

  function startOfIctDayMs(ts) {
    const shifted = ts + ICT_OFFSET_MS;
    const dayStart = Math.floor(shifted / DAY_MS) * DAY_MS;
    return dayStart - ICT_OFFSET_MS;
  }

  function isWordBoundaryAt(text, start, end) {
    const before = start > 0 ? text[start - 1] : "";
    const after = end < text.length ? text[end] : "";
    return (!before || !WORD_CHAR_RE.test(before)) && (!after || !WORD_CHAR_RE.test(after));
  }

  function findExactPhraseSpans(text, phrase) {
    const spans = [];
    if (!text || !phrase) {
      return spans;
    }
    let idx = 0;
    while (idx <= text.length - phrase.length) {
      const found = text.indexOf(phrase, idx);
      if (found === -1) {
        break;
      }
      const end = found + phrase.length;
      if (isWordBoundaryAt(text, found, end)) {
        spans.push({ start: found, end, text: text.slice(found, end) });
      }
      idx = found + 1;
    }
    return spans;
  }

  function hasWordPhrase(folded, phrase) {
    return findExactPhraseSpans(folded, phrase).length > 0;
  }

  function formatSnapshotLine(snapshotMs) {
    if (snapshotMs === null) {
      return "Mốc cập nhật bản tin: không xác định (dữ liệu snapshot thiếu hoặc không hợp lệ).";
    }
    return `Mốc cập nhật bản tin: ${formatStampFull(snapshotMs)} (ICT).`;
  }

  function rangesOverlap(a, b) {
    return a.start < b.end && b.start < a.end;
  }

  function collectTimeMatches(folded) {
    const matches = [];
    const rules = [
      // Unsupported absolute dates (e.g. "ngay 18/12", "18/12/2026", "2026-12-18")
      {
        kind: "invalid",
        re: /\b\d{4}-\d{1,2}-\d{1,2}\b/g,
        reason: "absolute_date",
        message:
          "Trợ lý chưa hỗ trợ tra cứu theo ngày tuyệt đối. Vui lòng hỏi lại với “hôm nay”, “hôm qua” hoặc “1–7 ngày qua”.",
      },
      {
        kind: "invalid",
        re: /\b(?:ngay\s+)?\d{1,2}\s*[/-]\s*\d{1,2}(?:\s*[/-]\s*\d{2,4})?\b/g,
        reason: "absolute_date",
        message:
          "Trợ lý chưa hỗ trợ tra cứu theo ngày tuyệt đối. Vui lòng hỏi lại với “hôm nay”, “hôm qua” hoặc “1–7 ngày qua”.",
      },
      {
        kind: "invalid",
        re: /\bthang\s+\d{1,2}(?:\s*[/-]\s*\d{2,4})?\b/g,
        reason: "absolute_date",
        message:
          "Trợ lý chưa hỗ trợ tra cứu theo tháng cụ thể. Vui lòng hỏi lại với “hôm nay”, “hôm qua” hoặc “1–7 ngày qua”.",
      },
      {
        kind: "invalid",
        re: /\bnam\s+\d{4}\b/g,
        reason: "absolute_date",
        message:
          "Trợ lý chưa hỗ trợ tra cứu theo năm cụ thể. Vui lòng hỏi lại với “hôm nay”, “hôm qua” hoặc “1–7 ngày qua”.",
      },
      // Decimal / negative numbers with time units (e.g. "1,5 ngay", "-2 ngay")
      {
        kind: "invalid",
        re: /(?:^|[^\p{L}\p{N}_])(-?\d+[.,]\d+|-\d+)\s*(?:gio|h|ngay|tuan|thang|nam)(?=$|[^\p{L}\p{N}_])/gu,
        reason: "non_integer_window",
        message:
          "Khoảng thời gian cần là số nguyên dương (ví dụ: “24 giờ qua” hoặc “3 ngày qua”). Vui lòng hỏi lại.",
      },
      // Zero numbers with time units (e.g. "0 ngay", "0 gio")
      {
        kind: "invalid",
        re: /\b0+\s*(?:gio|h|ngay|tuan|thang|nam)\b/g,
        reason: "zero_window",
        message:
          "Khoảng thời gian phải lớn hơn 0 (ví dụ: “hôm nay”, “24 giờ qua” hoặc “3 ngày qua”). Vui lòng hỏi lại.",
      },
      // Calendar weeks (explicitly unsupported per section 8.1)
      {
        kind: "invalid",
        re: /\btuan\s+(?:nay|qua|truoc|roi|sau|toi)\b/g,
        reason: "calendar_week",
        message:
          "Trợ lý chưa hỗ trợ khoảng tuần lịch (“tuần này”, “tuần qua”, “tuần trước”). Vui lòng nhập “7 ngày qua”.",
      },
      // Other unsupported relative words
      {
        kind: "invalid",
        re: /\b(?:hom\s+kia|ngay\s+mai|thang\s+(?:truoc|roi|sau|toi)|nam\s+(?:truoc|roi|sau|toi))\b/g,
        reason: "unsupported_relative",
        message:
          "Trợ lý chưa hỗ trợ khoảng thời gian này. Vui lòng hỏi lại với “hôm nay”, “hôm qua”, “N giờ qua” hoặc “1–7 ngày qua”.",
      },
      // Valid relative windows
      { kind: "today", re: /\bhom\s+nay\b/g },
      { kind: "yesterday", re: /\bhom\s+qua\b/g },
      { kind: "hours", re: /\b(\d+)\s*(?:gio|h)(?:\s+(?:qua|gan\s+day|gan\s+nhat|vua\s+qua))?\b/g },
      { kind: "days", re: /\b(\d+)\s*ngay(?:\s+(?:qua|gan\s+day|gan\s+nhat|vua\s+qua))?\b/g },
      { kind: "weeks", re: /\b(\d+)\s*tuan(?:\s+(?:qua|gan\s+day|gan\s+nhat|vua\s+qua))?\b/g },
      { kind: "months", re: /\b(\d+)\s*thang(?:\s+(?:qua|gan\s+day|gan\s+nhat|vua\s+qua))?\b/g },
      { kind: "month_word", re: /\bthang\s+(?:nay|qua)\b/g },
      { kind: "years", re: /\b(\d+)\s*nam(?:\s+(?:qua|gan\s+day|gan\s+nhat|vua\s+qua))?\b/g },
      { kind: "year_word", re: /\bnam\s+(?:nay|qua)\b/g },
    ];

    const accepted = [];
    for (const rule of rules) {
      let m;
      rule.re.lastIndex = 0;
      while ((m = rule.re.exec(folded)) !== null) {
        const raw = m[0];
        const leadingSpace = raw.length - raw.trimStart().length;
        const start = m.index + leadingSpace;
        const text = raw.trim();
        const end = start + text.length;
        const candidate = {
          start,
          end,
          text,
          kind: rule.kind,
          value: m[1] ? Number.parseInt(m[1], 10) : null,
          reason: rule.reason || null,
          message: rule.message || null,
        };
        if (accepted.some((existing) => rangesOverlap(existing, candidate))) {
          continue;
        }
        accepted.push(candidate);
        matches.push(candidate);
      }
    }
    return matches.sort((a, b) => a.start - b.start);
  }

  function parseTimeWindow(rawQuery, nowDate, snapshotUpdatedAt) {
    const folded = foldText(rawQuery);
    const nowMs = parseValidTimestamp(nowDate) ?? Date.now();
    const snapshotMs = parseValidTimestamp(snapshotUpdatedAt);
    const snapshotKnown = snapshotMs !== null;

    const matches = collectTimeMatches(folded);
    if (matches.length > 1) {
      return {
        status: "invalid_time",
        reason: "conflicting_windows",
        message:
          "Câu hỏi có nhiều khoảng thời gian khác nhau. Vui lòng chọn một khoảng duy nhất (ví dụ: “hôm nay”, “hôm qua” hoặc “3 ngày qua”).",
        snapshotMs,
        snapshotKnown,
        snapshotLine: formatSnapshotLine(snapshotMs),
      };
    }

    if (matches.length === 1 && matches[0].kind === "invalid") {
      return {
        status: "invalid_time",
        reason: matches[0].reason,
        message: matches[0].message,
        snapshotMs,
        snapshotKnown,
        snapshotLine: formatSnapshotLine(snapshotMs),
      };
    }

    let requestedStartMs;
    let requestedEndMs;
    let label;
    let requestedLabel = null;
    let requestedOutOfRange = false;
    let isDefault = false;
    let matchedPhrase = "";

    const todayStartMs = startOfIctDayMs(nowMs);
    if (matches.length === 0) {
      requestedStartMs = nowMs - MAX_WINDOW_DAYS * DAY_MS;
      requestedEndMs = nowMs;
      label = "7 ngày gần nhất";
      isDefault = true;
    } else {
      const match = matches[0];
      matchedPhrase = match.text;
      if (match.kind === "today") {
        requestedStartMs = todayStartMs;
        requestedEndMs = nowMs;
        label = "hôm nay (theo giờ Việt Nam)";
      } else if (match.kind === "yesterday") {
        requestedStartMs = todayStartMs - DAY_MS;
        requestedEndMs = todayStartMs - 1;
        label = "hôm qua (theo giờ Việt Nam)";
      } else if (match.kind === "hours") {
        const n = match.value;
        requestedStartMs = nowMs - n * HOUR_MS;
        requestedEndMs = nowMs;
        requestedLabel = `${n} giờ qua`;
        requestedOutOfRange = n > MAX_WINDOW_DAYS * 24;
        label = requestedOutOfRange ? "7 ngày gần nhất" : requestedLabel;
      } else if (match.kind === "days") {
        const n = match.value;
        requestedStartMs = nowMs - n * DAY_MS;
        requestedEndMs = nowMs;
        requestedLabel = `${n} ngày qua`;
        requestedOutOfRange = n > MAX_WINDOW_DAYS;
        label = requestedOutOfRange ? "7 ngày gần nhất" : requestedLabel;
      } else if (match.kind === "weeks") {
        const n = match.value;
        requestedStartMs = nowMs - n * 7 * DAY_MS;
        requestedEndMs = nowMs;
        requestedLabel = `${n} tuần qua`;
        requestedOutOfRange = n > 1;
        label = requestedOutOfRange ? "7 ngày gần nhất" : "7 ngày gần nhất";
      } else if (match.kind === "months") {
        const n = match.value;
        requestedStartMs = nowMs - n * 30 * DAY_MS;
        requestedEndMs = nowMs;
        requestedLabel = `${n} tháng qua`;
        requestedOutOfRange = true;
        label = "7 ngày gần nhất";
      } else if (match.kind === "month_word") {
        requestedStartMs = nowMs - 30 * DAY_MS;
        requestedEndMs = nowMs;
        requestedLabel = match.text === "thang nay" ? "tháng này" : "tháng qua";
        requestedOutOfRange = true;
        label = "7 ngày gần nhất";
      } else if (match.kind === "years") {
        const n = match.value;
        requestedStartMs = nowMs - n * 365 * DAY_MS;
        requestedEndMs = nowMs;
        requestedLabel = `${n} năm qua`;
        requestedOutOfRange = true;
        label = "7 ngày gần nhất";
      } else {
        requestedStartMs = nowMs - 365 * DAY_MS;
        requestedEndMs = nowMs;
        requestedLabel = match.text === "nam nay" ? "năm nay" : "năm qua";
        requestedOutOfRange = true;
        label = "7 ngày gần nhất";
      }
    }

    let effectiveStartMs;
    let effectiveEndMs;
    let noOverlap = false;
    let missingStart = false;
    let missingEnd = false;
    let clamped = false;
    const coverageParts = [];

    if (snapshotKnown) {
      const dataStartMs = snapshotMs - MAX_WINDOW_DAYS * DAY_MS;
      const dataEndMs = Math.min(snapshotMs, nowMs);
      effectiveStartMs = Math.max(requestedStartMs, dataStartMs);
      effectiveEndMs = Math.min(requestedEndMs, dataEndMs);
      noOverlap = effectiveStartMs > effectiveEndMs;
      missingStart = requestedStartMs < dataStartMs;
      missingEnd = requestedEndMs > dataEndMs + COVERAGE_GRACE_MS || (noOverlap && snapshotMs < requestedStartMs);
      clamped = Boolean(requestedOutOfRange || missingStart || missingEnd);

      if (noOverlap) {
        if (snapshotMs < requestedStartMs) {
          coverageParts.push(
            `Bản tin cập nhật lúc ${formatStampFull(snapshotMs)} (ICT), chưa có dữ liệu cho khoảng “${requestedLabel || label}”.`
          );
        } else {
          coverageParts.push(
            `Bản tin chỉ lưu dữ liệu từ ${formatStampFull(dataStartMs)} đến ${formatStampFull(dataEndMs)} (ICT), không giao với khoảng bạn hỏi.`
          );
        }
      } else {
        if (requestedOutOfRange) {
          coverageParts.push(
            `Bản tin hiện có chỉ bao phủ tối đa 7 ngày gần nhất (không đủ cho yêu cầu “${requestedLabel}”).`
          );
        } else if (missingStart) {
          coverageParts.push(
            `Dữ liệu hiện có bắt đầu từ ${formatStampFull(dataStartMs)} (ICT), chưa phủ phần đầu của khoảng “${requestedLabel || label}”.`
          );
        }
        if (missingEnd) {
          coverageParts.push(
            `Bản tin dừng ở ${formatStampFull(dataEndMs)} (ICT), chưa phủ phần sau đến ${formatStampFull(requestedEndMs)} (ICT).`
          );
        }
      }
    } else {
      effectiveStartMs = requestedStartMs;
      effectiveEndMs = Math.min(requestedEndMs, nowMs);
      noOverlap = effectiveStartMs > effectiveEndMs;
      clamped = Boolean(requestedOutOfRange);
      coverageParts.push(
        "Không xác định được mốc cập nhật của bản tin; không thể đảm bảo độ phủ dữ liệu cho khoảng thời gian bạn hỏi."
      );
      if (requestedOutOfRange) {
        coverageParts.push(
          `Lưu ý: bản tin thường chỉ bao phủ tối đa 7 ngày gần nhất (yêu cầu “${requestedLabel}” vượt phạm vi).`
        );
      }
    }

    return {
      status: "ok",
      label,
      requestedLabel: requestedLabel || label,
      isDefault,
      matchedPhrase,
      requestedStartMs,
      requestedEndMs,
      effectiveStartMs,
      effectiveEndMs,
      nowMs,
      snapshotMs,
      snapshotKnown,
      snapshotLine: formatSnapshotLine(snapshotMs),
      noOverlap,
      missingStart,
      missingEnd,
      requestedOutOfRange,
      clamped,
      coverageNote: coverageParts.join(" "),
    };
  }

  const OUT_OF_SCOPE_PHRASES = [
    // Trading advice / action
    "co nen mua",
    "nen mua",
    "co nen ban",
    "nen ban",
    "mua duoc khong",
    "ban duoc khong",
    "co nen giu",
    "nen giu",
    "giu tiep khong",
    "co nen chot loi",
    "nen chot loi",
    "khi nao chot loi",
    "co nen cat lo",
    "nen cat lo",
    "khi nao cat lo",
    "khuyen nghi",
    "nen dau tu",
    "co nen dau tu",
    // Price forecast / valuation
    "du bao gia",
    "muc tieu gia",
    "target price",
    "gia co tang",
    "se tang",
    "se giam",
    "len bao nhieu",
    "xuong bao nhieu",
    "dinh gia",
    // Live price / financial metrics outside bulletin
    "gia hien tai",
    "gia bao nhieu",
    "bao nhieu mot co",
    "bieu do gia",
    "lich su gia",
    "p/e",
    "pe",
    "eps",
    "von hoa bao nhieu",
    // Legal QA (explicit legal intent; news like "tin hợp đồng" stays valid)
    "tu van phap ly",
    "luat su",
    "dieu luat",
    "vi pham phap luat",
    "tranh chap hop dong",
    "soan hop dong",
    "phap ly",
    "luat chung khoan",
    "hop dong co hieu luc",
    "hieu luc hop dong",
    // Off-topic
    "thoi tiet",
    "bong da",
    "nau an",
    "lich am",
  ];

  const PRICE_LOOKUP_PATTERNS = [
    /(?:^|[^\p{L}\p{N}_])gia(?:\s+(?:co\s+phieu|cp|ma|hien\s+tai|dong\s+cua|mo\s+cua))?\s+[\p{L}\p{N}_:.-]+(?:\s+[\p{L}\p{N}_:.-]+){0,5}\s+(?:la\s+)?(?:bao\s+nhieu|may(?:\s+(?:dong|usd|do|tien))?|the\s+nao)(?=$|[^\p{L}\p{N}_])/u,
    /(?:^|[^\p{L}\p{N}_])(?:cho\s+(?:toi|minh|em)\s+)?(?:xem|hoi|tra|cap\s+nhat|check|biet)\s+gia(?:\s+(?:co\s+phieu|cp|ma))?(?=$|[^\p{L}\p{N}_])/u,
    /(?:^|[^\p{L}\p{N}_])bao\s+nhieu\s+(?:tien\s+)?(?:mot|1)\s+(?:co(?:\s+phieu)?|cp)(?=$|[^\p{L}\p{N}_])/u,
  ];

  const PRICE_LOOKUP_PHRASES = [
    "gia hien tai",
    "gia bao nhieu",
    "bao nhieu mot co",
    "bieu do gia",
    "lich su gia",
  ];

  function isPriceLookupQuery(rawQuery) {
    const folded = foldText(rawQuery);
    if (!folded) {
      return false;
    }
    if (PRICE_LOOKUP_PHRASES.some((phrase) => hasWordPhrase(folded, phrase))) {
      return true;
    }
    return PRICE_LOOKUP_PATTERNS.some((re) => re.test(folded));
  }

  function classifyOutOfScope(rawQuery) {
    const folded = foldText(rawQuery);
    if (!folded) {
      return false;
    }
    if (isPriceLookupQuery(rawQuery)) {
      return true;
    }
    return OUT_OF_SCOPE_PHRASES.some((phrase) => hasWordPhrase(folded, phrase));
  }

  const GREETING_PHRASES = [
    "xin chao",
    "chao",
    "chao ban",
    "hello",
    "hi",
    "hey",
    "cam on",
    "thanks",
    "help",
    "huong dan",
  ];

  const FILLER_PHRASES = [
    "cho toi hoi",
    "cho em hoi",
    "cho minh hoi",
    "cho hoi",
    "co tin tuc gi moi",
    "co tin gi moi",
    "co tin gi",
    "tin tuc moi nhat",
    "tin moi nhat",
    "tin tuc",
    "tin gi",
    "co tin",
    "moi nhat",
    "gan day",
    "co phieu",
    "chung khoan",
    "hop dong",
    "chot loi",
    "hoi ve",
    "tom tat",
    "cap nhat",
    "co gi",
    "khong",
    "trong",
    "cua",
    "moi",
    "nhe",
    "vay",
    "va",
    "ve",
    "ma",
    "co",
    "la",
    "gi",
    "a",
  ];

  function stripFillerForCandidate(text) {
    let cleaned = String(text || "")
      .replace(/[?!.,:;()"'[\]{}]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    const folded = foldText(cleaned);
    if (!folded) {
      return "";
    }
    let result = ` ${folded} `;
    for (const phrase of FILLER_PHRASES) {
      const re = new RegExp(`(?<![\\p{L}\\p{N}_])${phrase.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_])`, "gu");
      result = result.replace(re, " ");
    }
    result = result.replace(/\s+/g, " ").trim();
    if (!result) {
      return "";
    }
    // Preserve original uppercase ticker look if single token matches
    const originalTokens = cleaned.split(" ").filter(Boolean);
    const matchOrig = originalTokens.find((tok) => foldText(tok) === result);
    return matchOrig || result;
  }

  function tickerPhrases(ticker) {
    const entries = [];
    const seen = new Set();
    const ambiguousSet = new Set(
      (Array.isArray(ticker.ambiguous_aliases) ? ticker.ambiguous_aliases : [])
        .map(foldText)
        .filter(Boolean)
    );
    const push = (value, kind, priority, forceAmbiguous) => {
      const f = foldText(value);
      if (!f) {
        return;
      }
      const dedupeKey = `${kind}:${f}`;
      if (seen.has(dedupeKey)) {
        return;
      }
      seen.add(dedupeKey);
      const isAmbiguous = Boolean(forceAmbiguous || (kind === "alias" && ambiguousSet.has(f)));
      entries.push({ phrase: f, kind, priority, ambiguous: isAmbiguous });
    };
    push(ticker.key, "key", 3, false);
    push(ticker.symbol, "symbol", 2, false);
    push(ticker.name, "alias", 1, false);
    push(ticker.full_name, "alias", 1, false);
    if (Array.isArray(ticker.aliases)) {
      for (const a of ticker.aliases) {
        push(a, "alias", 1, false);
      }
    }
    if (Array.isArray(ticker.ambiguous_aliases)) {
      for (const a of ticker.ambiguous_aliases) {
        push(a, "alias", 1, true);
      }
    }
    return entries;
  }

  function resolveAssistantTickers(rawQuery, registry, timeWindow) {
    const safeRegistry = Array.isArray(registry) ? registry : [];
    let queryText = String(rawQuery || "");
    let folded = foldText(queryText);

    if (timeWindow && timeWindow.matchedPhrase) {
      const re = new RegExp(
        `(?<![\\p{L}\\p{N}_])${timeWindow.matchedPhrase.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_])`,
        "gu"
      );
      folded = folded.replace(re, " ").replace(/\s+/g, " ").trim();
      const rawStripped = queryText.replace(/[?!.,:;()"'[\]{}]+/g, " ").replace(/\s+/g, " ").trim();
      const rawFolded = foldText(rawStripped);
      if (rawFolded.includes(timeWindow.matchedPhrase)) {
        queryText = rawStripped;
      }
    }

    // Check explicit vn:XYZ / us:XYZ keys first
    const keyRe = /(?:^|[^\p{L}\p{N}_])((?:vn|us):[a-z0-9]{1,8})(?=$|[^\p{L}\p{N}_])/giu;
    let keyMatch;
    const unknownKeys = [];
    while ((keyMatch = keyRe.exec(folded)) !== null) {
      const candidateKey = keyMatch[1].toLowerCase();
      const exists = safeRegistry.some((t) => foldText(t.key) === candidateKey);
      if (!exists) {
        unknownKeys.push(candidateKey.toUpperCase().replace(/^(VN|US):/, (_, p) => `${p.toLowerCase()}:`));
      }
    }

    // Collect all exact word-boundary phrase spans across registry
    const spans = [];
    for (const ticker of safeRegistry) {
      for (const entry of tickerPhrases(ticker)) {
        for (const s of findExactPhraseSpans(folded, entry.phrase)) {
          spans.push({
            start: s.start,
            end: s.end,
            length: s.end - s.start,
            ticker,
            kind: entry.kind,
            priority: entry.priority,
            text: s.text,
          });
        }
      }
    }

    // Overlap resolution: longest phrase wins ONLY when overlapping the same span;
    // identical (start, end) spans keep ALL candidates (e.g. vn:ABC and us:ABC);
    // non-overlapping spans keep ALL entities (e.g. "NVDA và DCL").
    spans.sort((a, b) => {
      if (b.length !== a.length) return b.length - a.length;
      if (b.priority !== a.priority) return b.priority - a.priority;
      return a.start - b.start;
    });

    const kept = [];
    for (const span of spans) {
      const sameExactSpan = kept.some((k) => k.start === span.start && k.end === span.end);
      if (sameExactSpan) {
        kept.push(span);
        continue;
      }
      const overlaps = kept.some((k) => rangesOverlap(k, span));
      if (!overlaps) {
        kept.push(span);
      }
    }

    const byKey = new Map();
    for (const span of kept) {
      if (!byKey.has(span.ticker.key)) {
        byKey.set(span.ticker.key, span.ticker);
      }
    }
    const matchedTickers = Array.from(byKey.values());

    if (matchedTickers.length === 1 && unknownKeys.length === 0) {
      return { status: "matched", ticker: matchedTickers[0] };
    }
    if (matchedTickers.length > 1) {
      return {
        status: "ambiguous",
        candidates: matchedTickers,
        candidateLabel: rawQuery.trim(),
      };
    }
    if (unknownKeys.length > 0) {
      return { status: "unsupported_ticker", candidate: unknownKeys[0] };
    }

    const candidate = stripFillerForCandidate(queryText);
    const strippedFolded = foldText(candidate);
    if (!candidate || GREETING_PHRASES.includes(strippedFolded) || GREETING_PHRASES.includes(folded)) {
      return { status: "out_of_scope", reason: "no_entity" };
    }
    return { status: "unsupported_ticker", candidate };
  }

  const AMBIGUOUS_PREFIX_CONTEXT_RE =
    /(?:^|[^\p{L}\p{N}_])(?:co phieu|ma co phieu|ma chung khoan|ma|cp|cong ty|tap doan|doanh nghiep|hang|co dong|chung khoan|ceo)\s+$/u;
  const AMBIGUOUS_SUFFIX_CONTEXT_RE =
    /^\s+(?:inc|corp|corporation|company|group|stock|shares|com)(?=$|[^\p{L}\p{N}_])/u;

  function hasAdjacentCompanyContext(foldedSummary, start, end) {
    const before = foldedSummary.slice(0, start);
    const after = foldedSummary.slice(end);
    return AMBIGUOUS_PREFIX_CONTEXT_RE.test(before) || AMBIGUOUS_SUFFIX_CONTEXT_RE.test(after);
  }

  function summaryHasClearEvidenceForTicker(item, ticker, _registry) {
    if (!item || typeof item.summary !== "string") {
      return false;
    }
    const summary = item.summary.trim();
    if (!summary) {
      return false;
    }
    const foldedSummary = foldText(summary);
    const phrases = tickerPhrases(ticker);
    return phrases.some((entry) => {
      const spans = findExactPhraseSpans(foldedSummary, entry.phrase);
      if (spans.length === 0) {
        return false;
      }
      if (!entry.ambiguous) {
        return true;
      }
      return spans.some((span) => hasAdjacentCompanyContext(foldedSummary, span.start, span.end));
    });
  }

  function selectAssistantArticles(allArticles, ticker, timeWindow, registry) {
    if (!timeWindow || timeWindow.noOverlap) {
      return { totalMatched: 0, items: [] };
    }
    const list = Array.isArray(allArticles) ? allArticles : [];
    const seenUrls = new Set();
    const matched = [];

    for (const item of list) {
      if (!item || !Array.isArray(item.tickers) || !item.tickers.includes(ticker.key)) {
        continue;
      }
      const safeUrl = sanitizeHttpUrl(item.url);
      if (!safeUrl || seenUrls.has(safeUrl)) {
        continue;
      }
      const publishedMs = parseValidTimestamp(item.published_at);
      if (publishedMs === null) {
        continue;
      }
      if (publishedMs > timeWindow.nowMs) {
        continue;
      }
      if (publishedMs < timeWindow.effectiveStartMs || publishedMs > timeWindow.effectiveEndMs) {
        continue;
      }
      seenUrls.add(safeUrl);
      const showSummary = summaryHasClearEvidenceForTicker(item, ticker, registry);
      matched.push({
        title: String(item.title || "").trim() || safeUrl,
        publisher: String(item.publisher || "").trim() || "Không rõ nguồn",
        published_at: item.published_at,
        publishedMs,
        safeUrl,
        summary: showSummary ? item.summary.trim() : null,
        showSummary,
      });
    }

    matched.sort((a, b) => b.publishedMs - a.publishedMs);
    return {
      totalMatched: matched.length,
      items: matched.slice(0, MAX_ASSISTANT_ITEMS),
    };
  }

  function buildAssistantAnswer(rawQuery, context) {
    const query = String(rawQuery || "").trim();
    const registry = context && Array.isArray(context.registry) ? context.registry : [];
    const allArticles = context && Array.isArray(context.allArticles) ? context.allArticles : [];
    const snapshotUpdatedAt = context ? context.snapshotUpdatedAt : null;
    const nowDate = context && context.nowDate !== undefined ? context.nowDate : new Date();
    const selectedTickerKey = context ? context.selectedTickerKey : null;
    const forcedTimeWindow = context ? context.forcedTimeWindow : null;

    if (!query && !selectedTickerKey) {
      return { status: "empty" };
    }

    const disclaimer =
      "Thông tin trích trực tiếp từ các bài đã gắn mã trong bản tin hiện có (giờ Việt Nam). Không dự báo giá hay khuyến nghị mua/bán.";

    const timeWindow =
      forcedTimeWindow && forcedTimeWindow.status === "ok"
        ? forcedTimeWindow
        : parseTimeWindow(query, nowDate, snapshotUpdatedAt);

    if (classifyOutOfScope(query)) {
      const isPrice = isPriceLookupQuery(query);
      return {
        status: "out_of_scope",
        title: isPrice ? "Chưa hỗ trợ tra giá cổ phiếu" : "Ngoài phạm vi hỗ trợ",
        snapshotLine: formatSnapshotLine(parseValidTimestamp(snapshotUpdatedAt)),
        coverageNote: "",
        message: isPrice
          ? "Trợ lý chưa hỗ trợ tra giá cổ phiếu, chỉ tra cứu tin đã gắn mã trong bản tin hiện có (tối đa 7 ngày gần nhất). Thử hỏi: “NVDA có tin gì mới?” hoặc “Dược Cửu Long có tin gì trong 3 ngày qua?”."
          : "Trợ lý chỉ tra cứu tin đã gắn mã trong danh mục VN/Mỹ (tối đa 7 ngày gần nhất) từ bản tin hiện có. Chưa hỗ trợ dự báo giá, khuyến nghị mua/bán, dữ liệu giá hay Legal QA. Thử hỏi: “NVDA có tin gì mới?” hoặc “Dược Cửu Long có tin gì trong 3 ngày qua?”.",
        disclaimer,
      };
    }

    if (timeWindow.status === "invalid_time") {
      return {
        status: "invalid_time",
        title: "Khoảng thời gian chưa hỗ trợ",
        snapshotLine: timeWindow.snapshotLine,
        coverageNote: "",
        message: timeWindow.message,
        disclaimer,
      };
    }

    if (selectedTickerKey) {
      const picked = registry.find((t) => t.key === selectedTickerKey);
      if (!picked) {
        return {
          status: "unsupported_ticker",
          title: "Chưa hỗ trợ mã/doanh nghiệp",
          snapshotLine: timeWindow.snapshotLine,
          coverageNote: timeWindow.coverageNote || "",
          message: `“${selectedTickerKey}” chưa có trong danh mục hỗ trợ (10 mã VN trên HOSE và 10 mã Mỹ trên NASDAQ).`,
          disclaimer,
        };
      }
      if (query && !forcedTimeWindow) {
        const conflict = detectSelectedTickerConflict(query, picked, registry, timeWindow);
        if (conflict) {
          return {
            status: "selected_ticker_conflict",
            title: `Đang chọn sẵn ${picked.symbol} (${picked.exchange})`,
            snapshotLine: timeWindow.snapshotLine,
            coverageNote: "",
            selectedTicker: picked,
            mentionedTickers: conflict.mentionedTickers,
            mentionedLabels: conflict.mentionedLabels,
            message: `Trợ lý đang chọn sẵn mã ${picked.symbol} · ${picked.name} (${picked.exchange} — ${marketLabelFor(picked.market)}), nhưng câu hỏi của bạn có nhắc tới ${conflict.summary}. Bấm “Bỏ chọn mã” để hỏi về mã khác, hoặc hỏi lại riêng cho ${picked.symbol}.`,
            disclaimer,
          };
        }
      }
      return buildTickerAnswer(picked, timeWindow, allArticles, registry, disclaimer);
    }

    const resolved = resolveAssistantTickers(query, registry, timeWindow);
    if (resolved.status === "out_of_scope") {
      return {
        status: "out_of_scope",
        title: "Hướng dẫn hỏi đáp",
        snapshotLine: timeWindow.snapshotLine,
        coverageNote: "",
        message:
          "Trợ lý chỉ tra cứu tin đã gắn mã trong danh mục VN/Mỹ (tối đa 7 ngày gần nhất) từ bản tin hiện có. Thử hỏi: “NVDA có tin gì mới?” hoặc “Dược Cửu Long có tin gì trong 3 ngày qua?”.",
        disclaimer,
      };
    }

    if (resolved.status === "unsupported_ticker") {
      return {
        status: "unsupported_ticker",
        title: "Chưa hỗ trợ mã/doanh nghiệp",
        snapshotLine: timeWindow.snapshotLine,
        coverageNote: "",
        message: `“${resolved.candidate}” chưa có trong danh mục hỗ trợ (10 mã VN trên HOSE và 10 mã Mỹ trên NASDAQ).`,
        disclaimer,
      };
    }

    if (resolved.status === "ambiguous") {
      return {
        status: "ambiguous",
        title: `Chọn một mã để xem tin`,
        meta: `${resolved.candidates.length} lựa chọn`,
        snapshotLine: timeWindow.snapshotLine,
        coverageNote: timeWindow.coverageNote || "",
        message: `Phát hiện nhiều mã khớp hoặc nhiều thực thể trong câu hỏi. Vui lòng chọn đúng mã bên dưới để xem tin (${timeWindow.requestedLabel}):`,
        candidates: resolved.candidates,
        timeWindow,
        disclaimer,
      };
    }

    return buildTickerAnswer(resolved.ticker, timeWindow, allArticles, registry, disclaimer);
  }

  function buildTickerAnswer(ticker, timeWindow, allArticles, registry, disclaimer) {
    const selected = selectAssistantArticles(allArticles, ticker, timeWindow, registry);
    const title = `${ticker.symbol} · ${ticker.name} (${ticker.exchange}) — ${timeWindow.label}`;

    if (selected.totalMatched === 0) {
      return {
        status: "valid_no_news",
        title,
        meta: "0 tin phù hợp",
        snapshotLine: timeWindow.snapshotLine,
        coverageNote: timeWindow.coverageNote || "",
        message: `Chưa có tin gắn mã ${ticker.symbol} (${ticker.exchange}) trong ${timeWindow.label} từ bản tin hiện có.`,
        ticker,
        timeWindow,
        items: [],
        totalMatched: 0,
        disclaimer,
      };
    }

    const meta =
      selected.totalMatched > MAX_ASSISTANT_ITEMS
        ? `Hiển thị ${selected.items.length}/${selected.totalMatched} tin mới nhất`
        : `${selected.items.length} tin phù hợp`;

    return {
      status: "answered",
      title,
      meta,
      snapshotLine: timeWindow.snapshotLine,
      coverageNote: timeWindow.coverageNote || "",
      ticker,
      timeWindow,
      items: selected.items,
      totalMatched: selected.totalMatched,
      disclaimer,
    };
  }

  const SYMBOL_RE = /^[A-Z0-9]{1,6}$/;
  const VALID_MARKETS = new Set(["vn", "us"]);

  function marketLabelFor(market) {
    return market === "us" ? "Hoa Kỳ" : market === "vn" ? "Việt Nam" : String(market || "");
  }

  function detectSelectedTickerConflict(query, picked, registry, timeWindow) {
    const resolved = resolveAssistantTickers(query, registry, timeWindow);
    const mentionedTickers = [];
    const mentionedLabels = [];

    if (resolved.status === "matched" && resolved.ticker.key !== picked.key) {
      mentionedTickers.push(resolved.ticker);
      mentionedLabels.push(`${resolved.ticker.symbol} (${resolved.ticker.exchange})`);
    } else if (resolved.status === "ambiguous") {
      const others = resolved.candidates.filter((c) => c.key !== picked.key);
      if (others.length > 0) {
        for (const c of others) {
          mentionedTickers.push(c);
          mentionedLabels.push(`${c.symbol} (${c.exchange})`);
        }
      }
    }

    if (mentionedLabels.length === 0) {
      const folded = foldText(query);
      const keyRe = /(?:^|[^\p{L}\p{N}_])((?:vn|us):[a-z0-9]{1,8})(?=$|[^\p{L}\p{N}_])/giu;
      let match;
      while ((match = keyRe.exec(folded)) !== null) {
        const candidate = match[1].toLowerCase();
        if (candidate !== foldText(picked.key)) {
          const [m, s] = candidate.split(":");
          const label = `${m}:${s.toUpperCase()}`;
          if (!mentionedLabels.includes(label)) {
            mentionedLabels.push(label);
          }
        }
      }
    }

    if (mentionedLabels.length === 0) {
      return null;
    }
    return {
      mentionedTickers,
      mentionedLabels,
      summary: mentionedLabels.join(", "),
    };
  }

  function buildProfileUrl(marketOrTicker, symbol) {
    let market = marketOrTicker;
    let sym = symbol;
    if (marketOrTicker && typeof marketOrTicker === "object") {
      market = marketOrTicker.market;
      sym = marketOrTicker.symbol;
    }
    const cleanMarket = String(market || "").trim().toLowerCase();
    const cleanSymbol = String(sym || "").trim().toUpperCase();
    return `./ticker.html?market=${encodeURIComponent(cleanMarket)}&symbol=${encodeURIComponent(cleanSymbol)}`;
  }

  function parseProfileParams(searchString) {
    const rawSearch = String(searchString || "");
    const params = new URLSearchParams(rawSearch.startsWith("?") ? rawSearch.slice(1) : rawSearch);
    const rawMarket = params.get("market");
    const rawSymbol = params.get("symbol");
    const rawKey = params.get("key");

    const hasMarket = rawMarket !== null && rawMarket.trim() !== "";
    const hasSymbol = rawSymbol !== null && rawSymbol.trim() !== "";

    if (!hasMarket && !hasSymbol && rawKey !== null && rawKey.trim() !== "") {
      const keyMatch = /^([a-zA-Z]{2}):([a-zA-Z0-9]{1,6})$/.exec(rawKey.trim());
      if (keyMatch) {
        const market = keyMatch[1].toLowerCase();
        const symbol = keyMatch[2].toUpperCase();
        if (VALID_MARKETS.has(market) && SYMBOL_RE.test(symbol)) {
          return {
            valid: true,
            market,
            symbol,
            key: `${market}:${symbol}`,
            normalizedFromKey: true,
            canonicalUrl: buildProfileUrl(market, symbol),
          };
        }
      }
      return {
        valid: false,
        reason: "invalid_params",
        rawKey: rawKey.trim(),
        message: `Tham số mã “${rawKey.trim()}” không hợp lệ. Vui lòng dùng định dạng ?market=vn&symbol=FPT hoặc ?market=us&symbol=NVDA.`,
      };
    }

    const market = hasMarket ? rawMarket.trim().toLowerCase() : "";
    const symbol = hasSymbol ? rawSymbol.trim().toUpperCase() : "";

    if (!hasMarket && hasSymbol && SYMBOL_RE.test(symbol)) {
      return {
        valid: false,
        reason: "missing_market",
        symbol,
        message: `Thiếu tham số thị trường (market=vn hoặc market=us) cho mã “${symbol}”.`,
      };
    }

    if (!VALID_MARKETS.has(market) || !SYMBOL_RE.test(symbol)) {
      return {
        valid: false,
        reason: "invalid_params",
        market,
        symbol,
        message:
          "Đường dẫn hồ sơ thiếu hoặc sai tham số market/symbol. Vui lòng chọn một mã từ bản tin hoặc dùng dạng ?market=vn&symbol=FPT.",
      };
    }

    return {
      valid: true,
      market,
      symbol,
      key: `${market}:${symbol}`,
      normalizedFromKey: false,
      canonicalUrl: buildProfileUrl(market, symbol),
    };
  }

  function resolveProfileTicker(parsedParams, registry) {
    const safeRegistry = Array.isArray(registry) ? registry : [];
    if (!parsedParams || !parsedParams.valid) {
      if (parsedParams && parsedParams.reason === "missing_market" && parsedParams.symbol) {
        const suggestions = safeRegistry.filter(
          (t) => t && String(t.symbol || "").toUpperCase() === parsedParams.symbol
        );
        return {
          status: "invalid_params",
          reason: "missing_market",
          suggestions,
          message:
            suggestions.length > 0
              ? `Thiếu thị trường cho mã “${parsedParams.symbol}”. Vui lòng chọn đúng mã kèm thị trường bên dưới:`
              : `Thiếu thị trường (vn hoặc us) và mã “${parsedParams.symbol}” cũng chưa có trong danh mục hỗ trợ.`,
        };
      }
      return {
        status: "invalid_params",
        reason: (parsedParams && parsedParams.reason) || "invalid_params",
        suggestions: [],
        message:
          (parsedParams && parsedParams.message) ||
          "Tham số đường dẫn hồ sơ không hợp lệ.",
      };
    }

    const ticker = safeRegistry.find((t) => t && t.key === parsedParams.key);
    if (!ticker) {
      return {
        status: "unsupported_ticker",
        requestedKey: parsedParams.key,
        market: parsedParams.market,
        symbol: parsedParams.symbol,
        message: `Mã “${parsedParams.key}” chưa có trong danh mục hỗ trợ (10 mã VN trên HOSE và 10 mã Mỹ trên NASDAQ).`,
      };
    }

    return { status: "ok", ticker };
  }

  function selectProfileArticles(allArticles, ticker, snapshotUpdatedAt, nowDate) {
    const list = Array.isArray(allArticles) ? allArticles : [];
    const nowMs = parseValidTimestamp(nowDate) ?? Date.now();
    const snapshotMs = parseValidTimestamp(snapshotUpdatedAt);
    const snapshotKnown = snapshotMs !== null;
    const windowEndMs = snapshotKnown ? snapshotMs : nowMs;
    const windowStartMs = windowEndMs - MAX_WINDOW_DAYS * DAY_MS;

    const allMissingTickers =
      list.length > 0 && list.every((item) => !item || !Array.isArray(item.tickers));

    const seenUrls = new Set();
    const items = [];

    for (const item of list) {
      if (!item || !Array.isArray(item.tickers) || !item.tickers.includes(ticker.key)) {
        continue;
      }
      const safeUrl = sanitizeHttpUrl(item.url);
      if (!safeUrl || seenUrls.has(safeUrl)) {
        continue;
      }
      const publishedMs = parseValidTimestamp(item.published_at);
      if (publishedMs === null || publishedMs < windowStartMs || publishedMs > windowEndMs) {
        continue;
      }
      seenUrls.add(safeUrl);
      const rawSummary = typeof item.summary === "string" ? item.summary.trim() : "";
      items.push({
        title: String(item.title || "").trim() || safeUrl,
        publisher: String(item.publisher || "").trim() || "Không rõ nguồn",
        published_at: item.published_at,
        publishedMs,
        safeUrl,
        summary: rawSummary.length > 0 ? rawSummary : null,
      });
    }

    items.sort((a, b) => {
      if (b.publishedMs !== a.publishedMs) {
        return b.publishedMs - a.publishedMs;
      }
      return a.safeUrl.localeCompare(b.safeUrl);
    });

    return {
      items,
      windowStartMs,
      windowEndMs,
      snapshotMs,
      snapshotKnown,
      snapshotLine: formatSnapshotLine(snapshotMs),
      allMissingTickers,
    };
  }

  function buildTickerProfile(searchString, context) {
    const registry = context && Array.isArray(context.registry) ? context.registry : [];
    const allArticles = context && Array.isArray(context.allArticles) ? context.allArticles : [];
    const snapshotUpdatedAt = context ? context.snapshotUpdatedAt : null;
    const nowDate = context && context.nowDate !== undefined ? context.nowDate : new Date();
    const unavailable = context && Array.isArray(context.unavailable) ? context.unavailable : [];

    const parsed = parseProfileParams(searchString);
    const resolved = resolveProfileTicker(parsed, registry);
    const snapshotMs = parseValidTimestamp(snapshotUpdatedAt);
    const snapshotLine = formatSnapshotLine(snapshotMs);

    if (resolved.status !== "ok") {
      return {
        status: resolved.status,
        reason: resolved.reason || resolved.status,
        requestedKey: resolved.requestedKey || null,
        suggestions: resolved.suggestions || [],
        snapshotLine,
        message: resolved.message,
        documentTitle: "Không tìm thấy mã hỗ trợ | Bản tin thị trường",
      };
    }

    const ticker = resolved.ticker;
    const selected = selectProfileArticles(allArticles, ticker, snapshotUpdatedAt, nowDate);
    const marketLabel = marketLabelFor(ticker.market);

    return {
      status: selected.items.length > 0 ? "has_articles" : "valid_no_news",
      ticker,
      marketLabel,
      canonicalUrl: parsed.canonicalUrl,
      normalizedFromKey: Boolean(parsed.normalizedFromKey),
      snapshotMs: selected.snapshotMs,
      snapshotKnown: selected.snapshotKnown,
      snapshotLine: selected.snapshotLine,
      windowStartMs: selected.windowStartMs,
      windowEndMs: selected.windowEndMs,
      items: selected.items,
      allMissingTickers: selected.allMissingTickers,
      unavailableCount: unavailable.length,
      documentTitle: `${ticker.symbol} · ${ticker.name} (${ticker.exchange}) | Bản tin thị trường`,
    };
  }

  const WATCHLIST_KEY = "market-brief:watchlist";
  const WATCHLIST_VERSION = 1;
  const MAX_WATCHLIST_ITEMS = 50;
  const WATCHLIST_KEY_RE = /^(vn|us):([a-z0-9]{1,6})$/i;

  function normalizeWatchlistKey(raw) {
    if (typeof raw !== "string") {
      return null;
    }
    const match = WATCHLIST_KEY_RE.exec(raw.trim());
    if (!match) {
      return null;
    }
    const market = match[1].toLowerCase();
    const symbol = match[2].toUpperCase();
    if (!VALID_MARKETS.has(market) || !SYMBOL_RE.test(symbol)) {
      return null;
    }
    return `${market}:${symbol}`;
  }

  function dedupeWatchlistKeys(rawKeys) {
    if (!Array.isArray(rawKeys)) {
      return [];
    }
    const seen = new Set();
    const result = [];
    for (const raw of rawKeys) {
      const normalized = normalizeWatchlistKey(raw);
      if (!normalized || seen.has(normalized)) {
        continue;
      }
      seen.add(normalized);
      result.push(normalized);
      if (result.length >= MAX_WATCHLIST_ITEMS) {
        break;
      }
    }
    return result;
  }

  function getSafeLocalStorage(targetWindow) {
    const win =
      targetWindow !== undefined
        ? targetWindow
        : typeof window !== "undefined"
          ? window
          : null;
    if (!win) {
      return null;
    }
    try {
      const store = win.localStorage;
      if (
        !store ||
        typeof store.getItem !== "function" ||
        typeof store.setItem !== "function"
      ) {
        return null;
      }
      return store;
    } catch (_err) {
      return null;
    }
  }

  function classifyStorageError(err) {
    if (err && (err.name === "QuotaExceededError" || err.code === 22 || err.code === 1014)) {
      return "quota_exceeded";
    }
    if (err && (err.name === "SecurityError" || err.code === 18)) {
      return "storage_blocked";
    }
    return "write_error";
  }

  function isPlainObject(value) {
    return Boolean(value) && typeof value === "object" && !Array.isArray(value);
  }

  function readWatchlist(storage) {
    if (
      !storage ||
      typeof storage.getItem !== "function"
    ) {
      return {
        keys: [],
        storageAvailable: false,
        corrupted: false,
        errorType: "read_error",
        errorMessage:
          "Trình duyệt đang chặn hoặc không hỗ trợ đọc dữ liệu cục bộ (localStorage). Danh sách theo dõi tạm chưa thể tải.",
        rawValue: null,
      };
    }

    let rawValue;
    try {
      rawValue = storage.getItem(WATCHLIST_KEY);
    } catch (_err) {
      return {
        keys: [],
        storageAvailable: false,
        corrupted: false,
        errorType: "read_error",
        errorMessage:
          "Không thể đọc danh sách theo dõi từ trình duyệt (localStorage bị chặn hoặc gặp lỗi đọc).",
        rawValue: null,
      };
    }

    if (rawValue === null || rawValue === undefined || rawValue === "") {
      return {
        keys: [],
        storageAvailable: true,
        corrupted: false,
        errorType: null,
        errorMessage: null,
        rawValue: rawValue === undefined ? null : rawValue,
      };
    }

    let parsed;
    try {
      parsed = JSON.parse(rawValue);
    } catch (_err) {
      return {
        keys: [],
        storageAvailable: true,
        corrupted: true,
        errorType: "corrupted_data",
        errorMessage:
          "Dữ liệu danh sách theo dõi bị hỏng (JSON không hợp lệ). Dữ liệu gốc vẫn được giữ nguyên; bấm “Đặt lại danh sách” nếu bạn muốn tạo danh sách mới.",
        rawValue,
      };
    }

    if (!isPlainObject(parsed)) {
      return {
        keys: [],
        storageAvailable: true,
        corrupted: true,
        errorType: "corrupted_data",
        errorMessage:
          "Dữ liệu danh sách theo dõi sai định dạng (schema không hợp lệ). Dữ liệu gốc vẫn được giữ nguyên; bấm “Đặt lại danh sách” nếu bạn muốn tạo danh sách mới.",
        rawValue,
      };
    }

    if (parsed.version !== WATCHLIST_VERSION) {
      return {
        keys: [],
        storageAvailable: true,
        corrupted: true,
        errorType: "unsupported_version",
        errorMessage: `Dữ liệu danh sách theo dõi dùng phiên bản chưa hỗ trợ (${String(parsed.version)}). Dữ liệu gốc vẫn được giữ nguyên; bấm “Đặt lại danh sách” nếu bạn muốn tạo danh sách mới.`,
        rawValue,
      };
    }

    if (!Array.isArray(parsed.keys)) {
      return {
        keys: [],
        storageAvailable: true,
        corrupted: true,
        errorType: "corrupted_data",
        errorMessage:
          "Dữ liệu danh sách theo dõi thiếu mảng mã hợp lệ. Dữ liệu gốc vẫn được giữ nguyên; bấm “Đặt lại danh sách” nếu bạn muốn tạo danh sách mới.",
        rawValue,
      };
    }

    return {
      keys: dedupeWatchlistKeys(parsed.keys),
      storageAvailable: true,
      corrupted: false,
      errorType: null,
      errorMessage: null,
      rawValue,
    };
  }

  function writeWatchlist(storage, keys) {
    const normalized = dedupeWatchlistKeys(keys);
    if (!storage || typeof storage.setItem !== "function") {
      return {
        ok: false,
        keys: normalized,
        errorType: "write_error",
        errorReason: "storage_blocked",
        errorMessage:
          "Thao tác chưa được lưu vì trình duyệt đang chặn lưu cục bộ (localStorage). Danh sách đã lưu trước đó vẫn giữ nguyên.",
      };
    }

    const payload = JSON.stringify({
      version: WATCHLIST_VERSION,
      keys: normalized,
      updatedAt: new Date().toISOString(),
    });

    try {
      storage.setItem(WATCHLIST_KEY, payload);
      return {
        ok: true,
        keys: normalized,
        errorType: null,
        errorReason: null,
        errorMessage: null,
      };
    } catch (err) {
      const reason = classifyStorageError(err);
      const message =
        reason === "quota_exceeded"
          ? "Thao tác chưa được lưu vì bộ nhớ cục bộ (localStorage) đã đầy. Danh sách đã lưu trước đó vẫn giữ nguyên."
          : "Thao tác chưa được lưu vì không thể ghi vào bộ nhớ cục bộ (localStorage). Danh sách đã lưu trước đó vẫn giữ nguyên.";
      return {
        ok: false,
        keys: normalized,
        errorType: "write_error",
        errorReason: reason,
        errorMessage: message,
      };
    }
  }

  function selectWatchlistArticles(allArticles, watchedKeys, snapshotUpdatedAt, nowDate) {
    const normalizedWatched = dedupeWatchlistKeys(watchedKeys);
    const watchedSet = new Set(normalizedWatched);
    const list = Array.isArray(allArticles) ? allArticles : [];
    const nowMs = parseValidTimestamp(nowDate) ?? Date.now();
    const snapshotMs = parseValidTimestamp(snapshotUpdatedAt);
    const snapshotKnown = snapshotMs !== null;
    const windowEndMs = snapshotKnown ? snapshotMs : nowMs;
    const windowStartMs = windowEndMs - MAX_WINDOW_DAYS * DAY_MS;

    if (watchedSet.size === 0) {
      return {
        items: [],
        matchedKeySet: new Set(),
        windowStartMs,
        windowEndMs,
        snapshotMs,
        snapshotKnown,
        snapshotLine: formatSnapshotLine(snapshotMs),
        allMissingTickers: false,
      };
    }

    const allMissingTickers =
      list.length > 0 && list.every((item) => !item || !Array.isArray(item.tickers));

    const byUrl = new Map();
    const matchedKeySet = new Set();

    for (const item of list) {
      if (!item || !Array.isArray(item.tickers)) {
        continue;
      }
      const matchedKeys = [];
      for (const rawKey of item.tickers) {
        const key = normalizeWatchlistKey(rawKey);
        if (key && watchedSet.has(key) && !matchedKeys.includes(key)) {
          matchedKeys.push(key);
        }
      }
      if (matchedKeys.length === 0) {
        continue;
      }
      const safeUrl = sanitizeHttpUrl(item.url);
      if (!safeUrl) {
        continue;
      }
      const publishedMs = parseValidTimestamp(item.published_at);
      if (publishedMs === null || publishedMs < windowStartMs || publishedMs > windowEndMs) {
        continue;
      }
      for (const key of matchedKeys) {
        matchedKeySet.add(key);
      }
      const rawSummary = typeof item.summary === "string" ? item.summary.trim() : "";
      if (byUrl.has(safeUrl)) {
        const existing = byUrl.get(safeUrl);
        for (const key of matchedKeys) {
          if (!existing.matchedKeys.includes(key)) {
            existing.matchedKeys.push(key);
          }
        }
        if (!existing.summary && rawSummary.length > 0) {
          existing.summary = rawSummary;
        }
        continue;
      }
      byUrl.set(safeUrl, {
        title: String(item.title || "").trim() || safeUrl,
        publisher: String(item.publisher || "").trim() || "Không rõ nguồn",
        published_at: item.published_at,
        publishedMs,
        safeUrl,
        summary: rawSummary.length > 0 ? rawSummary : null,
        matchedKeys,
      });
    }

    const items = Array.from(byUrl.values()).sort((a, b) => {
      if (b.publishedMs !== a.publishedMs) {
        return b.publishedMs - a.publishedMs;
      }
      return a.safeUrl.localeCompare(b.safeUrl);
    });

    return {
      items,
      matchedKeySet,
      windowStartMs,
      windowEndMs,
      snapshotMs,
      snapshotKnown,
      snapshotLine: formatSnapshotLine(snapshotMs),
      allMissingTickers,
    };
  }

  function resolveWatchlistState(watchlistRead, context) {
    const keys =
      watchlistRead && Array.isArray(watchlistRead.keys)
        ? dedupeWatchlistKeys(watchlistRead.keys)
        : [];
    const safeRegistry = context && Array.isArray(context.registry) ? context.registry : [];
    const allArticles = context && Array.isArray(context.allArticles) ? context.allArticles : [];
    const snapshotUpdatedAt = context ? context.snapshotUpdatedAt : null;
    const nowDate = context && context.nowDate !== undefined ? context.nowDate : new Date();
    const unavailable = context && Array.isArray(context.unavailable) ? context.unavailable : [];
    const dataLoaded = Boolean(context && context.dataLoaded);
    const loadError = context ? context.loadError : null;

    const registryByKey = new Map();
    for (const ticker of safeRegistry) {
      if (ticker && ticker.key) {
        registryByKey.set(ticker.key, ticker);
      }
    }

    const entries = keys.map((key) => {
      const [market, symbol] = key.split(":");
      if (dataLoaded && !loadError) {
        const ticker = registryByKey.get(key) || null;
        return {
          key,
          market,
          symbol,
          ticker,
          supported: Boolean(ticker),
          profileUrl: ticker ? buildProfileUrl(ticker) : null,
        };
      }
      return {
        key,
        market,
        symbol,
        ticker: null,
        supported: null,
        profileUrl: buildProfileUrl(market, symbol),
      };
    });

    let status;
    let selected = {
      items: [],
      matchedKeySet: new Set(),
      snapshotMs: parseValidTimestamp(snapshotUpdatedAt),
      snapshotKnown: parseValidTimestamp(snapshotUpdatedAt) !== null,
      snapshotLine: formatSnapshotLine(parseValidTimestamp(snapshotUpdatedAt)),
      allMissingTickers: false,
    };

    if (loadError) {
      status = "load_error";
    } else if (keys.length === 0) {
      status = "empty";
    } else if (!dataLoaded) {
      status = "loading";
    } else {
      selected = selectWatchlistArticles(allArticles, keys, snapshotUpdatedAt, nowDate);
      status = selected.items.length > 0 ? "has_articles" : "watched_no_news";
    }

    return {
      status,
      keys,
      entries,
      items: selected.items,
      matchedKeySet: selected.matchedKeySet,
      snapshotMs: selected.snapshotMs,
      snapshotKnown: selected.snapshotKnown,
      snapshotLine: selected.snapshotLine,
      allMissingTickers: selected.allMissingTickers,
      unavailableCount: unavailable.length,
    };
  }

  const exportedApi = {
    foldText,
    parseValidTimestamp,
    formatStamp,
    formatStampFull,
    sanitizeHttpUrl,
    startOfIctDayMs,
    parseTimeWindow,
    classifyOutOfScope,
    resolveAssistantTickers,
    summaryHasClearEvidenceForTicker,
    selectAssistantArticles,
    buildAssistantAnswer,
    buildProfileUrl,
    parseProfileParams,
    resolveProfileTicker,
    selectProfileArticles,
    buildTickerProfile,
    WATCHLIST_KEY,
    WATCHLIST_VERSION,
    MAX_WATCHLIST_ITEMS,
    normalizeWatchlistKey,
    dedupeWatchlistKeys,
    getSafeLocalStorage,
    readWatchlist,
    writeWatchlist,
    selectWatchlistArticles,
    resolveWatchlistState,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = exportedApi;
  }

  if (typeof document === "undefined") {
    return;
  }

  const form = document.getElementById("ticker-search-form");
  const input = document.getElementById("ticker-search-input");
  const clearBtn = document.getElementById("ticker-search-clear");
  const resultsEl = document.getElementById("search-results");
  const marketsEl = document.getElementById("bulletin-markets");

  const profileEl = document.getElementById("ticker-profile");

  const watchlistPanelEl = document.getElementById("watchlist-panel");
  const watchlistMetaEl = document.getElementById("watchlist-meta");
  const watchlistFeedbackEl = document.getElementById("watchlist-feedback");
  const watchlistContentEl = document.getElementById("watchlist-content");

  const assistantForm = document.getElementById("assistant-form");
  const assistantInput = document.getElementById("assistant-input");
  const assistantContextEl = document.getElementById("assistant-context");
  const assistantClearBtn = document.getElementById("assistant-clear");
  const assistantOutputEl = document.getElementById("assistant-output");

  const isHomePage = Boolean(form && input && clearBtn && resultsEl && marketsEl);
  const isProfilePage = Boolean(profileEl);

  if (!isHomePage && !isProfilePage) {
    return;
  }

  let registry = [];
  let allArticles = [];
  let bulletinUpdatedAt = null;
  let bulletinUnavailable = [];
  let loadError = null;
  let dataLoaded = false;
  let pendingAssistantQuery = null;
  let activeAssistantTickerKey = null;
  let watchlistState = readWatchlist(getSafeLocalStorage());
  let watchlistFeedback = null;
  let watchlistFeedbackIsAlert = false;
  const defaultAssistantPlaceholder = assistantInput ? assistantInput.placeholder || "" : "";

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

  function isWatchedKey(key) {
    const normalized = normalizeWatchlistKey(key);
    return Boolean(normalized && watchlistState.keys.includes(normalized));
  }

  function formatWatchlistLabel(key) {
    const entry = registry.find((t) => t && t.key === key);
    if (entry) {
      return `${entry.symbol} (${entry.exchange})`;
    }
    return key;
  }

  function updateWatchlistToggleButton(btn, key) {
    const watched = isWatchedKey(key);
    btn.setAttribute("aria-pressed", watched ? "true" : "false");
    btn.textContent = watched ? "✓ Đang theo dõi" : "+ Theo dõi";
    const label = formatWatchlistLabel(key);
    btn.setAttribute("aria-label", watched ? `Bỏ theo dõi ${label}` : `Theo dõi ${label}`);
  }

  function createWatchlistButton(tickerOrKey, options) {
    const key = normalizeWatchlistKey(
      typeof tickerOrKey === "string" ? tickerOrKey : tickerOrKey && tickerOrKey.key
    );
    const btn = el("button", options && options.compact ? "watchlist-toggle watchlist-toggle-compact" : "watchlist-toggle");
    btn.type = "button";
    if (options && options.id) {
      btn.id = options.id;
    }
    if (key) {
      btn.setAttribute("data-watchlist-key", key);
      updateWatchlistToggleButton(btn, key);
      btn.addEventListener("click", function () {
        toggleWatchlistTicker(key);
      });
    }
    return btn;
  }

  function syncWatchlistButtons() {
    if (typeof document.querySelectorAll === "function") {
      const buttons = document.querySelectorAll("[data-watchlist-key]");
      for (const btn of buttons) {
        const key = btn.getAttribute("data-watchlist-key");
        if (key) {
          updateWatchlistToggleButton(btn, key);
        }
      }
    }
    const profileBtn =
      typeof document.getElementById === "function"
        ? document.getElementById("profile-watchlist-toggle")
        : null;
    if (profileBtn && typeof profileBtn.getAttribute === "function") {
      const key = profileBtn.getAttribute("data-watchlist-key");
      if (key) {
        updateWatchlistToggleButton(profileBtn, key);
      }
    }
  }

  function renderProfileWatchlistFeedback() {
    if (!isProfilePage) {
      return;
    }
    const container =
      typeof document.getElementById === "function"
        ? document.getElementById("profile-watchlist-feedback")
        : null;
    if (!container) {
      return;
    }
    clearNode(container);
    const message = watchlistFeedback || (!watchlistState.storageAvailable || watchlistState.corrupted ? watchlistState.errorMessage : null);
    if (!message) {
      container.hidden = true;
      return;
    }
    const box = el("div", "search-error watchlist-alert");
    box.setAttribute("role", watchlistFeedbackIsAlert || watchlistState.corrupted ? "alert" : "status");
    box.appendChild(el("p", null, message));
    if (watchlistState.corrupted) {
      const resetBtn = el("button", "watchlist-reset", "Đặt lại danh sách");
      resetBtn.type = "button";
      resetBtn.addEventListener("click", function () {
        resetWatchlist();
      });
      box.appendChild(resetBtn);
    }
    container.appendChild(box);
    container.hidden = false;
  }

  function buildWatchlistChips(entries) {
    const registryByKey = new Map();
    for (const ticker of registry) {
      if (ticker && ticker.key) {
        registryByKey.set(ticker.key, ticker);
      }
    }
    const list = el("ul", "watchlist-chips");
    list.setAttribute("aria-label", "Danh sách mã đang theo dõi");
    for (const entry of entries) {
      const li = el(
        "li",
        entry.supported === false ? "watchlist-chip-row watchlist-chip-stale" : "watchlist-chip-row"
      );
      if (entry.supported === false) {
        li.appendChild(
          el("span", "watchlist-chip-stale-label", `${entry.key} · Không còn trong danh mục hỗ trợ`)
        );
      } else {
        const ticker = entry.ticker || registryByKey.get(entry.key);
        const label = ticker ? `${ticker.symbol} · ${ticker.exchange}` : entry.key;
        const link = el("a", "ticker-chip", label);
        link.href = entry.profileUrl || buildProfileUrl(entry.market, entry.symbol);
        li.appendChild(link);
      }
      const removeBtn = el("button", "watchlist-remove", "×");
      removeBtn.type = "button";
      removeBtn.setAttribute("data-watchlist-remove", entry.key);
      removeBtn.setAttribute(
        "aria-label",
        entry.supported === false
          ? `Bỏ ${entry.key} khỏi danh sách`
          : `Bỏ theo dõi ${formatWatchlistLabel(entry.key)}`
      );
      removeBtn.addEventListener("click", function () {
        removeWatchlistTicker(entry.key);
      });
      li.appendChild(removeBtn);
      list.appendChild(li);
    }
    return list;
  }

  function renderWatchlistPanel() {
    if (!watchlistPanelEl || !watchlistContentEl) {
      return;
    }

    const view = resolveWatchlistState(watchlistState, {
      registry,
      allArticles,
      snapshotUpdatedAt: bulletinUpdatedAt,
      unavailable: bulletinUnavailable,
      dataLoaded,
      loadError,
      nowDate: new Date(),
    });

    if (watchlistMetaEl) {
      if (view.keys.length === 0) {
        watchlistMetaEl.textContent = "0 mã";
      } else if (view.status === "has_articles") {
        watchlistMetaEl.textContent = `${view.keys.length} mã · ${view.items.length} tin trong 7 ngày`;
      } else {
        watchlistMetaEl.textContent = `${view.keys.length} mã`;
      }
    }

    if (watchlistFeedbackEl) {
      clearNode(watchlistFeedbackEl);
      const storageMsg =
        !watchlistState.storageAvailable || watchlistState.corrupted
          ? watchlistState.errorMessage
          : null;
      const messages = [];
      if (storageMsg) {
        messages.push({ text: storageMsg, isResettable: Boolean(watchlistState.corrupted), isAlert: Boolean(watchlistState.corrupted) });
      }
      if (watchlistFeedback && watchlistFeedback !== storageMsg) {
        messages.push({ text: watchlistFeedback, isResettable: false, isAlert: watchlistFeedbackIsAlert });
      }
      if (messages.length === 0) {
        watchlistFeedbackEl.hidden = true;
      } else {
        for (const msg of messages) {
          const box = el("div", "search-error watchlist-alert");
          box.setAttribute("role", msg.isAlert ? "alert" : "status");
          box.appendChild(el("p", null, msg.text));
          if (msg.isResettable) {
            const resetBtn = el("button", "watchlist-reset", "Đặt lại danh sách");
            resetBtn.type = "button";
            resetBtn.addEventListener("click", function () {
              resetWatchlist();
            });
            box.appendChild(resetBtn);
          }
          watchlistFeedbackEl.appendChild(box);
        }
        watchlistFeedbackEl.hidden = false;
      }
    }

    clearNode(watchlistContentEl);

    if (view.status === "load_error") {
      if (view.entries.length > 0) {
        watchlistContentEl.appendChild(buildWatchlistChips(view.entries));
      }
      const box = el("div", "search-error watchlist-alert");
      box.setAttribute("role", "alert");
      box.appendChild(
        el(
          "p",
          null,
          "Không thể tải dữ liệu bản tin (bulletin.json hoặc tickers.json). Danh sách mã theo dõi vẫn được giữ nguyên."
        )
      );
      const retryBtn = el("button", "search-button", "Thử tải lại");
      retryBtn.type = "button";
      retryBtn.addEventListener("click", function () {
        loadError = null;
        renderWatchlistPanel();
        fetchAndInit();
      });
      box.appendChild(retryBtn);
      watchlistContentEl.appendChild(box);
      return;
    }

    if (view.status === "empty") {
      watchlistContentEl.appendChild(
        el(
          "p",
          "empty",
          "Chưa theo dõi mã nào. Tìm mã ở trên hoặc mở trang hồ sơ cổ phiếu rồi bấm “+ Theo dõi” để xem tin mới tại đây."
        )
      );
      return;
    }

    watchlistContentEl.appendChild(buildWatchlistChips(view.entries));

    if (view.status === "loading") {
      watchlistContentEl.appendChild(
        el("p", "notice", "Đang tải tin mới cho các mã theo dõi...")
      );
      return;
    }

    if (view.snapshotLine) {
      watchlistContentEl.appendChild(el("p", "watchlist-snapshot", view.snapshotLine));
    }

    if (view.unavailableCount > 0) {
      watchlistContentEl.appendChild(
        el(
          "p",
          "notice",
          "Một số nguồn RSS đang gián đoạn. Danh sách giữ các tin còn trong thời hạn hiển thị."
        )
      );
    }

    if (view.status === "watched_no_news") {
      watchlistContentEl.appendChild(
        el(
          "p",
          "empty",
          "Chưa có tin mới trong cửa sổ 7 ngày của bản tin cho các mã bạn đang theo dõi."
        )
      );
      if (view.allMissingTickers) {
        watchlistContentEl.appendChild(
          el("p", "notice", "Dữ liệu bản tin hiện tại chưa có thông tin gắn mã.")
        );
      }
      return;
    }

    const registryByKey = new Map();
    for (const ticker of registry) {
      if (ticker && ticker.key) {
        registryByKey.set(ticker.key, ticker);
      }
    }

    const list = el("ul", "stories watchlist-stories");
    for (const item of view.items) {
      list.appendChild(
        buildStoryCard(item, {
          fullStamp: true,
          matchedKeys: item.matchedKeys,
          registryByKey,
        })
      );
    }
    watchlistContentEl.appendChild(list);
  }

  function syncWatchlistUI() {
    syncWatchlistButtons();
    renderWatchlistPanel();
    renderProfileWatchlistFeedback();
  }

  function preserveKeysOnReadError(latest) {
    return {
      keys: watchlistState.keys.slice(),
      storageAvailable: false,
      corrupted: false,
      errorType: latest.errorType,
      errorMessage: latest.errorMessage,
      rawValue: null,
    };
  }

  function mutateWatchlist(mutator) {
    const storage = getSafeLocalStorage();
    const latest = readWatchlist(storage);

    if (!latest.storageAvailable) {
      watchlistState = preserveKeysOnReadError(latest);
      watchlistFeedback =
        "Thao tác chưa được lưu vì trình duyệt đang chặn hoặc không đọc được dữ liệu cục bộ (localStorage). Danh sách đã lưu trước đó vẫn giữ nguyên.";
      watchlistFeedbackIsAlert = true;
      syncWatchlistUI();
      return { ok: false, reason: "read_error" };
    }

    watchlistState = latest;

    if (latest.corrupted) {
      watchlistFeedback =
        "Thao tác chưa được lưu để tránh ghi đè dữ liệu gốc đang bị lỗi hoặc chưa hỗ trợ phiên bản. Bấm “Đặt lại danh sách” nếu bạn muốn tạo danh sách mới.";
      watchlistFeedbackIsAlert = true;
      syncWatchlistUI();
      return { ok: false, reason: latest.errorType };
    }

    const nextKeys = dedupeWatchlistKeys(mutator(latest.keys.slice()));
    const result = writeWatchlist(storage, nextKeys);
    if (!result.ok) {
      watchlistFeedback = result.errorMessage;
      watchlistFeedbackIsAlert = true;
      syncWatchlistUI();
      return { ok: false, reason: result.errorReason };
    }

    watchlistState = {
      keys: result.keys,
      storageAvailable: true,
      corrupted: false,
      errorType: null,
      errorMessage: null,
      rawValue: null,
    };
    watchlistFeedback = null;
    watchlistFeedbackIsAlert = false;
    syncWatchlistUI();
    return { ok: true, keys: result.keys };
  }

  function toggleWatchlistTicker(rawKey) {
    const key = normalizeWatchlistKey(rawKey);
    if (!key) {
      return { ok: false, reason: "invalid_key" };
    }
    return mutateWatchlist(function (keys) {
      if (keys.includes(key)) {
        return keys.filter((k) => k !== key);
      }
      return [...keys, key];
    });
  }

  function removeWatchlistTicker(rawKey) {
    const key = normalizeWatchlistKey(rawKey);
    if (!key) {
      return { ok: false, reason: "invalid_key" };
    }
    return mutateWatchlist(function (keys) {
      return keys.filter((k) => k !== key);
    });
  }

  function resetWatchlist() {
    const storage = getSafeLocalStorage();
    const result = writeWatchlist(storage, []);
    if (!result.ok) {
      watchlistFeedback = result.errorMessage;
      watchlistFeedbackIsAlert = true;
      syncWatchlistUI();
      return { ok: false, reason: result.errorReason };
    }
    watchlistState = {
      keys: [],
      storageAvailable: true,
      corrupted: false,
      errorType: null,
      errorMessage: null,
      rawValue: null,
    };
    watchlistFeedback = null;
    watchlistFeedbackIsAlert = false;
    syncWatchlistUI();
    return { ok: true, keys: [] };
  }

  function loadMarketData() {
    return Promise.all([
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
    ]).then(([bulletin, tickers]) => {
      if (
        !bulletin ||
        typeof bulletin !== "object" ||
        !bulletin.articles ||
        typeof bulletin.articles !== "object" ||
        !Array.isArray(bulletin.articles.vn) ||
        !Array.isArray(bulletin.articles.us) ||
        !Array.isArray(tickers)
      ) {
        throw new Error("Invalid data format");
      }
      registry = tickers;
      bulletinUpdatedAt = typeof bulletin.updated_at === "string" ? bulletin.updated_at : null;
      bulletinUnavailable = Array.isArray(bulletin.unavailable) ? bulletin.unavailable : [];
      allArticles = [...bulletin.articles.vn, ...bulletin.articles.us];
      loadError = null;
      dataLoaded = true;
    });
  }

  function restoreBulletin() {
    if (!isHomePage) {
      return;
    }
    resultsEl.hidden = true;
    clearNode(resultsEl);
    marketsEl.hidden = false;
    clearBtn.hidden = input.value.trim().length === 0;
  }

  function renderLoadError() {
    if (!isHomePage) {
      return;
    }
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

  function updateAssistantContextUI() {
    if (!assistantContextEl || !assistantInput) {
      return;
    }
    const activeTicker = activeAssistantTickerKey
      ? registry.find((t) => t.key === activeAssistantTickerKey)
      : null;

    clearNode(assistantContextEl);
    if (!activeTicker) {
      assistantContextEl.hidden = true;
      assistantInput.placeholder = defaultAssistantPlaceholder;
      return;
    }

    const label = el("span", null);
    label.appendChild(document.createTextNode("Đang chọn sẵn: "));
    label.appendChild(el("strong", null, activeTicker.symbol));
    label.appendChild(
      document.createTextNode(
        ` · ${activeTicker.name} (${activeTicker.exchange} — ${marketLabelFor(activeTicker.market)})`
      )
    );
    assistantContextEl.appendChild(label);

    const clearSelectionBtn = el("button", "assistant-context-clear", "Bỏ chọn mã");
    clearSelectionBtn.type = "button";
    clearSelectionBtn.addEventListener("click", function () {
      clearActiveAssistantTicker(true);
    });
    assistantContextEl.appendChild(clearSelectionBtn);

    assistantContextEl.hidden = false;
    assistantInput.placeholder = `Hỏi về ${activeTicker.symbol} (${activeTicker.exchange}), ví dụ: "Có tin gì mới?" hoặc "3 ngày qua có tin gì?"`;
  }

  function setActiveAssistantTicker(ticker, shouldScroll) {
    if (!ticker || !ticker.key) {
      return;
    }
    activeAssistantTickerKey = ticker.key;
    updateAssistantContextUI();
    if (shouldScroll) {
      const panel = document.getElementById("assistant-panel");
      if (panel && typeof panel.scrollIntoView === "function") {
        panel.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    }
    if (assistantInput && typeof assistantInput.focus === "function") {
      assistantInput.focus();
    }
  }

  function clearActiveAssistantTicker(shouldFocus) {
    activeAssistantTickerKey = null;
    updateAssistantContextUI();
    if (shouldFocus && assistantInput && typeof assistantInput.focus === "function") {
      assistantInput.focus();
    }
  }

  function renderAssistantLoadError() {
    if (!assistantOutputEl || !assistantClearBtn || !assistantInput) {
      return;
    }
    clearNode(assistantOutputEl);
    assistantOutputEl.appendChild(
      el(
        "p",
        "search-error",
        "Không thể tải dữ liệu hỏi đáp (bulletin.json hoặc tickers.json). Bạn vẫn có thể đọc bản tin đầy đủ bên dưới."
      )
    );
    assistantOutputEl.hidden = false;
    assistantClearBtn.hidden = assistantInput.value.trim().length === 0;
  }

  function clearAssistantOutput() {
    if (!assistantOutputEl || !assistantClearBtn || !assistantInput) {
      return;
    }
    clearNode(assistantOutputEl);
    assistantOutputEl.hidden = true;
    assistantClearBtn.hidden = assistantInput.value.trim().length === 0;
  }

  function renderAssistantWaiting() {
    if (!assistantOutputEl || !assistantClearBtn) {
      return;
    }
    clearNode(assistantOutputEl);
    assistantOutputEl.appendChild(
      el(
        "p",
        "assistant-message",
        "Đang tải dữ liệu bản tin... Câu hỏi của bạn sẽ được xử lý ngay khi dữ liệu sẵn sàng."
      )
    );
    assistantOutputEl.hidden = false;
    assistantClearBtn.hidden = false;
  }

  function renderAssistantAnswer(answer, originalQuery) {
    if (!assistantOutputEl || !assistantClearBtn) {
      return;
    }
    if (!answer || answer.status === "empty") {
      clearAssistantOutput();
      return;
    }
    clearNode(assistantOutputEl);
    assistantOutputEl.hidden = false;
    assistantClearBtn.hidden = false;

    const header = el("header", "assistant-header");
    header.appendChild(el("h2", null, answer.title || "Kết quả tra cứu"));
    if (answer.meta) {
      header.appendChild(el("span", "assistant-meta", answer.meta));
    }
    assistantOutputEl.appendChild(header);

    if (answer.snapshotLine) {
      assistantOutputEl.appendChild(el("p", "assistant-snapshot", answer.snapshotLine));
    }
    if (answer.coverageNote) {
      assistantOutputEl.appendChild(el("p", "assistant-note", answer.coverageNote));
    }
    if (answer.message) {
      assistantOutputEl.appendChild(el("p", "assistant-message", answer.message));
    }

    if (answer.status === "selected_ticker_conflict") {
      const actions = el("div", "assistant-inline-actions");
      const unselectBtn = el("button", "assistant-context-clear", "Bỏ chọn mã");
      unselectBtn.type = "button";
      unselectBtn.addEventListener("click", function () {
        clearActiveAssistantTicker(true);
      });
      actions.appendChild(unselectBtn);
      assistantOutputEl.appendChild(actions);
    }

    if (answer.status === "ambiguous" && Array.isArray(answer.candidates)) {
      const choices = el("ul", "ticker-choices");
      for (const ticker of answer.candidates) {
        const li = document.createElement("li");
        const btn = el("button", "ticker-choice");
        btn.type = "button";
        btn.appendChild(el("strong", null, ticker.symbol));
        btn.appendChild(document.createTextNode(` · ${ticker.name} · ${ticker.exchange}`));
        btn.addEventListener("click", function () {
          const followUp = buildAssistantAnswer(originalQuery, {
            registry,
            allArticles,
            snapshotUpdatedAt: bulletinUpdatedAt,
            nowDate: new Date(),
            selectedTickerKey: ticker.key,
            forcedTimeWindow: answer.timeWindow,
          });
          renderAssistantAnswer(followUp, originalQuery);
        });
        li.appendChild(btn);
        choices.appendChild(li);
      }
      assistantOutputEl.appendChild(choices);
    }

    if (answer.status === "answered" && Array.isArray(answer.items)) {
      const list = el("ul", "assistant-list");
      for (const item of answer.items) {
        const li = el("li", "assistant-item");
        li.appendChild(el("p", "assistant-item-title", item.title));

        if (item.showSummary && item.summary) {
          const summary = el("p", "assistant-item-summary");
          summary.appendChild(el("strong", null, "Tóm tắt BARTpho"));
          summary.appendChild(el("span", null, item.summary));
          li.appendChild(summary);
        } else {
          li.appendChild(
            el("span", "assistant-item-badge", "Chỉ có tiêu đề — chưa có tóm tắt BARTpho phù hợp rõ ràng")
          );
        }

        const sourceRow = el("p", "assistant-source-row");
        sourceRow.appendChild(el("span", "assistant-source-publisher", item.publisher));
        const time = document.createElement("time");
        time.setAttribute("datetime", item.published_at);
        time.textContent = `${formatStampFull(item.published_at)} ICT`;
        sourceRow.appendChild(time);

        const link = el("a", "assistant-source-link", "Bài gốc ↗");
        link.href = item.safeUrl;
        link.rel = "noopener noreferrer";
        link.target = "_blank";
        sourceRow.appendChild(link);

        li.appendChild(sourceRow);
        list.appendChild(li);
      }
      assistantOutputEl.appendChild(list);
    }

    if (answer.disclaimer) {
      assistantOutputEl.appendChild(el("p", "assistant-disclaimer", answer.disclaimer));
    }
  }

  function runAssistant(rawQuery) {
    const query = String(rawQuery || "").trim();
    if (!query && !activeAssistantTickerKey) {
      pendingAssistantQuery = null;
      clearAssistantOutput();
      return;
    }
    if (loadError) {
      pendingAssistantQuery = null;
      renderAssistantLoadError();
      return;
    }
    if (!dataLoaded) {
      pendingAssistantQuery = query;
      renderAssistantWaiting();
      return;
    }
    pendingAssistantQuery = null;
    const answer = buildAssistantAnswer(query, {
      registry,
      allArticles,
      snapshotUpdatedAt: bulletinUpdatedAt,
      nowDate: new Date(),
      selectedTickerKey: activeAssistantTickerKey,
    });
    renderAssistantAnswer(answer, query);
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

  function buildStoryCard(item, options) {
    const useFullStamp = Boolean(options && options.fullStamp);
    const matchedKeys = options && Array.isArray(options.matchedKeys) ? options.matchedKeys : null;
    const registryByKey = options && options.registryByKey ? options.registryByKey : null;
    const li = el("li", "story");
    const byline = el("p", "byline");
    byline.appendChild(el("span", null, item.publisher || "Không rõ nguồn"));

    const time = document.createElement("time");
    if (item.published_at) {
      time.setAttribute("datetime", item.published_at);
      time.textContent = useFullStamp
        ? `${formatStampFull(item.published_at)} ICT`
        : formatStamp(item.published_at);
    }
    byline.appendChild(time);
    li.appendChild(byline);

    const safeUrl = item.safeUrl || sanitizeHttpUrl(item.url);
    if (safeUrl) {
      const link = document.createElement("a");
      link.href = safeUrl;
      link.rel = "noopener noreferrer";
      link.target = "_blank";
      link.appendChild(document.createTextNode(item.title || safeUrl));
      const arrow = el("span", null, "↗");
      arrow.setAttribute("aria-hidden", "true");
      link.appendChild(arrow);
      li.appendChild(link);
    } else {
      li.appendChild(el("p", "story-title-plain", item.title || ""));
    }

    if (matchedKeys && matchedKeys.length > 0) {
      const chips = el("div", "story-tickers");
      chips.setAttribute("aria-label", "Mã theo dõi khớp");
      for (const key of matchedKeys) {
        const entry = registryByKey ? registryByKey.get(key) : null;
        if (entry) {
          const chip = el("a", "ticker-chip", `${entry.symbol} · ${entry.exchange}`);
          chip.href = buildProfileUrl(entry);
          chips.appendChild(chip);
        } else {
          const [m, s] = key.split(":");
          const chip = el("a", "ticker-chip", key);
          chip.href = buildProfileUrl(m, s);
          chips.appendChild(chip);
        }
      }
      li.appendChild(chips);
    }

    if (typeof item.summary === "string" && item.summary.trim().length > 0) {
      const summary = el("p", "verified-summary");
      summary.appendChild(el("strong", null, "Tóm tắt BARTpho"));
      summary.appendChild(el("span", null, item.summary.trim()));
      li.appendChild(summary);
    }
    return li;
  }

  function renderTickerArticles(ticker) {
    clearNode(resultsEl);
    marketsEl.hidden = true;
    resultsEl.hidden = false;
    clearBtn.hidden = false;

    const selected = selectProfileArticles(allArticles, ticker, bulletinUpdatedAt, new Date());
    const matches = selected.items;

    const header = el("header", "search-results-header");
    header.appendChild(el("h2", null, `${ticker.symbol} · ${ticker.name}`));
    header.appendChild(
      el("span", "search-results-meta", `${ticker.exchange} · ${matches.length} tin`)
    );
    resultsEl.appendChild(header);

    const actionRow = el("div", "search-profile-actions");
    const profileLink = el(
      "a",
      "search-profile-link",
      `Xem trang hồ sơ ${ticker.symbol} (${ticker.exchange}) →`
    );
    profileLink.href = buildProfileUrl(ticker);
    actionRow.appendChild(profileLink);
    actionRow.appendChild(createWatchlistButton(ticker));
    resultsEl.appendChild(actionRow);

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
      const li = el("li", "ticker-choice-row");
      const btn = el("button", "ticker-choice");
      btn.type = "button";
      btn.appendChild(el("strong", null, ticker.symbol));
      btn.appendChild(document.createTextNode(` · ${ticker.name} · ${ticker.exchange}`));
      btn.addEventListener("click", function () {
        input.value = ticker.symbol;
        renderTickerArticles(ticker);
      });
      li.appendChild(btn);

      li.appendChild(createWatchlistButton(ticker, { compact: true }));

      const profileLink = el("a", "ticker-choice-profile", "Hồ sơ ↗");
      profileLink.href = buildProfileUrl(ticker);
      li.appendChild(profileLink);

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
    if (!isHomePage) {
      return;
    }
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

  function renderProfileLoadError() {
    if (!isProfilePage) {
      return;
    }
    clearNode(profileEl);
    const box = el("div", "search-error");
    box.setAttribute("role", "alert");
    box.appendChild(
      el(
        "p",
        null,
        "Không thể tải dữ liệu hồ sơ (bulletin.json hoặc tickers.json). Vui lòng thử tải lại trang hoặc quay lại bản tin."
      )
    );
    const actions = el("div", "profile-error-actions");
    const retryBtn = el("button", "search-button", "Thử tải lại");
    retryBtn.type = "button";
    retryBtn.addEventListener("click", function () {
      clearNode(profileEl);
      profileEl.appendChild(el("p", "notice", "Đang tải hồ sơ mã cổ phiếu..."));
      fetchAndInit();
    });
    actions.appendChild(retryBtn);

    const backLink = el("a", "back-link", "← Quay lại bản tin");
    backLink.href = "./";
    actions.appendChild(backLink);

    box.appendChild(actions);
    profileEl.appendChild(box);
    document.title = "Lỗi tải dữ liệu | Bản tin thị trường";
  }

  function renderTickerProfilePage() {
    if (!isProfilePage) {
      return;
    }
    const searchString =
      typeof window !== "undefined" && window.location ? window.location.search : "";
    const profile = buildTickerProfile(searchString, {
      registry,
      allArticles,
      snapshotUpdatedAt: bulletinUpdatedAt,
      unavailable: bulletinUnavailable,
      nowDate: new Date(),
    });

    if (profile.documentTitle) {
      document.title = profile.documentTitle;
    }

    if (
      profile.normalizedFromKey &&
      profile.canonicalUrl &&
      typeof window !== "undefined" &&
      window.history &&
      typeof window.history.replaceState === "function"
    ) {
      try {
        window.history.replaceState(null, "", profile.canonicalUrl);
      } catch (_err) {
        // Ignore history API restrictions in sandboxed contexts.
      }
    }

    clearNode(profileEl);

    if (profile.status === "invalid_params" || profile.status === "unsupported_ticker") {
      const header = el("header", "profile-header");
      header.appendChild(el("p", "edition", "HỒ SƠ MÃ CỔ PHIẾU"));
      header.appendChild(el("h1", "profile-title", "Không tìm thấy mã hỗ trợ"));
      header.appendChild(el("p", "empty", profile.message));

      if (Array.isArray(profile.suggestions) && profile.suggestions.length > 0) {
        const list = el("ul", "ticker-choices");
        for (const ticker of profile.suggestions) {
          const li = document.createElement("li");
          const link = el("a", "ticker-chip", `${ticker.symbol} · ${ticker.name} · ${ticker.exchange}`);
          link.href = buildProfileUrl(ticker);
          li.appendChild(link);
          list.appendChild(li);
        }
        header.appendChild(list);
      }

      const actions = el("div", "profile-actions");
      const back = el("a", "back-link", "← Quay lại bản tin");
      back.href = "./";
      actions.appendChild(back);
      header.appendChild(actions);

      profileEl.appendChild(header);
      return;
    }

    const ticker = profile.ticker;
    const header = el("header", "profile-header");
    header.appendChild(el("p", "edition", `HỒ SƠ MÃ CỔ PHIẾU · ${profile.marketLabel.toUpperCase()}`));

    const titleRow = el("div", "profile-title-row");
    titleRow.appendChild(el("h1", "profile-title", `${ticker.symbol} · ${ticker.name}`));
    titleRow.appendChild(el("span", "profile-badge", `${ticker.exchange} — ${profile.marketLabel}`));
    header.appendChild(titleRow);

    if (ticker.full_name && ticker.full_name !== ticker.name) {
      header.appendChild(el("p", "profile-fullname", ticker.full_name));
    }

    const meta = el("div", "profile-meta");
    meta.appendChild(el("span", null, profile.snapshotLine));
    meta.appendChild(
      el("span", null, `${profile.items.length} tin trong 7 ngày tính đến mốc snapshot`)
    );
    header.appendChild(meta);

    const actions = el("div", "profile-actions");
    const askBtn = el("button", "search-button", `Hỏi trợ lý về ${ticker.symbol} (${ticker.exchange})`);
    askBtn.type = "button";
    askBtn.id = "profile-open-assistant";
    askBtn.addEventListener("click", function () {
      setActiveAssistantTicker(ticker, true);
    });
    actions.appendChild(askBtn);
    actions.appendChild(createWatchlistButton(ticker, { id: "profile-watchlist-toggle" }));
    header.appendChild(actions);

    const profileWatchlistFeedback = el("div", "watchlist-feedback");
    profileWatchlistFeedback.id = "profile-watchlist-feedback";
    profileWatchlistFeedback.hidden = true;
    header.appendChild(profileWatchlistFeedback);

    profileEl.appendChild(header);
    renderProfileWatchlistFeedback();

    const storiesSection = el("section", "profile-stories-section");
    const storiesHeader = el("header", "profile-stories-header");
    storiesHeader.appendChild(el("h2", null, "Tin liên quan (7 ngày)"));
    storiesHeader.appendChild(
      el("span", "profile-stories-meta", `${profile.items.length} tin · mới nhất trước`)
    );
    storiesSection.appendChild(storiesHeader);

    if (profile.unavailableCount > 0) {
      storiesSection.appendChild(
        el(
          "p",
          "notice",
          "Một số nguồn RSS đang gián đoạn. Danh sách giữ các tin còn trong thời hạn hiển thị."
        )
      );
    }

    if (profile.status === "valid_no_news") {
      storiesSection.appendChild(
        el(
          "p",
          "empty",
          `Chưa có tin gắn mã ${ticker.symbol} (${ticker.exchange}) trong cửa sổ 7 ngày của bản tin.`
        )
      );
      if (profile.allMissingTickers) {
        storiesSection.appendChild(
          el("p", "notice", "Dữ liệu bản tin hiện tại chưa có thông tin gắn mã.")
        );
      }
    } else {
      const list = el("ul", "stories");
      for (const item of profile.items) {
        list.appendChild(buildStoryCard(item, { fullStamp: true }));
      }
      storiesSection.appendChild(list);
    }

    profileEl.appendChild(storiesSection);
  }

  function fetchAndInit() {
    renderWatchlistPanel();
    loadMarketData()
      .then(() => {
        renderWatchlistPanel();
        if (isHomePage && input.value.trim()) {
          runSearch();
        }
        if (isProfilePage) {
          renderTickerProfilePage();
        }
        if (pendingAssistantQuery !== null) {
          const queued = pendingAssistantQuery;
          pendingAssistantQuery = null;
          runAssistant(queued);
        }
      })
      .catch((err) => {
        loadError = err;
        renderWatchlistPanel();
        if (isHomePage) {
          renderLoadError();
        }
        if (isProfilePage) {
          renderProfileLoadError();
        }
        if (pendingAssistantQuery !== null) {
          pendingAssistantQuery = null;
          renderAssistantLoadError();
        }
      });
  }

  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("storage", function (event) {
      if (event && event.key !== WATCHLIST_KEY && event.key !== null) {
        return;
      }
      const latest = readWatchlist(getSafeLocalStorage());
      watchlistState = latest.storageAvailable ? latest : preserveKeysOnReadError(latest);
      watchlistFeedback = null;
      watchlistFeedbackIsAlert = false;
      syncWatchlistUI();
    });
  }

  fetchAndInit();

  if (isHomePage) {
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
  }

  if (assistantForm && assistantInput && assistantClearBtn && assistantOutputEl) {
    assistantForm.addEventListener("submit", function (event) {
      event.preventDefault();
      runAssistant(assistantInput.value);
    });

    assistantInput.addEventListener("input", function () {
      if (!assistantInput.value.trim() && pendingAssistantQuery === null && assistantOutputEl.hidden) {
        assistantClearBtn.hidden = true;
      }
    });

    assistantClearBtn.addEventListener("click", function () {
      assistantInput.value = "";
      pendingAssistantQuery = null;
      clearAssistantOutput();
      assistantInput.focus();
    });
  }
})(typeof globalThis !== "undefined" ? globalThis : this);

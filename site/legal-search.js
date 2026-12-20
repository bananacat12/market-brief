(function (root) {
  "use strict";

  const DEFAULT_TOP_K = 5;
  const LEGAL_DISCLAIMER =
    "Chỉ hỗ trợ tra cứu nguyên văn tài liệu pháp luật trong phạm vi chỉ mục đã rà soát. Không thay thế tư vấn hoặc kết luận pháp lý cá nhân hóa.";

  const LEGAL_STOPWORDS = new Set([
    "la", "va", "cua", "cho", "voi", "trong", "ngoai", "cac", "nhung", "mot",
    "nay", "do", "duoc", "tai", "ve", "tu", "den", "theo", "nhu", "khi", "thi",
    "se", "da", "dang", "co", "khong", "hay", "hoac", "bi", "boi", "ma", "gi",
    "nao", "sao", "can", "phai", "quy", "dinh", "dieu", "khoan", "diem", "luat",
  ]);

  const OUT_OF_SCOPE_PHRASES = [
    // Personalized legal advice / disputes
    "co vi pham phap luat khong",
    "co vi pham khong",
    "toi co bi phat khong",
    "cong ty toi co bi phat",
    "soan hop dong",
    "tranh chap hop dong",
    "khoi kien",
    "thue luat su",
    "tu van phap ly ca nhan",
    "giai quyet tranh chap",
    // Investment advice
    "co nen mua",
    "nen mua",
    "co nen ban",
    "nen ban",
    "du bao gia",
    "muc tieu gia",
    "target price",
    // Out-of-scope laws (note: keep "luat doanh nghiep" allowed only if inside securities query; reject standalone other laws)
    "luat ke toan",
    "luat thue tncn",
    "thue thu nhap ca nhan",
    "thue tncn",
    "bo luat hinh su",
    "luat hinh su",
    "bo luat lao dong",
    "luat lao dong",
    "luat hon nhan",
    "luat dat dai",
    "luat giao thong",
  ];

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

  function parseIsoDateOnly(raw) {
    if (typeof raw !== "string") {
      return null;
    }
    const trimmed = raw.trim();
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed);
    if (!match) {
      return null;
    }
    const year = Number(match[1]);
    const month = Number(match[2]);
    const day = Number(match[3]);
    const dt = new Date(Date.UTC(year, month - 1, day));
    if (
      dt.getUTCFullYear() !== year ||
      dt.getUTCMonth() !== month - 1 ||
      dt.getUTCDate() !== day
    ) {
      return null;
    }
    return trimmed;
  }

  function formatDisplayDate(iso) {
    const valid = parseIsoDateOnly(iso);
    if (!valid) {
      return iso || "";
    }
    const [y, m, d] = valid.split("-");
    return `${d}/${m}/${y}`;
  }

  function hasWordPhrase(foldedText, phrase) {
    if (!foldedText || !phrase) {
      return false;
    }
    const escaped = phrase.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const re = new RegExp(`(^|[^a-z0-9])${escaped}([^a-z0-9]|$)`);
    return re.test(foldedText);
  }

  function tokenizeKeywords(folded) {
    const cleaned = folded
      .replace(/\b\d{1,3}\/\d{4}\/(?:qh\d+|vbhn-vpqh)\b/g, " ")
      .replace(/\bdieu\s*\d+[a-z]?\b/g, " ")
      .replace(/\bkhoan\s*\d+\b/g, " ")
      .replace(/\bdiem\s*[a-z]\b/g, " ")
      .replace(/[^a-z0-9\s]/g, " ")
      .trim();
    if (!cleaned) {
      return [];
    }
    const seen = new Set();
    const tokens = [];
    for (const part of cleaned.split(/\s+/)) {
      if (part.length < 2 || LEGAL_STOPWORDS.has(part) || seen.has(part)) {
        continue;
      }
      seen.add(part);
      tokens.push(part);
    }
    return tokens;
  }

  function parseLegalQuery(rawQuery) {
    const raw = String(rawQuery || "").trim();
    const folded = foldText(raw);
    if (!folded) {
      return { raw, folded: "", article: null, clause: null, point: null, lawNoHint: null, mentionsRefOnly2026: false, keywords: [] };
    }

    const articleMatch =
      /\bdieu\s*(\d+[a-z]?)\b/.exec(folded) ||
      /(?:^|\s)d(\d+[a-z]?)(?=\s|$|k\d)/i.exec(folded);
    const clauseMatch =
      /\bkhoan\s*(\d+)\b/.exec(folded) ||
      /\bd\d+[a-z]?\s*k(\d+)\b/.exec(folded);
    const pointMatch = /\bdiem\s*([a-z])\b/.exec(folded);

    let lawNoHint = null;
    if (folded.includes("54/2019")) {
      lawNoHint = "54/2019/QH14";
    } else if (folded.includes("56/2024")) {
      lawNoHint = "56/2024/QH15";
    } else if (folded.includes("26/2026")) {
      lawNoHint = "26/2026/QH16";
    } else if (folded.includes("24/vbhn")) {
      lawNoHint = "24/VBHN-VPQH";
    }

    return {
      raw,
      folded,
      article: articleMatch ? articleMatch[1].toLowerCase() : null,
      clause: clauseMatch ? clauseMatch[1] : null,
      point: pointMatch ? pointMatch[1].toLowerCase() : null,
      lawNoHint,
      mentionsRefOnly2026: lawNoHint === "26/2026/QH16",
      keywords: tokenizeKeywords(folded),
    };
  }

  function classifyLegalOutOfScope(rawQuery) {
    const folded = foldText(rawQuery);
    if (!folded) {
      return false;
    }
    return OUT_OF_SCOPE_PHRASES.some((phrase) => hasWordPhrase(folded, phrase));
  }

  function isDateInRange(dateStr, fromIso, toExclIso) {
    if (!dateStr || !fromIso) {
      return false;
    }
    if (dateStr < fromIso) {
      return false;
    }
    if (toExclIso && dateStr >= toExclIso) {
      return false;
    }
    return true;
  }

  function evaluateChunkValidity(chunk, asOfDate) {
    const rawStatus = chunk.validity_status || "unverified";
    if (rawStatus === "conflict") {
      return {
        status: "conflict",
        label: "Mâu thuẫn nguồn — cần đối chiếu thủ công",
        isApplicable: false,
        isWarning: true,
      };
    }
    if (rawStatus === "unverified") {
      return {
        status: "unverified",
        label: "Chưa xác minh được hiệu lực",
        isApplicable: false,
        isWarning: true,
      };
    }
    const effFrom = parseIsoDateOnly(chunk.effective_from);
    const effToExcl = chunk.effective_to_exclusive
      ? parseIsoDateOnly(chunk.effective_to_exclusive)
      : null;

    if (!effFrom) {
      return {
        status: "unverified",
        label: "Chưa xác minh được hiệu lực (thiếu ngày hiệu lực)",
        isApplicable: false,
        isWarning: true,
      };
    }
    if (asOfDate && asOfDate < effFrom) {
      return {
        status: "not_yet_effective",
        label: `Chưa có hiệu lực tại ${formatDisplayDate(asOfDate)} (áp dụng từ ${formatDisplayDate(effFrom)})`,
        isApplicable: false,
        isWarning: true,
      };
    }
    if (asOfDate && effToExcl && asOfDate >= effToExcl) {
      return {
        status: "expired",
        label: `Đã hết hiệu lực từ ${formatDisplayDate(effToExcl)} (cận cuối loại trừ)`,
        isApplicable: false,
        isWarning: true,
      };
    }
    if (rawStatus === "not_yet_effective") {
      return {
        status: "not_yet_effective",
        label: `Chưa có hiệu lực (dự kiến từ ${formatDisplayDate(effFrom)})`,
        isApplicable: false,
        isWarning: true,
      };
    }
    const basisNote = effToExcl
      ? `từ ${formatDisplayDate(effFrom)} đến trước ${formatDisplayDate(effToExcl)}`
      : `từ ${formatDisplayDate(effFrom)} (trong phạm vi đã rà soát)`;
    return {
      status: "verified_in_range",
      label: `Đã đối chiếu nguồn — hiệu lực ${basisNote}`,
      isApplicable: true,
      isWarning: false,
    };
  }

  function scoreChunk(chunk, parsed, doc) {
    let score = 0;
    const headingFolded = foldText(chunk.heading || "");
    const textFolded = foldText(chunk.text || "");
    const lawFolded = foldText(doc ? `${doc.law_no} ${doc.title}` : "");
    const hasExactStructureQuery = Boolean(parsed.article);

    if (parsed.article) {
      if (String(chunk.article || "").toLowerCase() !== parsed.article) {
        return 0;
      }
      score += 100;
      if (parsed.clause) {
        if (chunk.clause && String(chunk.clause) === parsed.clause) {
          score += 40;
        } else if (chunk.clause && String(chunk.clause) !== parsed.clause) {
          return 0;
        } else if (new RegExp(`(^|\\n)\\s*${parsed.clause}\\.\\s+`).test(chunk.text || "")) {
          score += 20;
        } else {
          return 0;
        }
      }
      if (parsed.point) {
        if (chunk.point && String(chunk.point).toLowerCase() === parsed.point) {
          score += 25;
        } else if (chunk.point && String(chunk.point).toLowerCase() !== parsed.point) {
          return 0;
        } else if (new RegExp(`(^|\\n)\\s*${parsed.point}\\)\\s+`, "i").test(chunk.text || "")) {
          score += 12;
        } else {
          return 0;
        }
      }
    }

    if (parsed.lawNoHint && doc && parsed.lawNoHint !== "24/VBHN-VPQH") {
      if (foldText(doc.law_no) === foldText(parsed.lawNoHint)) {
        score += 30;
      } else {
        return 0;
      }
    }

    if (parsed.keywords.length > 0) {
      let keywordHits = 0;
      for (const kw of parsed.keywords) {
        if (hasWordPhrase(headingFolded, kw)) {
          score += 14;
          keywordHits += 1;
        } else if (hasWordPhrase(textFolded, kw)) {
          score += 6;
          keywordHits += 1;
        } else if (hasWordPhrase(lawFolded, kw)) {
          score += 2;
          keywordHits += 1;
        }
      }
      if (!hasExactStructureQuery && keywordHits === 0) {
        return 0;
      }
      const phraseCandidate = parsed.keywords.join(" ");
      const hasPhraseMatch =
        phraseCandidate.length >= 4 &&
        (headingFolded.includes(phraseCandidate) || textFolded.includes(phraseCandidate));
      if (!hasExactStructureQuery && !hasPhraseMatch) {
        const minRequired =
          parsed.keywords.length >= 3
            ? Math.ceil(parsed.keywords.length * 0.65)
            : parsed.keywords.length;
        if (keywordHits < minRequired) {
          return 0;
        }
      }
      if (hasPhraseMatch) {
        score += 18;
      }
      // Prefer results covering more query terms
      if (!hasExactStructureQuery) {
        score += Math.round((keywordHits / parsed.keywords.length) * 15);
      }
    } else if (!hasExactStructureQuery && !parsed.lawNoHint) {
      return 0;
    }

    return score;
  }

  function validateIndexShape(index) {
    if (
      !index ||
      typeof index !== "object" ||
      !Array.isArray(index.documents) ||
      !Array.isArray(index.chunks) ||
      !index.verified_date_range
    ) {
      return false;
    }
    return true;
  }

  function searchLegalIndex(index, rawQuery, options) {
    if (!validateIndexShape(index)) {
      return {
        status: "source_error",
        title: "Lỗi dữ liệu chỉ mục luật",
        message: "Chỉ mục tra cứu luật không đúng định dạng hoặc tạm thời không khả dụng.",
        results: [],
        references: [],
        disclaimer: LEGAL_DISCLAIMER,
      };
    }

    const opts = options || {};
    const topK = Number.isInteger(opts.topK) && opts.topK > 0 ? opts.topK : DEFAULT_TOP_K;
    const raw = String(rawQuery || "").trim();
    const references = Array.isArray(index.references) ? index.references : [];

    if (!raw) {
      return {
        status: "empty",
        title: "",
        message: "",
        results: [],
        references,
        disclaimer: LEGAL_DISCLAIMER,
      };
    }

    if (classifyLegalOutOfScope(raw)) {
      return {
        status: "out_of_scope",
        title: "Ngoài phạm vi tra cứu luật chứng khoán",
        message:
          "Mục này chỉ hỗ trợ tra cứu nguyên văn các điều khoản Luật Chứng khoán đã rà soát trong chỉ mục. Không hỗ trợ tư vấn cá nhân hóa, khuyến nghị mua/bán hoặc các luật khác (Kế toán, Thuế TNCN, Hình sự, Lao động...).",
        results: [],
        references,
        disclaimer: LEGAL_DISCLAIMER,
      };
    }

    const rangeFrom = parseIsoDateOnly(index.verified_date_range.from);
    const rangeToExcl = parseIsoDateOnly(index.verified_date_range.to_exclusive);
    let asOfDate = null;
    if (opts.asOfDate && String(opts.asOfDate).trim()) {
      asOfDate = parseIsoDateOnly(String(opts.asOfDate).trim());
      if (!asOfDate) {
        return {
          status: "invalid_date",
          title: "Ngày tra cứu không hợp lệ",
          message: "Vui lòng chọn ngày theo định dạng YYYY-MM-DD (ví dụ 2025-06-15).",
          results: [],
          references,
          disclaimer: LEGAL_DISCLAIMER,
        };
      }
      if (!isDateInRange(asOfDate, rangeFrom, rangeToExcl)) {
        return {
          status: "out_of_version_range",
          title: "Ngày tra cứu nằm ngoài phạm vi đã kiểm chứng",
          message: `Chỉ mục hiện chỉ được rà soát cho mốc ngày từ ${formatDisplayDate(rangeFrom)} đến trước ${formatDisplayDate(rangeToExcl)}. Không suy đoán hiệu lực ngoài khoảng này.`,
          results: [],
          references,
          disclaimer: LEGAL_DISCLAIMER,
        };
      }
    } else {
      asOfDate = parseIsoDateOnly(index.reviewed_at) || null;
    }

    const parsed = parseLegalQuery(raw);
    if (parsed.mentionsRefOnly2026) {
      const ref2026 = references.find((r) => String(r.law_no || "").includes("26/2026/QH16"));
      return {
        status: "out_of_version_range",
        title: "Luật 26/2026/QH16 đang ở mục tham khảo",
        message: ref2026
          ? `Luật 26/2026/QH16 (ban hành ${formatDisplayDate(ref2026.issued_date)}, công bố hiệu lực ${formatDisplayDate(ref2026.announced_effective_date)}) chưa được đưa vào chỉ mục áp dụng tại mốc rà soát ${formatDisplayDate(index.reviewed_at)}. Xem link tham khảo bên dưới.`
          : "Luật 26/2026/QH16 đang ở mục tham khảo, chưa dùng làm nguồn cho kết quả áp dụng.",
        results: [],
        references: ref2026 ? [ref2026] : references,
        disclaimer: LEGAL_DISCLAIMER,
      };
    }

    const docMap = new Map(index.documents.map((d) => [d.doc_id, d]));
    const docFilter = opts.docId && opts.docId !== "all" ? opts.docId : null;

    const scored = [];
    for (const chunk of index.chunks) {
      if (docFilter && chunk.doc_id !== docFilter) {
        continue;
      }
      const doc = docMap.get(chunk.doc_id);
      if (!doc) {
        continue;
      }
      const score = scoreChunk(chunk, parsed, doc);
      if (score <= 0) {
        continue;
      }
      const validity = evaluateChunkValidity(chunk, asOfDate);
      scored.push({ chunk, doc, score, validity });
    }

    scored.sort((a, b) => {
      if (b.score !== a.score) {
        return b.score - a.score;
      }
      if (a.doc.issued_date !== b.doc.issued_date) {
        return b.doc.issued_date.localeCompare(a.doc.issued_date);
      }
      return a.chunk.chunk_id.localeCompare(b.chunk.chunk_id);
    });

    if (scored.length === 0) {
      return {
        status: "not_found",
        title: "Không tìm thấy đoạn văn bản khớp",
        message:
          "Chưa tìm thấy Điều/Khoản khớp trong chỉ mục nhỏ đã rà soát. Thử nhập: “Điều 1”, “Điều 10 khoản 2”, “Điều 11”, “trái phiếu doanh nghiệp riêng lẻ” hoặc “vốn chủ sở hữu”.",
        results: [],
        references,
        disclaimer: LEGAL_DISCLAIMER,
      };
    }

    // If an article lookup matches multiple documents, keep all matching documents visible up to max 10.
    const limit = parsed.article ? Math.max(topK, Math.min(scored.length, 10)) : topK;
    const sliced = scored.slice(0, limit);

    const results = sliced.map(({ chunk, doc, score, validity }) => {
      const locationParts = [`Điều ${chunk.article}`];
      if (chunk.clause) {
        locationParts.push(`Khoản ${chunk.clause}`);
      }
      if (chunk.point) {
        locationParts.push(`Điểm ${chunk.point}`);
      }
      const locationLabel = locationParts.join(", ");
      const anchorNotice =
        chunk.anchor_type === "page"
          ? `Link trỏ tới trang Công báo — đối chiếu ${locationLabel}`
          : chunk.anchor_type === "article"
            ? ""
            : `Link trỏ tới toàn văn — đối chiếu ${locationLabel}`;
      return {
        chunk_id: chunk.chunk_id,
        doc_id: chunk.doc_id,
        law_no: doc.law_no,
        doc_title: doc.title,
        article: chunk.article,
        clause: chunk.clause,
        point: chunk.point,
        location_label: locationLabel,
        heading: chunk.heading,
        text: chunk.text,
        effective_from: chunk.effective_from,
        effective_to_exclusive: chunk.effective_to_exclusive,
        reviewed_at: chunk.reviewed_at || index.reviewed_at,
        validity_status: validity.status,
        validity_label: validity.label,
        is_applicable: validity.isApplicable,
        is_warning: validity.isWarning,
        text_source_url: sanitizeHttpUrl(chunk.text_source_url),
        text_source_label: chunk.text_source_label || doc.law_no,
        validity_basis_url: sanitizeHttpUrl(chunk.validity_basis_url),
        validity_basis_label: chunk.validity_basis_label || doc.law_no,
        anchor_notice: anchorNotice,
        transition_notes: chunk.transition_notes || "",
        verification_note: chunk.verification_note || "",
        score,
      };
    });

    const allUnverifiedOrConflict = results.every(
      (item) => item.validity_status === "unverified" || item.validity_status === "conflict"
    );
    const status = allUnverifiedOrConflict ? "unverified_validity" : "found";

    return {
      status,
      title:
        status === "unverified_validity"
          ? "Kết quả tham khảo (chưa xác minh được hiệu lực)"
          : `Tìm thấy ${results.length} đoạn liên quan${scored.length > results.length ? ` / ${scored.length}` : ""}`,
      asOfDate,
      query: parsed,
      message:
        status === "unverified_validity"
          ? "Các đoạn khớp dưới đây chưa xác minh được hiệu lực hoặc đang có mâu thuẫn nguồn. Không khẳng định áp dụng tại ngày tra cứu."
          : "",
      results,
      references,
      disclaimer: LEGAL_DISCLAIMER,
    };
  }

  const exportedApi = {
    LEGAL_DISCLAIMER,
    foldText,
    sanitizeHttpUrl,
    parseIsoDateOnly,
    formatDisplayDate,
    parseLegalQuery,
    classifyLegalOutOfScope,
    evaluateChunkValidity,
    searchLegalIndex,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = exportedApi;
  }

  if (typeof document === "undefined") {
    return;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = text;
    }
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function mountLegalSearch() {
    const form = document.getElementById("legal-search-form");
    const input = document.getElementById("legal-search-input");
    const docSelect = document.getElementById("legal-doc-select");
    const dateInput = document.getElementById("legal-date-input");
    const clearBtn = document.getElementById("legal-search-clear");
    const outputEl = document.getElementById("legal-search-output");
    const refsEl = document.getElementById("legal-references");

    if (!form || !input || !outputEl) {
      return;
    }

    let cachedIndex = null;
    let loadingPromise = null;

    function populateDocOptions(index) {
      if (!docSelect || docSelect.dataset.populated === "1") {
        return;
      }
      for (const doc of index.documents || []) {
        const opt = document.createElement("option");
        opt.value = doc.doc_id;
        opt.textContent = `${doc.law_no} — ${doc.title}`;
        docSelect.appendChild(opt);
      }
      docSelect.dataset.populated = "1";
    }

    function renderReferences(refs) {
      if (!refsEl || !Array.isArray(refs) || refs.length === 0) {
        return;
      }
      clearNode(refsEl);
      refsEl.hidden = false;
      const heading = el("h3", "legal-refs-title", "Văn bản tham khảo (chưa đưa vào chỉ mục áp dụng)");
      refsEl.appendChild(heading);
      const list = el("ul", "legal-refs-list");
      for (const ref of refs) {
        const li = el("li", "legal-ref-item");
        const safeUrl = sanitizeHttpUrl(ref.url);
        if (safeUrl) {
          const link = el("a", "legal-source-link", `${ref.law_no} — ${ref.title} ↗`);
          link.href = safeUrl;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          li.appendChild(link);
        } else {
          li.appendChild(el("strong", "", `${ref.law_no} — ${ref.title}`));
        }
        const metaParts = [`Ban hành: ${formatDisplayDate(ref.issued_date)}`];
        if (ref.announced_effective_date) {
          metaParts.push(`Hiệu lực công bố: ${formatDisplayDate(ref.announced_effective_date)}`);
        }
        li.appendChild(el("p", "legal-ref-meta", `${metaParts.join(" · ")}. ${ref.notes || ""}`));
        list.appendChild(li);
      }
      refsEl.appendChild(list);
    }

    function loadIndex() {
      if (cachedIndex) {
        return Promise.resolve(cachedIndex);
      }
      if (loadingPromise) {
        return loadingPromise;
      }
      loadingPromise = fetch("./legal-index.json", { cache: "no-store" })
        .then((res) => {
          if (!res.ok) {
            throw new Error(`HTTP ${res.status}`);
          }
          return res.json();
        })
        .then((data) => {
          if (!validateIndexShape(data)) {
            throw new Error("Invalid legal index schema");
          }
          cachedIndex = data;
          populateDocOptions(data);
          renderReferences(data.references);
          return data;
        })
        .finally(() => {
          loadingPromise = null;
        });
      return loadingPromise;
    }

    function renderResult(view) {
      clearNode(outputEl);
      if (view.status === "empty") {
        outputEl.hidden = true;
        if (clearBtn) {
          clearBtn.hidden = true;
        }
        return;
      }

      outputEl.hidden = false;
      if (clearBtn) {
        clearBtn.hidden = false;
      }

      const header = el("div", "legal-header");
      header.appendChild(el("h3", "", view.title));
      if (view.asOfDate) {
        header.appendChild(el("span", "legal-meta", `Mốc tra cứu: ${formatDisplayDate(view.asOfDate)}`));
      }
      outputEl.appendChild(header);

      if (view.message) {
        const cls =
          view.status === "source_error" || view.status === "unverified_validity"
            ? "legal-note legal-note-warn"
            : "legal-note";
        outputEl.appendChild(el("p", cls, view.message));
      }

      if (Array.isArray(view.results) && view.results.length > 0) {
        const list = el("ul", "legal-list");
        for (const item of view.results) {
          const li = el("li", "legal-card");

          const top = el("div", "legal-card-top");
          top.appendChild(el("strong", "legal-law-no", `${item.law_no} · ${item.location_label}`));
          const badgeClass = item.is_warning ? "legal-badge legal-badge-warn" : "legal-badge legal-badge-ok";
          top.appendChild(el("span", badgeClass, item.validity_label));
          li.appendChild(top);

          if (item.heading) {
            li.appendChild(el("p", "legal-heading", item.heading));
          }

          li.appendChild(el("pre", "legal-verbatim", item.text));

          const meta = el(
            "p",
            "legal-card-meta",
            `Ngày rà soát: ${formatDisplayDate(item.reviewed_at)}${item.anchor_notice ? ` · ${item.anchor_notice}` : ""}`
          );
          li.appendChild(meta);

          const sources = el("div", "legal-sources");
          if (item.text_source_url) {
            const textLink = el("a", "legal-source-link", `Nguồn câu chữ: ${item.text_source_label} ↗`);
            textLink.href = item.text_source_url;
            textLink.target = "_blank";
            textLink.rel = "noopener noreferrer";
            sources.appendChild(textLink);
          }
          if (item.validity_basis_url) {
            const basisLink = el("a", "legal-source-link", `Căn cứ hiệu lực: ${item.validity_basis_label} ↗`);
            basisLink.href = item.validity_basis_url;
            basisLink.target = "_blank";
            basisLink.rel = "noopener noreferrer";
            sources.appendChild(basisLink);
          }
          li.appendChild(sources);

          if (item.transition_notes) {
            li.appendChild(el("p", "legal-transition", `Ghi chú chuyển tiếp/hiệu lực: ${item.transition_notes}`));
          }
          if (item.verification_note) {
            li.appendChild(el("p", "legal-verification-note", item.verification_note));
          }

          list.appendChild(li);
        }
        outputEl.appendChild(list);
      }

      outputEl.appendChild(el("p", "legal-disclaimer", view.disclaimer || LEGAL_DISCLAIMER));
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      const q = input.value.trim();
      if (!q) {
        renderResult({ status: "empty" });
        return;
      }
      clearNode(outputEl);
      outputEl.hidden = false;
      outputEl.appendChild(el("p", "legal-note", "Đang tải chỉ mục văn bản pháp luật..."));

      loadIndex()
        .then((index) => {
          const view = searchLegalIndex(index, q, {
            docId: docSelect ? docSelect.value : "all",
            asOfDate: dateInput ? dateInput.value : "",
          });
          renderResult(view);
        })
        .catch(() => {
          renderResult({
            status: "source_error",
            title: "Không tải được chỉ mục tra cứu luật",
            message:
              "Nguồn dữ liệu pháp luật tĩnh (legal-index.json) tạm thời không tải được hoặc bị lỗi định dạng. Bản tin thị trường và trợ lý theo mã vẫn hoạt động bình thường.",
            results: [],
            disclaimer: LEGAL_DISCLAIMER,
          });
        });
    });

    if (clearBtn) {
      clearBtn.addEventListener("click", function () {
        input.value = "";
        if (docSelect) {
          docSelect.value = "all";
        }
        if (dateInput) {
          dateInput.value = "";
        }
        renderResult({ status: "empty" });
        input.focus();
      });
    }
  }

  mountLegalSearch();
})(typeof globalThis !== "undefined" ? globalThis : this);

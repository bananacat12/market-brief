"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const legal = require("./site/legal-search.js");

const realIndex = JSON.parse(
  fs.readFileSync(path.join(__dirname, "site", "legal-index.json"), "utf8")
);

// Fixture index covering duplicate articles, split effective dates, not-yet-effective,
// unverified, and conflicting clauses (F02–F06).
const fixtureIndex = {
  schema_version: 1,
  scope: "vn_securities_law",
  reviewed_at: "2026-12-20",
  verified_date_range: { from: "2021-01-01", to_exclusive: "2026-12-21" },
  documents: [
    {
      doc_id: "doc-a",
      law_no: "54/2019/QH14",
      title: "Luật Chứng khoán",
      issued_date: "2019-11-26",
      effective_from: "2021-01-01",
      effective_to_exclusive: null,
    },
    {
      doc_id: "doc-b",
      law_no: "56/2024/QH15",
      title: "Luật sửa đổi 9 luật",
      issued_date: "2024-11-29",
      effective_from: "2025-01-01",
      effective_to_exclusive: null,
    },
    {
      doc_id: "doc-c",
      law_no: "FIXTURE-2026",
      title: "Fixture chưa có hiệu lực",
      issued_date: "2026-11-13",
      effective_from: "2027-03-01",
      effective_to_exclusive: null,
    },
  ],
  references: [
    {
      ref_id: "luat-26-2026-qh16",
      law_no: "26/2026/QH16",
      title: "Luật sửa đổi Luật Chứng khoán",
      issued_date: "2026-11-13",
      announced_effective_date: "2027-03-01",
      url: "https://vanban.chinhphu.vn/?docid=220638&pageid=27160",
    },
  ],
  chunks: [
    {
      chunk_id: "doc-a:d1",
      doc_id: "doc-a",
      article: "1",
      clause: null,
      point: null,
      heading: "Phạm vi điều chỉnh",
      text: "Điều 1. Phạm vi điều chỉnh bản A.",
      effective_from: "2021-01-01",
      effective_to_exclusive: "2025-01-01",
      validity_status: "verified_in_range",
      text_source_url: "https://vanban.chinhphu.vn/?docid=198541&pageid=27160",
      validity_basis_url: "https://vanban.chinhphu.vn/?docid=198541&pageid=27160",
      anchor_type: "document",
      reviewed_at: "2026-12-20",
    },
    {
      chunk_id: "doc-b:d1",
      doc_id: "doc-b",
      article: "1",
      clause: "9",
      point: null,
      heading: "Sửa đổi quy định TPDN riêng lẻ",
      text: "Điều 1 khoản 9. Quy định sửa đổi áp dụng từ 01/01/2026.",
      effective_from: "2026-01-01",
      effective_to_exclusive: null,
      validity_status: "verified_in_range",
      text_source_url: "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/01/luat56.pdf#page=30",
      validity_basis_url: "https://vanban.chinhphu.vn/?docid=212484&pageid=27160",
      anchor_type: "page",
      reviewed_at: "2026-12-20",
    },
    {
      chunk_id: "doc-c:d10",
      doc_id: "doc-c",
      article: "10",
      clause: null,
      point: null,
      heading: "Cơ chế thử nghiệm sandbox",
      text: "Điều 10. Sandbox dự kiến áp dụng 01/03/2027.",
      effective_from: "2027-03-01",
      effective_to_exclusive: null,
      validity_status: "not_yet_effective",
      text_source_url: "https://vanban.chinhphu.vn/?docid=220638&pageid=27160",
      validity_basis_url: "https://vanban.chinhphu.vn/?docid=220638&pageid=27160",
      anchor_type: "document",
      reviewed_at: "2026-12-20",
    },
    {
      chunk_id: "doc-a:d120",
      doc_id: "doc-a",
      article: "120",
      clause: null,
      point: null,
      heading: "Công bố thông tin",
      text: "Điều 120. Công bố thông tin chưa đối chiếu diff.",
      effective_from: "2021-01-01",
      effective_to_exclusive: null,
      validity_status: "unverified",
      text_source_url: "https://vanban.chinhphu.vn/?docid=198541&pageid=27160",
      validity_basis_url: "https://vanban.chinhphu.vn/?docid=198541&pageid=27160",
      anchor_type: "document",
      reviewed_at: "2026-12-20",
    },
    {
      chunk_id: "doc-a:d99",
      doc_id: "doc-a",
      article: "99",
      clause: null,
      point: null,
      heading: "Mâu thuẫn nguồn",
      text: "Điều 99. Nội dung fixture mâu thuẫn.",
      effective_from: "2021-01-01",
      effective_to_exclusive: null,
      validity_status: "conflict",
      text_source_url: "https://vanban.chinhphu.vn/?docid=198541&pageid=27160",
      validity_basis_url: "https://vanban.chinhphu.vn/?docid=198541&pageid=27160",
      anchor_type: "document",
      reviewed_at: "2026-12-20",
    },
  ],
};

test("Real index satisfies schema, separate URLs, and excludes 26/2026/QH16 from chunks", () => {
  assert.equal(realIndex.schema_version, 1);
  assert.ok(realIndex.documents.length >= 2);
  assert.ok(realIndex.chunks.length >= 10);
  const activeIds = new Set(realIndex.documents.map((d) => d.doc_id));
  assert.ok(!activeIds.has("luat-26-2026-qh16"));
  assert.ok(realIndex.references.some((r) => r.law_no.includes("26/2026/QH16")));
  assert.ok(realIndex.references.some((r) => r.law_no.includes("24/VBHN-VPQH")));

  for (const chunk of realIndex.chunks) {
    assert.ok(legal.sanitizeHttpUrl(chunk.text_source_url), `Bad text_source_url on ${chunk.chunk_id}`);
    assert.ok(legal.sanitizeHttpUrl(chunk.validity_basis_url), `Bad validity_basis_url on ${chunk.chunk_id}`);
    assert.notEqual(chunk.validity_status, "unverified");
  }
});

test("F01: Accented and unaccented keyword search both find matching real clause", () => {
  const accented = legal.searchLegalIndex(realIndex, "vốn chủ sở hữu");
  const unaccented = legal.searchLegalIndex(realIndex, "von chu so huu");
  assert.equal(accented.status, "found");
  assert.equal(unaccented.status, "found");
  assert.equal(accented.results[0].chunk_id, "luat-56-2024-qh15:d10:k2");
  assert.equal(unaccented.results[0].chunk_id, "luat-56-2024-qh15:d10:k2");
  assert.match(accented.results[0].text, /điểm a khoản 11 Điều 1/);
  assert.match(accented.results[0].text, /01 tháng 01 năm 2026/);
});

test("Exact Dieu/Khoan/Diem lookup on real index returns Điều 11 khoản 1 điểm b with verbatim Công báo ending and #page=31", () => {
  const query = "Điều 11 khoản 1 điểm b Luật 56/2024/QH15";
  const res = legal.searchLegalIndex(realIndex, query);
  assert.equal(res.status, "found");
  assert.equal(res.results.length, 1);
  const item = res.results[0];
  assert.equal(item.chunk_id, "luat-56-2024-qh15:d11:k1:b");
  assert.equal(item.law_no, "56/2024/QH15");
  assert.equal(item.article, "11");
  assert.equal(item.clause, "1");
  assert.equal(item.point, "b");
  assert.equal(
    item.text_source_url,
    "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/01/luat56.pdf#page=31"
  );
  assert.match(item.text_source_label, /trang 31/i);
  assert.ok(item.validity_basis_url.includes("docid=212484"));
  assert.ok(item.transition_notes.includes("01/01/2026"));

  // Independent expectation against Công báo Luật 56/2024/QH15 (not derived from manifest).
  const expectedEnding =
    "sau khi hoàn thành việc phân phối trái phiếu doanh nghiệp riêng lẻ thì thực hiện theo quy định của Luật này;";
  assert.ok(
    item.text.includes(expectedEnding),
    `Expected verbatim ending missing in text: ${item.text}`
  );
  assert.ok(
    !item.text.includes("điểm c khoản 9 Điều 1"),
    "Unexpected paraphrase found in verbatim text"
  );
  assert.ok(
    !item.transition_notes.includes("điểm c khoản 9 Điều 1"),
    "Unexpected paraphrase found in transition_notes"
  );

  // Also check Điều 11 a/c point to #page=31, Điều 10 stays at #page=30, and Điều 1–3 of 54/2019/QH14 use signed original URL.
  for (const id of ["luat-56-2024-qh15:d11:k1:a", "luat-56-2024-qh15:d11:k1:c"]) {
    const chunk = realIndex.chunks.find((c) => c.chunk_id === id);
    assert.equal(
      chunk.text_source_url,
      "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/01/luat56.pdf#page=31"
    );
  }
  for (const id of ["luat-56-2024-qh15:d10:k1", "luat-56-2024-qh15:d10:k2"]) {
    const chunk = realIndex.chunks.find((c) => c.chunk_id === id);
    assert.equal(
      chunk.text_source_url,
      "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/01/luat56.pdf#page=30"
    );
  }
  for (const id of ["luat-54-2019-qh14:d1", "luat-54-2019-qh14:d2", "luat-54-2019-qh14:d3"]) {
    const chunk = realIndex.chunks.find((c) => c.chunk_id === id);
    assert.equal(
      chunk.text_source_url,
      "https://vanban.chinhphu.vn/?docid=198541&pageid=27160"
    );
  }
});

test("F02: Duplicate article numbers across documents return all matching docs", () => {
  const res = legal.searchLegalIndex(fixtureIndex, "Điều 1");
  assert.equal(res.status, "found");
  assert.equal(res.results.length, 2);
  const lawNos = new Set(res.results.map((r) => r.law_no));
  assert.ok(lawNos.has("54/2019/QH14"));
  assert.ok(lawNos.has("56/2024/QH15"));
});

test("F03/F05: Exclusive end bound and split effective dates between 2025-01-01 and 2026-01-01", () => {
  // 2024-12-31: doc-a:d1 active, doc-b:d1 not yet effective
  const r2024 = legal.searchLegalIndex(fixtureIndex, "Điều 1", { asOfDate: "2024-12-31" });
  const a2024 = r2024.results.find((r) => r.chunk_id === "doc-a:d1");
  const b2024 = r2024.results.find((r) => r.chunk_id === "doc-b:d1");
  assert.equal(a2024.validity_status, "verified_in_range");
  assert.equal(b2024.validity_status, "not_yet_effective");

  // 2025-01-01: doc-a:d1 expired (exclusive bound!), doc-b:d1 still not yet effective
  const r2025 = legal.searchLegalIndex(fixtureIndex, "Điều 1", { asOfDate: "2025-01-01" });
  const a2025 = r2025.results.find((r) => r.chunk_id === "doc-a:d1");
  const b2025 = r2025.results.find((r) => r.chunk_id === "doc-b:d1");
  assert.equal(a2025.validity_status, "expired");
  assert.equal(b2025.validity_status, "not_yet_effective");

  // 2026-01-01: doc-b:d1 becomes active
  const r2026 = legal.searchLegalIndex(fixtureIndex, "Điều 1", { asOfDate: "2026-01-01" });
  const b2026 = r2026.results.find((r) => r.chunk_id === "doc-b:d1");
  assert.equal(b2026.validity_status, "verified_in_range");
});

test("F04: Not-yet-effective clause and reference-only 26/2026/QH16 never claim active", () => {
  const res = legal.searchLegalIndex(fixtureIndex, "sandbox");
  assert.equal(res.status, "found");
  assert.equal(res.results[0].validity_status, "not_yet_effective");
  assert.equal(res.results[0].is_applicable, false);

  const refQuery = legal.searchLegalIndex(realIndex, "Luật 26/2026/QH16");
  assert.equal(refQuery.status, "out_of_version_range");
  assert.equal(refQuery.results.length, 0);
  assert.equal(refQuery.references.length, 1);
  assert.match(refQuery.message, /01\/03\/2027/);
});

test("F05: Out-of-range and invalid dates are rejected explicitly", () => {
  assert.equal(
    legal.searchLegalIndex(realIndex, "Điều 1", { asOfDate: "2020-12-31" }).status,
    "out_of_version_range"
  );
  assert.equal(
    legal.searchLegalIndex(realIndex, "Điều 1", { asOfDate: "2026-12-21" }).status,
    "out_of_version_range"
  );
  assert.equal(
    legal.searchLegalIndex(realIndex, "Điều 1", { asOfDate: "2027-03-01" }).status,
    "out_of_version_range"
  );
  assert.equal(
    legal.searchLegalIndex(realIndex, "Điều 1", { asOfDate: "2026-02-30" }).status,
    "invalid_date"
  );
});

test("F06: Unverified, conflict, and corrupt JSON states are handled safely", () => {
  const unv = legal.searchLegalIndex(fixtureIndex, "Điều 120");
  assert.equal(unv.status, "unverified_validity");
  assert.equal(unv.results[0].is_applicable, false);
  assert.match(unv.results[0].validity_label, /Chưa xác minh/);

  const conflict = legal.searchLegalIndex(fixtureIndex, "Điều 99");
  assert.equal(conflict.status, "unverified_validity");
  assert.equal(conflict.results[0].validity_status, "conflict");
  assert.equal(conflict.results[0].is_applicable, false);

  const err = legal.searchLegalIndex({ bad: true }, "Điều 1");
  assert.equal(err.status, "source_error");
});

test("F07: Out-of-scope and not-found queries are distinguished", () => {
  for (const q of [
    "Cách tính thuế TNCN",
    "Luật Kế toán Điều 5",
    "Công ty tôi có vi phạm pháp luật không?",
    "Có nên mua FPT không?",
  ]) {
    const res = legal.searchLegalIndex(realIndex, q);
    assert.equal(res.status, "out_of_scope", `Expected out_of_scope for: ${q}`);
  }

  const nf = legal.searchLegalIndex(realIndex, "chứng quyền có bảo đảm");
  assert.equal(nf.status, "not_found");
});

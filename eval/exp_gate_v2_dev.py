"""Offline experiment comparing gate_v1 vs cleaned gate_v2_clean on frozen Dev 55.

Strictly read-only with respect to production `summarize.py`: imports helpers
from `summarize` and `eval.eval_summarization` and evaluates
`first_valid_candidate` and `title_overlap_candidate` under both gates on
`eval/dev_manifest.json`.

Usage:
    python eval/exp_gate_v2_dev.py
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import time

REPO_ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = Path(__file__).resolve().parent
for _p in (str(REPO_ROOT), str(EVAL_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import eval_summarization as es  # noqa: E402
import summarize  # noqa: E402


TARGET_METHODS = ("first_valid_candidate", "title_overlap_candidate")

ANAPHORA_HEAD_V2_CLEAN = re.compile(
    r"^(?:"
    # gate_v1 baseline
    r"chỉ số này|cổ phiếu này|công ty này|tập đoàn này|điều này|mức này|"
    r"con số này|theo đó|tuy nhiên|trong khi đó|riêng trong|đây là|như vậy|"
    # gate_v2_clean: từ nối chuyển ý phổ quát đầu câu
    r"do đó|do vậy|vì vậy|vì thế|dù vậy|tuy vậy|cùng với đó|mặt khác|ngoài ra|"
    r"bên cạnh đó|hơn nữa|ngược lại|trái lại|ở chiều ngược lại|"
    r"thứ nhất|thứ hai|thứ ba|"
    # gate_v2_clean: hồi chỉ tổng quát đầu câu
    r"các cổ phiếu (?:này|khác)|động thái này|"
    r"(?:dự đoán|ảnh hưởng|xu hướng|diễn biến) này|"
    r"chúng tôi"
    r")\b",
    re.I,
)

ANAPHORA_GROUP_DEMO_V2_CLEAN = re.compile(
    r"\bnhóm(?:\s+[^,.?!;:]{1,25})?\s+này\b",
    re.I,
)

REMOVED_OVERFIT_PATTERNS = (
    "`đồng thái`",
    "`động thái của`",
    "`một (?:số|hướng đi) ... khác`",
    "`còn hôm nay`",
    "`có điều`",
    "`rõ ràng đây là`",
    "`ở chiều (?:mua|bán)\\s+ròng`",
    "`với phần còn lại`",
    "`(?:với|trước|sau)\\s+phiên ... này`",
    "`chỉ số\\s+(?!...)`",
    "`nói cách khác`",
    "toàn bộ `ANAPHORA_MID_V2` (`thỏa thuận này`, `chuỗi giảm này`, `chuỗi tăng này`, `ngưỡng này`, `nhóm này`, `điều này` giữa câu)",
)


def has_unbalanced_quotes(text: str) -> bool:
    """Return True if curly or straight double quotes are unbalanced."""
    depth = 0
    for ch in text:
        if ch == "“":
            depth += 1
        elif ch == "”":
            depth -= 1
            if depth < 0:
                return True
    if depth != 0:
        return True
    if text.count('"') % 2 != 0:
        return True
    return False


def complete_v2(text: str) -> bool:
    """Reject questions (including quoted '?'), lowercase fragments, and unbalanced double quotes."""
    s = text.strip()
    if not s or s.endswith(("?", '?"', "?”")):
        return False
    lead = s.lstrip('“"‘\'(')
    if lead and lead[0].islower():
        return False
    if has_unbalanced_quotes(s):
        return False
    return s.endswith((".", "!")) and not s.endswith("...")


def reject_reason_v2(original: str) -> str | None:
    """Return gate_v2_clean rejection reason for a source sentence, or None if clean."""
    s = original.strip()
    if not s:
        return "empty_sentence"
    if s.endswith(("?", '?"', "?”")):
        return "question_sentence"
    lead = s.lstrip('“"‘\'(')
    if lead and lead[0].islower():
        return "lowercase_fragment"
    if has_unbalanced_quotes(s):
        return "unbalanced_quotes"
    if not complete_v2(original):
        return "incomplete_sentence"
    if ANAPHORA_HEAD_V2_CLEAN.match(original):
        return "anaphora_head_v2_clean"
    if ANAPHORA_GROUP_DEMO_V2_CLEAN.search(original):
        return "anaphora_group_demo_v2_clean"
    return None


def source_match_v2(title: str, prediction: str, evidence: list[str]) -> str | None:
    """Cleaned offline variant of summarize.source_match (gate_v2_clean)."""
    originals = {summarize.sentence_key(s): s for s in evidence if complete_v2(s)}
    title_key = summarize.sentence_key(title)
    selected = None
    for claim in summarize.sentences([prediction]):
        original = originals.get(summarize.sentence_key(claim))
        anaph = bool(original and reject_reason_v2(original) is not None)
        if summarize.has_numeric_claim(claim) and (
            not original or anaph or not summarize.MARKET_SUBJECT.search(original)
        ):
            return None
        if (
            selected is None
            and original
            and summarize.sentence_key(original) != title_key
            and not anaph
            and 8 <= len(original.split()) <= summarize.MAX_EXCERPT_WORDS
        ):
            selected = original
    return selected


def extract_candidates_v2(
    title: str,
    evidence: list[str],
    *,
    max_candidates: int = summarize.MAX_SENTENCE_CANDIDATES,
) -> list[str]:
    """Extract deduplicated gate_v2_clean-approved candidate sentences."""
    return list(
        dict.fromkeys(
            sent for sent in evidence if source_match_v2(title, sent, evidence)
        )
    )[:max_candidates]


def _sha256_file(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _select_summary(method: str, title: str, evidence: list[str], candidates: list[str]) -> str | None:
    if method == "first_valid_candidate":
        return es.run_first_valid_candidate(title, evidence, candidates)
    if method == "title_overlap_candidate":
        return es.run_title_overlap_candidate(title, evidence, candidates)
    raise ValueError(f"Unsupported method: {method}")


def _fmt_pct(num: int, den: int) -> str:
    return f"{num}/{den} ({(num / den):.1%})" if den else f"n/a ({den})"


def _md_cell(text: str | None) -> str:
    if text is None:
        return "`None` *(gate_reject)*"
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def run_experiment(
    items: list[dict],
    paragraphs_by_url: dict[str, list[str]],
    rubric_by_key: dict[tuple[str, str], dict] | None,
    summary_cache: dict[str, dict] | None,
) -> dict:
    scored_by_text: dict[tuple[str, str], dict] = {}
    if rubric_by_key:
        for (url, _m), rb in rubric_by_key.items():
            summary_text = rb.get("summary")
            if isinstance(summary_text, str) and summary_text.strip():
                scored_by_text[(url, summary_text.strip())] = rb

    total = len(items)
    results: dict[str, dict] = {}

    for method in TARGET_METHODS:
        gate_stats: dict[str, dict] = {}
        recs_by_gate: dict[str, list[dict]] = {}

        for gate_name in ("gate_v1", "gate_v2_clean"):
            latencies: list[float] = []
            recs: list[dict] = []
            for item in items:
                url = item["url"]
                title = item["title"]
                publisher = item.get("publisher") or "unknown"
                fetch_status = item.get("fetch_status", "ok")
                paras = paragraphs_by_url.get(url)
                usable = fetch_status == "ok" and isinstance(paras, list) and len(paras) > 0

                summary: str | None = None
                status = "ok"
                if not usable:
                    status = "fetch_error"
                    elapsed_ms = 0.0
                else:
                    evidence = es.truncate_evidence(paras)
                    t0 = time.perf_counter()
                    if gate_name == "gate_v1":
                        candidates = es.extract_candidates(title, evidence)
                    else:
                        candidates = extract_candidates_v2(title, evidence)
                    summary = _select_summary(method, title, evidence, candidates)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    if summary is None:
                        status = "gate_reject"
                latencies.append(elapsed_ms)

                recs.append(
                    {
                        "article_id": item.get("article_id"),
                        "url": url,
                        "title": title,
                        "publisher": publisher,
                        "status": status,
                        "summary": summary,
                        "latency_ms": elapsed_ms,
                    }
                )

            counts = Counter(r["status"] for r in recs)
            ok_count = counts.get("ok", 0)
            fetch_err = counts.get("fetch_error", 0)
            gate_rej = counts.get("gate_reject", 0)
            fallback = total - ok_count

            by_pub: dict[str, dict[str, int]] = {}
            for pub in sorted({r["publisher"] for r in recs}):
                pub_recs = [r for r in recs if r["publisher"] == pub]
                pc = Counter(r["status"] for r in pub_recs)
                by_pub[pub] = {
                    "total": len(pub_recs),
                    "ok": pc.get("ok", 0),
                    "fetch_error": pc.get("fetch_error", 0),
                    "gate_reject": pc.get("gate_reject", 0),
                }

            recs_by_gate[gate_name] = recs
            gate_stats[gate_name] = {
                "total": total,
                "ok": ok_count,
                "fallback": fallback,
                "fetch_error": fetch_err,
                "gate_reject": gate_rej,
                "by_publisher": by_pub,
                "latency": es.latency_summary(latencies),
            }

        changed_rows: list[dict] = []
        v1_pass_count = 0
        v2_known_pass = 0
        v2_known_fail = 0
        v2_unscored_new = 0
        v2_new_gate_reject = 0
        pass_kept_unchanged = 0
        pass_to_pass_changed = 0
        regressed_from_pass = 0
        changed_from_fail = 0
        reason_counts: Counter[str] = Counter()

        for r1, r2 in zip(recs_by_gate["gate_v1"], recs_by_gate["gate_v2_clean"], strict=True):
            url = r1["url"]
            s1 = r1["summary"]
            s2 = r2["summary"]
            rb1 = rubric_by_key.get((url, method)) if rubric_by_key else None
            p1 = es.is_rubric_pass(rb1) if rb1 is not None else None
            if p1 is True:
                v1_pass_count += 1

            if s1 == s2:
                if p1 is True:
                    v2_known_pass += 1
                    pass_kept_unchanged += 1
                elif p1 is False:
                    v2_known_fail += 1
                continue

            reason = reject_reason_v2(s1) if s1 else None
            if reason:
                reason_counts[reason] += 1

            rb2 = scored_by_text.get((url, s2.strip())) if (s2 and s2.strip()) else None
            p2 = es.is_rubric_pass(rb2) if rb2 is not None else None
            if p1 is True:
                if p2 is True:
                    pass_to_pass_changed += 1
                else:
                    regressed_from_pass += 1
            elif p1 is False:
                changed_from_fail += 1

            if s2 is None:
                v2_new_gate_reject += 1
                v2_label = "gate_reject"
            elif p2 is True:
                v2_known_pass += 1
                v2_label = "PASS (blind sheet)"
            elif p2 is False:
                v2_known_fail += 1
                v2_label = "FAIL (blind sheet)"
            else:
                v2_unscored_new += 1
                v2_label = "Chưa chấm mù"

            changed_rows.append(
                {
                    "article_id": r1["article_id"],
                    "publisher": r1["publisher"],
                    "title": r1["title"],
                    "url": url,
                    "v1_summary": s1,
                    "v2_summary": s2,
                    "reason": reason,
                    "v1_pass": p1,
                    "v1_note": rb1.get("note", "") if rb1 else "",
                    "v2_blind_pass": p2,
                    "v2_status_label": v2_label,
                    "v2_note": rb2.get("note", "") if rb2 else "",
                }
            )

        results[method] = {
            "gates": gate_stats,
            "v1_pass_count": v1_pass_count,
            "v2_known_pass": v2_known_pass,
            "v2_known_fail": v2_known_fail,
            "v2_unscored_new": v2_unscored_new,
            "v2_new_gate_reject": v2_new_gate_reject,
            "pass_kept_unchanged": pass_kept_unchanged,
            "pass_to_pass_changed": pass_to_pass_changed,
            "regressed_from_pass": regressed_from_pass,
            "changed_from_fail": changed_from_fail,
            "reason_counts": dict(reason_counts),
            "changed_rows": changed_rows,
        }

    # Reference metrics for bartpho_cached
    bartpho_ref = None
    if summary_cache is not None:
        cached_report = es.evaluate_summarization(
            items,
            paragraphs_by_url,
            methods=("bartpho_cached",),
            summary_cache=summary_cache,
            rubric_by_key=rubric_by_key,
        )
        bm = cached_report["methods"]["bartpho_cached"]
        bartpho_ref = {
            "total": total,
            "ok": bm["error_buckets"]["overall"]["ok"]["numerator"],
            "fallback": bm["metrics"]["fallback_rate"]["numerator"],
            "fetch_error": bm["error_buckets"]["overall"]["fetch_error"]["numerator"],
            "gate_reject": bm["error_buckets"]["overall"]["gate_reject"]["numerator"],
            "pass_summarized_num": bm["metrics"]["rubric_pass_given_summarized"]["numerator"],
            "pass_summarized_den": bm["metrics"]["rubric_pass_given_summarized"]["denominator"],
            "e2e_num": bm["metrics"]["end_to_end_usable_rate"]["numerator"],
            "latency": bm["latency"],
            "by_publisher": bm["error_buckets"]["by_publisher"],
        }

    return {
        "total_articles": total,
        "methods": results,
        "bartpho_cached": bartpho_ref,
    }


def format_markdown(
    exp: dict,
    *,
    dataset_version: str,
    manifest_path: Path,
    summarize_sha256: str | None,
) -> str:
    total = exp["total_articles"]
    try:
        manifest_display = manifest_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        manifest_display = manifest_path.as_posix()
    lines = [
        "# Offline Experiment: `source_match_v2` (`gate_v2_clean`) trên Dev 55",
        "",
        f"- Dataset: `{dataset_version}` (`{total}` articles đóng băng từ `{manifest_display}`)",
        f"- Production `summarize.py` SHA-256 (KHÔNG chỉnh sửa): `{summarize_sha256}`",
        "- Script thí nghiệm: `eval/exp_gate_v2_dev.py` (offline, chỉ đọc từ `summarize.py` và `eval/eval_summarization.py`).",
        "- Latency `Mean / p95 ms` đo riêng bước lọc ứng viên (`gate`) + chọn câu (`select`) trên `evidence` đã cắt sẵn 1024 token.",
        "- Đối chiếu chất lượng dựa trên bảng chấm mù `eval/local/dev-20261225/blind_sheet_4methods.jsonl`; những câu mới chưa từng xuất hiện trong blind sheet được đánh dấu rõ là **Chưa chấm mù**.",
        "",
        "> **Trạng thái đóng băng trước Hold-out:** Đã tỉa bỏ toàn bộ các pattern micro-overfit theo từng bài Dev để chỉ giữ lại các lớp quy tắc ngôn ngữ tiếng Việt tổng quát (`gate_v2_clean`). Bộ quy tắc đã sẵn sàng đóng băng trước khi mở tập Hold-out (vẫn cần chấm mù các câu mới + human spot-check + 20% `intra-annotator κ` và kiểm chứng Hold-out trước khi sửa `summarize.py` production).",
        "",
        "## Quy tắc `gate_v2_clean` (tổng quát, đã tỉa micro-overfit)",
        "",
        "1. **`complete_v2` & kiểm tra ngoặc kép:**",
        "   - Chặn câu hỏi kết thúc bằng `?`, `\"?`, `?”` (`question_sentence`).",
        "   - Chặn mảnh câu bắt đầu bằng chữ thường sau khi bỏ ngoặc mở (`lowercase_fragment`).",
        "   - Chặn câu có ngoặc kép đôi không cân xứng (`unbalanced_quotes`): kiểm tra độ sâu `“`/`”` (bắt cả `“...` thiếu `”` lẫn `...”` thiếu `“`) và số lượng `\"` lẻ; **không** chặn dấu nháy đơn `’` (sở hữu cách tiếng Anh).",
        "   - Giữ yêu cầu kết thúc bằng `.`/`!` và không kết thúc bằng `...`.",
        "2. **`ANAPHORA_HEAD_V2_CLEAN`:** Giữ toàn bộ mẫu `gate_v1` và chỉ giữ các lớp ngôn ngữ phổ quát đầu câu:",
        "   - Từ nối chuyển ý phổ quát: `do đó`, `do vậy`, `vì vậy`, `vì thế`, `dù vậy`, `tuy vậy`, `cùng với đó`, `mặt khác`, `ngoài ra`, `bên cạnh đó`, `hơn nữa`, `ngược lại`, `trái lại`, `ở chiều ngược lại`, `thứ nhất`, `thứ hai`, `thứ ba`.",
        "   - Hồi chỉ tổng quát đầu câu: `các cổ phiếu này/khác`, `động thái này`, `dự đoán/ảnh hưởng/xu hướng/diễn biến này`, `chúng tôi`.",
        "3. **`ANAPHORA_GROUP_DEMO_V2_CLEAN`:** Chặn cụm danh từ chỉ định `\\bnhóm(?:\\s+[^,.?!;:]{1,25})?\\s+này\\b` (bao quát cả `nhóm này` lẫn `nhóm <X> này`).",
        "",
        "### Các pattern micro-overfit theo bài Dev đã loại bỏ",
        "",
        "- Đã gỡ bỏ khỏi `gate_v2` bản cũ: " + ", ".join(REMOVED_OVERFIT_PATTERNS) + ".",
        "",
        "## Bảng so sánh tổng hợp `gate_v1` vs `gate_v2_clean`",
        "",
        "| Method | Gate | Fallback Rate | `gate_reject` | `fetch_error` | Mean / p95 ms | Câu đổi vs v1 | Regress từ v1 PASS | E2E Known Pass (blind) | Câu mới chờ chấm mù |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for method in TARGET_METHODS:
        m = exp["methods"][method]
        g1 = m["gates"]["gate_v1"]
        g2 = m["gates"]["gate_v2_clean"]
        lines.append(
            f"| `{method}` | `gate_v1` | {_fmt_pct(g1['fallback'], total)} | {_fmt_pct(g1['gate_reject'], total)} | "
            f"{_fmt_pct(g1['fetch_error'], total)} | {g1['latency']['mean_ms']:.2f} / {g1['latency']['p95_ms']:.2f} | "
            f"— | — | {_fmt_pct(m['v1_pass_count'], total)} | 0 |"
        )
        lines.append(
            f"| `{method}` | `gate_v2_clean` | {_fmt_pct(g2['fallback'], total)} | {_fmt_pct(g2['gate_reject'], total)} | "
            f"{_fmt_pct(g2['fetch_error'], total)} | {g2['latency']['mean_ms']:.2f} / {g2['latency']['p95_ms']:.2f} | "
            f"{len(m['changed_rows'])} | {m['regressed_from_pass']} | {_fmt_pct(m['v2_known_pass'], total)} | {m['v2_unscored_new']} |"
        )

    bm = exp.get("bartpho_cached")
    if bm is not None:
        lines.append(
            f"| `bartpho_cached` *(ref)* | `cache` | {_fmt_pct(bm['fallback'], total)} | {_fmt_pct(bm['gate_reject'], total)} | "
            f"{_fmt_pct(bm['fetch_error'], total)} | n/a *(live GPU/CPU cache)* | — | — | "
            f"{_fmt_pct(bm['e2e_num'], total)} | 0 |"
        )

    lines.extend(
        [
            "",
            "> **Lưu ý:** Cột `E2E Known Pass (blind)` của `gate_v2_clean` là **cận dưới đã được xác nhận trong blind sheet** (cộng các câu giữ nguyên đạt PASS từ `gate_v1` và các câu đổi mới trùng với câu đã từng đạt PASS trong `blind_sheet_4methods.jsonl`). Các câu mới chưa có trong blind sheet cần chấm mù bổ sung để có E2E chính xác tuyệt đối.",
            "",
            "## Phân rã theo nhà xuất bản",
            "",
            "| Method | Gate | Publisher | OK | `fetch_error` | `gate_reject` |",
            "| --- | --- | --- | ---: | ---: | ---: |",
        ]
    )

    for method in TARGET_METHODS:
        for gate_name in ("gate_v1", "gate_v2_clean"):
            by_pub = exp["methods"][method]["gates"][gate_name]["by_publisher"]
            for pub, st in by_pub.items():
                lines.append(
                    f"| `{method}` | `{gate_name}` | `{pub}` | "
                    f"{_fmt_pct(st['ok'], st['total'])} | {_fmt_pct(st['fetch_error'], st['total'])} | {_fmt_pct(st['gate_reject'], st['total'])} |"
                )

    lines.extend(["", "## Danh sách các câu đã đổi sang câu mới (so với `gate_v1`)", ""])

    for method in TARGET_METHODS:
        m = exp["methods"][method]
        rows = m["changed_rows"]
        lines.append(f"### `{method}` ({len(rows)} bài đổi; {m['v2_new_gate_reject']} bài mới sang `gate_reject`; {m['regressed_from_pass']} regression từ v1 PASS)")
        lines.append("")
        if m["reason_counts"]:
            reason_summary = ", ".join(f"`{k}`: {v}" for k, v in sorted(m["reason_counts"].items()))
            lines.append(f"- Lý do `gate_v2_clean` chặn câu `gate_v1`: {reason_summary}")
            lines.append(
                f"- Tác động theo blind sheet: giữ nguyên v1 PASS (`{m['pass_kept_unchanged']}`), "
                f"đổi từ v1 PASS → v2_clean PASS (`{m['pass_to_pass_changed']}`), "
                f"đổi từ v1 FAIL (`{m['changed_from_fail']}`), "
                f"câu mới đạt PASS (`{m['v2_known_pass'] - m['pass_kept_unchanged']}`, gồm `{m['pass_to_pass_changed']}` PASS→PASS và `{m['v2_known_pass'] - m['pass_kept_unchanged'] - m['pass_to_pass_changed']}` FAIL→PASS), "
                f"câu mới FAIL (`{sum(1 for r in rows if r['v2_blind_pass'] is False)}`), "
                f"chuyển sang `gate_reject` (`{m['v2_new_gate_reject']}`), "
                f"chưa chấm mù (`{m['v2_unscored_new']}`)."
            )
            lines.append("")

        lines.append("| Article ID | Lý do chặn v1 | v1 (bị chặn) | v2_clean (câu mới) | Blind v1 → v2_clean |")
        lines.append("| --- | --- | --- | --- | --- |")
        for r in rows:
            v1_label = "PASS" if r["v1_pass"] is True else ("FAIL" if r["v1_pass"] is False else "n/a")
            lines.append(
                f"| `{r['article_id']}` | `{r['reason']}` | {_md_cell(r['v1_summary'])} | "
                f"{_md_cell(r['v2_summary'])} | {v1_label} → {r['v2_status_label']} |"
            )
        lines.append("")

    # Data-driven assessment
    fv = exp["methods"]["first_valid_candidate"]
    to = exp["methods"]["title_overlap_candidate"]
    fv_g1 = fv["gates"]["gate_v1"]
    fv_g2 = fv["gates"]["gate_v2_clean"]
    to_g1 = to["gates"]["gate_v1"]
    to_g2 = to["gates"]["gate_v2_clean"]

    def _compare_ref(known_pass: int) -> str:
        if bm is None:
            return "chưa có mốc tham chiếu `bartpho_cached`"
        ref_num = bm["e2e_num"]
        delta = known_pass - ref_num
        delta_pp = (delta / total) * 100.0 if total else 0.0
        ref_str = f"`bartpho_cached` ({_fmt_pct(ref_num, total)})"
        if delta > 0:
            return f"**vượt {ref_str}** ở mức `+{delta}` bài (+{delta_pp:.1f} điểm %)"
        if delta == 0:
            return f"**ngang bằng {ref_str}** (`0` bài chênh lệch)"
        return f"thấp hơn {ref_str} `{delta}` bài ({delta_pp:.1f} điểm %)"

    lines.extend(
        [
            "## Nhận định đánh giá khả năng vượt `bartpho_cached` (0 đồng / CPU thuần)",
            "",
            "- **`first_valid_candidate` + `gate_v2_clean`:**",
            f"  - `Fallback Rate`: **{_fmt_pct(fv_g1['fallback'], total)}** → **{_fmt_pct(fv_g2['fallback'], total)}** (`gate_reject`: `{fv_g1['gate_reject']}` → `{fv_g2['gate_reject']}`).",
            f"  - Cận dưới blind-verified: **{_fmt_pct(fv['v1_pass_count'], total)}** → **{_fmt_pct(fv['v2_known_pass'], total)}** (`{fv['regressed_from_pass']}` regression từ v1 PASS) — {_compare_ref(fv['v2_known_pass'])}, còn **{fv['v2_unscored_new']}** câu mới chờ chấm mù bổ sung.",
            f"  - Chi phí CPU: **`{fv_g2['latency']['mean_ms']:.2f} ms`** trung bình (`p95 = {fv_g2['latency']['p95_ms']:.2f} ms`), **0 đồng**, không phụ thuộc `HF_TOKEN`/`BARTPHO_BUNDLE_KEY`.",
            "- **`title_overlap_candidate` + `gate_v2_clean`:**",
            f"  - `Fallback Rate`: **{_fmt_pct(to_g1['fallback'], total)}** → **{_fmt_pct(to_g2['fallback'], total)}** (`gate_reject`: `{to_g1['gate_reject']}` → `{to_g2['gate_reject']}`).",
            f"  - Cận dưới blind-verified: **{_fmt_pct(to['v1_pass_count'], total)}** → **{_fmt_pct(to['v2_known_pass'], total)}** (`{to['regressed_from_pass']}` regression từ v1 PASS) — {_compare_ref(to['v2_known_pass'])}, còn **{to['v2_unscored_new']}** câu mới chờ chấm mù bổ sung.",
            f"  - Chi phí CPU: **`{to_g2['latency']['mean_ms']:.2f} ms`** trung bình (`p95 = {to_g2['latency']['p95_ms']:.2f} ms`).",
            "- **Lưu ý rủi ro & bước tiếp theo:**",
            "  - Mặc dù đã loại bỏ các pattern micro-overfit theo từng bài Dev để giữ bộ quy tắc `gate_v2_clean` tổng quát, các quy tắc này vẫn được hình thành sau khi khảo sát Dev 55.",
            "  - Trước khi sửa `summarize.py` production: (1) chấm mù bổ sung toàn bộ các câu mới của `gate_v2_clean` (kèm human spot-check + 20% `intra-annotator κ`), (2) đóng băng `gate_v2_clean` và đánh giá kiểm chứng độc lập trên tập **Hold-out** mới (embargo >= 48h), (3) chỉ merge vào `summarize.py` hoặc thực thi nhánh **Kill/Fix BARTpho** sau khi có số liệu Hold-out (xem `docs/decisions.md` — ADR-003).",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline gate_v1 vs gate_v2_clean experiment on Dev 55.")
    parser.add_argument("--manifest", type=Path, default=EVAL_DIR / "dev_manifest.json")
    parser.add_argument(
        "--rubric",
        type=Path,
        default=EVAL_DIR / "local" / "dev-20261225" / "blind_sheet_4methods.jsonl",
    )
    parser.add_argument(
        "--blind-key",
        type=Path,
        default=EVAL_DIR / "local" / "dev-20261225" / "blind_sheet_4methods.key.json",
    )
    parser.add_argument("--summary-cache", type=Path, default=REPO_ROOT / "summary-cache.json")
    parser.add_argument("--md-out", type=Path, default=EVAL_DIR / "dev_gate_v2_experiment.md")
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    rel = manifest.get("local_fulltext_relpath", "")
    local_path = Path(rel) if Path(rel).is_absolute() else (REPO_ROOT / rel)
    paragraphs_by_url = es.load_paragraphs_jsonl(local_path)

    rubric_by_key = None
    if args.rubric.exists():
        blind_key = args.blind_key if args.blind_key.exists() else None
        rubric_by_key = es.load_rubric_jsonl(args.rubric, blind_key_path=blind_key)

    summary_cache = es.load_summary_cache(args.summary_cache) if args.summary_cache.exists() else None

    exp = run_experiment(manifest.get("items", []), paragraphs_by_url, rubric_by_key, summary_cache)
    md = format_markdown(
        exp,
        dataset_version=manifest.get("dataset_version", "unspecified"),
        manifest_path=args.manifest,
        summarize_sha256=_sha256_file(REPO_ROOT / "summarize.py"),
    )

    args.md_out.parent.mkdir(parents=True, exist_ok=True)
    args.md_out.write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

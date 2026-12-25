# Summarization Evaluation

- Dataset: `dev-20261225` (`55` articles)
- Base model: `vinai/bartpho-syllable@36eee8b4d648dd99da56462edcda3c5c97f7f3de`
- Adapter SHA-256: `3e30cb2d91dc78d3349c69332abe054f5d521328c84d6706b95842e59edbc39f`
- Splitter/gate SHA-256: `20986de09e2e8b9bd4059d2b52564b5e9c3fdf2a35bff5a49acb29d245dceb39`
- Tokenizer mode: `regex_approx`, config: `{'MAX_EXCERPT_WORDS': 25, 'MAX_SENTENCE_CANDIDATES': 12, 'max_tokens': 1024}`

| Method | Fallback Rate | Rubric Pass \| Summarized | E2E Usable Rate | fetch_err | gate_rej | runtime_err | Mean ms | p95 ms | Cold-start ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `lead1_raw` | 45/55 (81.8%) | n/a (10) | n/a (55) | 1/55 (1.8%) | 44/55 (80.0%) | 0/55 (0.0%) | 0.35 | 0.65 | n/a |
| `first_valid_candidate` | 3/55 (5.5%) | n/a (52) | n/a (55) | 1/55 (1.8%) | 2/55 (3.6%) | 0/55 (0.0%) | 0.24 | 0.37 | n/a |
| `title_overlap_candidate` | 3/55 (5.5%) | n/a (52) | n/a (55) | 1/55 (1.8%) | 2/55 (3.6%) | 0/55 (0.0%) | 1.03 | 1.97 | n/a |

> **Lưu ý về `bartpho_reranker`:** Máy hiện chưa thiết lập `HF_TOKEN` và `BARTPHO_BUNDLE_KEY`, nên chưa chạy live `bartpho_reranker`. Bảng dưới đây bổ sung so sánh nhanh giữa 3 phương pháp CPU với các bản tóm tắt BARTpho đã cache trong `summary-cache.json` (`44` `summary` live + `6` `summary_to_recheck` của VnExpress = `50/55` bài; `5/55` bài không có output cache). Kết quả chi tiết được lưu ở `eval/dev_summarization_cache_comparison.json`.

## Phân rã 3 thùng lỗi theo nhà xuất bản

| Method | Publisher | Total | OK | `fetch_error` | `gate_reject` | `runtime_error` |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `lead1_raw` | `VnEconomy` | 44 | 10/44 (22.7%) | 0/44 (0.0%) | 34/44 (77.3%) | 0/44 (0.0%) |
| `lead1_raw` | `VnExpress` | 11 | 0/11 (0.0%) | 1/11 (9.1%) | 10/11 (90.9%) | 0/11 (0.0%) |
| `first_valid_candidate` | `VnEconomy` | 44 | 43/44 (97.7%) | 0/44 (0.0%) | 1/44 (2.3%) | 0/44 (0.0%) |
| `first_valid_candidate` | `VnExpress` | 11 | 9/11 (81.8%) | 1/11 (9.1%) | 1/11 (9.1%) | 0/11 (0.0%) |
| `title_overlap_candidate` | `VnEconomy` | 44 | 43/44 (97.7%) | 0/44 (0.0%) | 1/44 (2.3%) | 0/44 (0.0%) |
| `title_overlap_candidate` | `VnExpress` | 11 | 9/11 (81.8%) | 1/11 (9.1%) | 1/11 (9.1%) | 0/11 (0.0%) |

- **`fetch_error` (1/55):** `vn-20261219-01` (VnExpress, `selector_empty`) — *5 lưu ý khi canh mua cổ phiếu giữa lúc thị trường rung lắc*
- **`gate_reject` ở `first_valid_candidate` / `title_overlap_candidate` (2/55):** `vn-20261223-07` (VnExpress), `vn-20261220-01` (VnEconomy)

## So sánh nhanh với output BARTpho đã cache (`summary-cache.json`)

| Method | Trùng nguyên văn (`44` live) | Trùng nguyên văn (`6` recheck) | Tổng (`50` bài có cache) |
| --- | ---: | ---: | ---: |
| `lead1_raw` | 6/44 (13.6%) | 0/6 (0.0%) | 6/50 (12.0%) |
| `first_valid_candidate` | 25/44 (56.8%) | 3/6 (50.0%) | 28/50 (56.0%) |
| `title_overlap_candidate` | 7/44 (15.9%) | 3/6 (50.0%) | 10/50 (20.0%) |

*(Ghi chú: Tóm tắt trong `summary-cache.json` được tạo bởi BARTpho dùng tokenizer chính xác và HTML tại thời điểm crawl live, trong khi 3 baseline CPU dùng snapshot đóng băng `eval/local/dev-20261225/paragraphs.jsonl` và `regex_approx` 1024 token.)*

### Đối chiếu trực tiếp 5 ca BARTpho lệch/ngược ý (`plan-mid-level.md`)

| Ca lỗi | Tiêu đề | BARTpho cached (`summary-cache.json`) | `first_valid_candidate` | `title_overlap_candidate` |
| --- | --- | --- | --- | --- |
| **VSDC** (`vn-20261221-07`) | Chủ tịch VSDC: Cần chứng khoán hóa các khoản vay bất động sản, giảm áp lực cho ngân hàng | `summary`: Một trong những nội dung đang được nghiên cứu là kéo dài thời gian giao dịch, trước mắt là triển khai giao dịch xuyên trưa. | Một trong những nội dung đang được nghiên cứu là kéo dài thời gian giao dịch, trước mắt là triển khai giao dịch xuyên trưa. | Một hướng đi dài hạn khác được ông Sơn đề cập là chứng khoán hóa các khoản vay bất động sản. |
| **Pyn Elite Fund** (`vn-20261223-06`) | "Cá mập" Pyn Elite Fund: Nhiều cổ phiếu định giá rất rẻ, P/E 3-4 lần nhưng vẫn có thể giảm thêm | `summary`: Quan điểm của quỹ về triển vọng lợi nhuận HVN tích cực hơn so với số liệu do nhóm phân tích đưa ra. | Cổ phiếu đang rất rẻ và tiềm năng tăng giá là điều khá rõ ràng. | Cổ phiếu đang rất rẻ và tiềm năng tăng giá là điều khá rõ ràng. |
| **Nvidia** (`us-20261217-01`) | Nvidia mất gần một nửa giá trị vốn hóa thị trường chỉ sau hơn hai tháng | `summary`: Phiên ngày thứ Năm (16/12), cổ phiếu Nvidia phục hồi 3,4%, đạt mức hơn 123 USD/cổ phiếu. | Phiên ngày thứ Năm (16/12), cổ phiếu Nvidia phục hồi 3,4%, đạt mức hơn 123 USD/cổ phiếu. | Kết thúc phiên 16/12, giá trị vốn hóa của Nvidia còn 2,96 nghìn tỷ USD. |
| **VN-Index thủng 1.600** (`vn-20261222-07`) | VN-Index lần đầu thủng 1.600 điểm sau 9 tháng | `summary_to_recheck`: Sàn TP HCM rơi vào trạng thái "xanh vỏ, đỏ lòng", tức chỉ số tăng nhưng mã giảm lại chiếm ưu thế. | VN-Index sáng nay nhiều lần giằng co trong biên độ hẹp quanh tham chiếu 1.618 điểm. | Dù cắt chuỗi giảm, VN-Index vẫn chưa thoát vùng đáy 9 tháng. |
| **VN-Index dự báo tuần tới** (`vn-20261220-02`) | VN-Index dự báo kiểm định đáy 1625 điểm trong tuần tới | `summary`: Ở chiều ngược lại, HNX-Index tăng 3,36 điểm, đóng cửa tại 239,75 điểm. | Kết phiên ngày 18/12, VN-Index giảm 5,30 điểm, đóng cửa tại 1643,33 điểm. | “VN-Index giảm 5,3 điểm (−0,3%), đóng cửa tại 1643,3 điểm. |

## Blind Rubric Sheet (để chấm tay)

- **File chấm mù (gitignored):** `eval/local/dev-20261225/blind_sheet.jsonl` (**114 dòng**: `lead1_raw=10`, `first_valid_candidate=52`, `title_overlap_candidate=52`).
- **File key ánh xạ (gitignored):** `eval/local/dev-20261225/blind_sheet.key.json`.
- Sau khi điền 3 cờ `main_idea_ok`, `subject_ok`, `numbers_ok` (`true`/`false`) cho các dòng trong `blind_sheet.jsonl`, chạy lại:
  ```powershell
  python eval/eval_summarization.py `
    --manifest eval/dev_manifest.json `
    --methods lead1_raw first_valid_candidate title_overlap_candidate `
    --rubric eval/local/dev-20261225/blind_sheet.jsonl `
    --blind-key eval/local/dev-20261225/blind_sheet.key.json `
    --json-out eval/dev_summarization_report_scored.json `
    --md-out eval/dev_summarization_report_scored.md
  ```

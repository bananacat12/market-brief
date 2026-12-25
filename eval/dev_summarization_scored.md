# Summarization Evaluation

- Dataset: `dev-20261225` (`55` articles)
- Base model: `vinai/bartpho-syllable@36eee8b4d648dd99da56462edcda3c5c97f7f3de`
- Adapter SHA-256: `3e30cb2d91dc78d3349c69332abe054f5d521328c84d6706b95842e59edbc39f`
- Splitter/gate SHA-256: `58317f699ab5ed77f087209f60cfa185299f0e999c7e0b3e89a936daa306cb3b`
- Tokenizer mode: `regex_approx`, config: `{'MAX_EXCERPT_WORDS': 25, 'MAX_SENTENCE_CANDIDATES': 12, 'max_tokens': 1024}`

| Method | Fallback Rate | Rubric Pass \| Summarized | E2E Usable Rate | fetch_err | gate_rej | runtime_err | Mean ms | p95 ms | Cold-start ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `lead1_raw` | 45/55 (81.8%) | 6/10 (60.0%) | 6/55 (10.9%) | 1/55 (1.8%) | 44/55 (80.0%) | 0/55 (0.0%) | 0.29 | 0.46 | n/a |
| `first_valid_candidate` | 3/55 (5.5%) | 26/52 (50.0%) | 26/55 (47.3%) | 1/55 (1.8%) | 2/55 (3.6%) | 0/55 (0.0%) | 0.21 | 0.33 | n/a |
| `title_overlap_candidate` | 3/55 (5.5%) | 22/52 (42.3%) | 22/55 (40.0%) | 1/55 (1.8%) | 2/55 (3.6%) | 0/55 (0.0%) | 0.90 | 1.51 | n/a |
| `bartpho_cached` | 5/55 (9.1%) | 26/50 (52.0%) | 26/55 (47.3%) | 3/55 (5.5%) | 2/55 (3.6%) | 0/55 (0.0%) | 0.23 | 0.35 | n/a |

## Phân rã theo từng tiêu chí rubric (`blind_sheet_4methods.jsonl`)

| Method | Summarized (`ok`) | `main_idea_ok` | `subject_ok` | `numbers_ok` | Rubric Pass \| Summarized | E2E Usable Rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `lead1_raw` | 10/55 | 7/10 (70.0%) | 9/10 (90.0%) | 10/10 (100.0%) | 6/10 (60.0%) | 6/55 (10.9%) |
| `first_valid_candidate` | 52/55 | 34/52 (65.4%) | 38/52 (73.1%) | 50/52 (96.2%) | 26/52 (50.0%) | 26/55 (47.3%) |
| `title_overlap_candidate` | 52/55 | 39/52 (75.0%) | 29/52 (55.8%) | 52/52 (100.0%) | 22/52 (42.3%) | 22/55 (40.0%) |
| `bartpho_cached` | 50/55 | 29/50 (58.0%) | 40/50 (80.0%) | 48/50 (96.0%) | 26/50 (52.0%) | 26/55 (47.3%) |

## Lưu ý minh bạch phương pháp chấm điểm (`blind rubric`)

- Sheet chấm mù `eval/local/dev-20261225/blind_sheet_4methods.jsonl` gồm **`164` dòng** (`lead1_raw=10`, `first_valid_candidate=52`, `title_overlap_candidate=52`, `bartpho_cached=50`), được xáo trộn ẩn tên phương pháp qua `blind_id` và giải mã bằng `eval/local/dev-20261225/blind_sheet_4methods.key.json`.
- Mỗi câu được chấm 3 cờ nhị phân (`main_idea_ok`, `subject_ok`, `numbers_ok`); chỉ đạt `Rubric Pass` khi cả 3 cờ đều là `true`.
- **Giới hạn & kiểm chứng bắt buộc:** Kết quả trên là vòng chấm mù sơ bộ trên tập **Dev** (`dev-20261225`). Trước khi chốt quyết định Go/No-Go hoặc báo cáo kết quả Holdout, cần thực hiện **human spot-check** độc lập và chấm lại **20% mẫu** để đo độ đồng thuận **`intra-annotator κ` (Cohen's kappa)**.
- **Khác biệt nguồn của `bartpho_cached`:** Dữ liệu `bartpho_cached` được đọc từ `summary-cache.json` (`44` `summary` live + `6` `summary_to_recheck`), tạo tại thời điểm crawl live bằng tokenizer chính xác của BARTpho; trong khi 3 baseline CPU (`lead1_raw`, `first_valid_candidate`, `title_overlap_candidate`) chạy trên snapshot đóng băng `eval/local/dev-20261225/paragraphs.jsonl` với `regex_approx` 1024 token.

## Top nguyên nhân rớt chính: `title_overlap_candidate` (`subject_ok` 29/52) vs `bartpho_cached` (`main_idea_ok` 29/50)

### `title_overlap_candidate` rớt `subject_ok` (`23/52` ca rớt; `17/23` ca đã đạt cả `main_idea_ok` lẫn `numbers_ok`)

Dù `title_overlap_candidate` đạt `main_idea_ok` cao nhất (`39/52 = 75.0%`) và `numbers_ok` tuyệt đối (`52/52 = 100.0%`), phương pháp này bị kéo tụt E2E chủ yếu vì chọn các câu phụ thuộc ngữ cảnh câu trước mà `gate_v1` chưa chặn:

1. **Hồi chỉ / chỉ định ngữ đầu câu hoặc giữa câu lọt qua `ANAPHORA` của `gate_v1` (`9` ca):**
   - `vn-20261223-03` (`ngưỡng này`), `us-20261222-01` (`trong nhóm này`), `vn-20261221-08` (`nhóm cổ phiếu này`), `vn-20261219-03` (`điều này` giữa câu), `us-20261219-01` (`Với phiên tăng này`), `us-20261217-02` (`Trước phiên phục hồi này`), `vn-20261217-04` (`Ảnh hưởng này`), `vn-20261222-09` (`Các cổ phiếu khác`), `us-20261219-02` (`Một số nghị sĩ khác`).
2. **Từ nối / trạng ngữ chuyển ý đầu câu lệ thuộc ngữ cảnh trước (`7` ca):**
   - `vn-20261223-02` (`Còn hôm nay`), `vn-20261222-12` (`Mặt khác`), `vn-20261221-02` (`Ở chiều bán ròng`), `vn-20261221-06` (`Với phần còn lại của thị trường`), `vn-20261219-02` (`Cùng với đó`), `vn-20261218-03` (`Rõ ràng đây là`), `vn-20261217-06` (`Có điều`).
3. **Thiếu chủ thể tường minh / đại từ mơ hồ (`7` ca):**
   - `vn-20261222-03` (`Chúng tôi` không rõ công ty chứng khoán), `vn-20261221-01` (`Chỉ số` không nêu tên VN-Index), `vn-20261221-07` (`ông Sơn` thiếu chức danh & `hướng đi dài hạn khác`), `vn-20261222-02` và `vn-20261218-01` (đoạn gốc nói về khối tự doanh nhưng câu trích thiếu chủ thể), `vn-20261218-04` (`cũng đứng ngoài` thiếu mã DCL), `vn-20261217-05` (`Mức độ thiếu hụt` chung chung).

### `bartpho_cached` rớt `main_idea_ok` (`21/50` ca rớt)

Ngược lại, `bartpho_cached` giữ `subject_ok` tốt (`40/50 = 80.0%`) nhờ thường chọn câu có tên chỉ số/chủ thể rõ, nhưng lại mất điểm nặng ở `main_idea_ok` (`29/50 = 58.0%`):

1. **Lệch trọng tâm sang biến động VN-Index / thị trường chung thay vì sự kiện chính (`8` ca):**
   - Chỉ nêu VN-Index giảm/giao dịch mà bỏ mất trọng tâm khối ngoại mua/bán ròng hoặc bỏ mất vế đảo chiều hồi phục/phiên hiện tại: `vn-20261223-01`, `vn-20261221-02`, `vn-20261218-01`, `vn-20261217-02`, `vn-20261222-02`, `vn-20261223-04`, `vn-20261222-08`, `us-20261218-02`.
2. **Chọn chi tiết phụ, câu nền hoặc định nghĩa chung thay vì luận điểm chính (`8` ca):**
   - `vn-20261223-06` (chi tiết phụ HVN), `vn-20261221-03` (cơ cấu danh mục quỹ DCBA), `vn-20261221-07` (giao dịch xuyên trưa), `vn-20261221-08` (định nghĩa VN-Index), `vn-20261219-02` (câu nền hoàn thiện thị trường), `vn-20261217-01` (ví dụ minh họa PNJ/YEG), `vn-20261217-03` (phát biểu phụ về Fed), `vn-20261217-06` (hồi chỉ `Các cổ phiếu này`).
3. **Ngược sắc thái tiêu đề, lạc sang chỉ số khác hoặc câu hỏi tu từ (`5` ca):**
   - `vn-20261222-07` ("xanh vỏ, đỏ lòng" ngược "thủng 1.600 điểm"), `us-20261217-01` (Nvidia hồi 3,4% ngược "mất gần một nửa giá trị vốn hóa"), `us-20261216-01` (chỉ số Mỹ giảm ngược "dòng vốn ETF đổ mạnh"), `vn-20261220-02` (lạc sang HNX-Index tăng), `vn-20261219-03` (câu hỏi phỏng vấn/tu từ).

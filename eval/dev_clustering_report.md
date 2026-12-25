# Dev Clustering Benchmark Report (`eval/dev_55.jsonl`)

**Ngày chạy:** `2026-12-25`  
**Dữ liệu:** `eval/dev_55.jsonl` (`55` bài) + `eval/hard_negatives_dev.jsonl` (`16` cặp)  
**Cấu hình mặc định:** `threshold=0.45`, `typo_char_threshold=0.85`, `multi_ticker_threshold=0.60`, `ticker_window_hours=36.0`, `market_window_hours=18.0`, `duplicate_window_minutes=120.0`, `n_resamples=1000`, `seed=42`.

---

## 1. Thống kê tập dữ liệu Dev & Cảnh báo mẫu mỏng

- **Số bài:** **55**
- **Số sự kiện vàng (`gold_event_id`):** **50** (đa bài `>= 2`: **5**, singleton: **45**)
- **Số cặp positive:** **5** (`1` `same_publisher_duplicate` + `4` `cross_publisher_same_event`)
- **Phân bố Market × Publisher:** `us:VnEconomy = 9`, `us:VnExpress = 1`, `vn:VnEconomy = 35`, `vn:VnExpress = 10`
- **Cảnh báo mẫu mỏng:** `positive_pairs = 5 < 15` — mọi metric chính **bắt buộc đọc kèm `95% bootstrap CI`**; nhóm `us` chỉ có `1` cặp đa bài (`VnEconomy` ↔ `VnExpress`) và nhóm `VnExpress` không có cặp `same_publisher_duplicate`.

---

## 2. Chẩn đoán 3 tầng

### Tầng 1 — Độ phủ gắn mã (`tickers.py` `v2`)
- **Tổng độ phủ:** **8/55 (14.5%)** (tăng từ `5/55 (9.1%)` ở `tickers.py` v1 lên `8/55 (14.5%)` ở v2).
- **Theo thị trường:**
  - `vn`: **4/45 (8.9%)** — gồm `vn:DCL` (`vn-20261218-04`), `vn:VIC` (`vn-20261221-04`), `vn:FPT, vn:MWG, vn:SSI` (`vn-20261222-02`), `vn:FPT, vn:VCB, vn:VNM` (`vn-20261222-09`).
  - `us`: **4/10 (40.0%)** — gồm `us:NVDA` (`us-20261216-02`, `us-20261217-01`, `us-20261219-02`), `us:AMD, us:AVGO, us:INTC` (`us-20261223-01`).
- *(Lưu ý: `quality` là `null` vì `dev_55.jsonl` chưa gán `gold_tickers`.)*

### Tầng 2 — Candidate Blocking Recall
- **Blocking Recall (tổng):** **5/5 (100.0%)**
- Không có cặp positive nào bị rơi ở bước lọc ứng viên (`blocked_by_time_or_ticker = 0`).

### Tầng 3 — Kết quả phân cụm (`complete` vs `average` linkage)

| System | Clusters | B-Cubed P | B-Cubed R | B-Cubed F1 (95% CI) | Pairwise P | Pairwise R | Pairwise F1 (95% CI) |
| --- | ---: | ---: | ---: | --- | ---: | ---: | --- |
| `all_singleton` | 55 | 1.000 | 0.909 | 0.952 [0.922, 0.977] | 0.000 | 0.000 | 0.000 [0.000, 0.000] |
| `exact_match` | 55 | 1.000 | 0.909 | 0.952 [0.922, 0.977] | 0.000 | 0.000 | 0.000 [0.000, 0.000] |
| `lexical (complete)` | 53 | 1.000 | 0.945 | 0.972 [0.947, 0.991] | 1.000 | 0.400 | 0.571 [0.000, 1.000] |
| `lexical (average)` | 53 | 1.000 | 0.945 | 0.972 [0.947, 0.991] | 1.000 | 0.400 | 0.571 [0.000, 1.000] |

> **Giải thích vì sao `complete` và `average` giống hệt nhau:** Ở `threshold=0.45`, chỉ có đúng 2 cặp vượt ngưỡng tạo 2 cụm cỡ `2` (`vn-20261222-05` ↔ `vn-20261222-06`, score `0.8341`; `us-20261218-01` ↔ `us-20261218-02`, score `0.6921`). Không có ứng viên thứ 3 nào đủ điều kiện tạo cụm cỡ `>= 3`, nên tiêu chí `min` (`complete`) và `mean` (`average`) hoàn toàn trùng nhau. Điểm **B-Cubed F1 của `all_singleton` cao (`0.952`)** do `45/55` bài là singleton — Pairwise F1 (`0.000` vs `0.571`) mới phản ánh đúng hiệu quả gom cặp.

---

## 3. Tách lát cắt Positive Pairs (Lexical)

| Slice | TP / Total | Recall | Blocking Recall |
| --- | ---: | ---: | ---: |
| `same_publisher_duplicate` | 1/1 | 100.0% | 1/1 (100.0%) |
| `cross_publisher_same_event` | 1/4 | 25.0% | 4/4 (100.0%) |
| `same_publisher_other` | 0/0 | 0.0% | 0/0 (0.0%) |

---

## 4. Chẩn đoán Cổng Embedding & Phân tích 3 ca False Negative

- **Tỷ lệ `title_vocab_mismatch` trên tổng FN:** **3/3 (100.0%)** — **VƯỢT ngưỡng `>= 30%`** trên Dev (kích hoạt điều kiện xem xét thử nghiệm embedding offline ở bước sau, sau khi đã đánh giá chi phí runtime/cold-start trên GitHub Actions CPU 0 đồng).
- **False Positives:** **0**

| Pair | Cause | Δt | char_3gram | masked_word | score | Titles (A / B) |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `vn-20261221-05` ↔ `vn-20261221-06` | `title_vocab_mismatch` | `0.65h` | `0.3397` | `0.1179` | `0.2066` | VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục / Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm |
| `vn-20261222-07` ↔ `vn-20261222-08` | `title_vocab_mismatch` | `0.19h` | `0.4142` | `0.1543` | `0.2582` | VN-Index lần đầu thủng 1.600 điểm sau 9 tháng / VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp |
| `vn-20261223-02` ↔ `vn-20261223-04` | `title_vocab_mismatch` | `1.21h` | `0.0234` | `0.0000` | `0.0094` | Chứng khoán khớp lệnh thấp nhất một năm rưỡi / VN-Index lại được “vớt” từ đáy 1600 điểm |

**Nhận xét 3 ca FN:** Cả 3 ca đều là cặp tổng kết phiên chiều `VN-Index` khác nguồn (`VnEconomy` ↔ `VnExpress`, Δt từ `0.19h` đến `1.21h`) và đều lọt blocking (`100%`). Do `VnEconomy` và `VnExpress` nhấn mạnh góc giật tít khác nhau (`"thủng 1.600 sau 9 tháng"` vs `"đảo chiều hồi từ đáy 1600"`; `"khớp lệnh thấp nhất một năm rưỡi"` vs `"lại được vớt từ đáy 1600 điểm"`), lexical cosine trên `title` bị kéo xuống rất thấp (`0.0094–0.2582`). Lưu ý không thể chỉ hạ `threshold` vì cặp hard negative `vn-20261222-06` ↔ `vn-20261222-08` (Blog vs chốt phiên) đạt score `0.3509`, cao hơn cả 3 ca FN thật.

---

## 5. Hard Negatives (Đánh giá tách riêng)

- **Lexical False Merge Rate (`complete` & `average`):** **0/16 (0.0%)**, `skipped_pairs = 0`

| Category | False Merges / Total | False Merge Rate |
| --- | ---: | ---: |
| `adjacent_trading_day` | 0/4 | 0.0% |
| `blog_vs_news_same_day` | 0/3 | 0.0% |
| `opposite_direction_flow` | 0/3 | 0.0% |
| `same_series_diff_day` | 0/3 | 0.0% |
| `same_ticker_diff_event` | 0/3 | 0.0% |

---

## 6. File JSON liên quan
- `eval/dev_clustering_complete.json`
- `eval/dev_clustering_average.json`
- `eval/dev_clustering_report.json`

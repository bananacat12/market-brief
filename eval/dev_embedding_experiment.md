# Thí nghiệm Embedding nhẹ offline trên CPU (`eval/dev_55.jsonl`)

**Ngày chạy:** `2026-12-25`  
**Model:** `intfloat/multilingual-e5-small` (`onnx/model.onnx`, `fp32`, prefix `"passage: "`, dim=`384`)  
**Môi trường:** `.venv-eval/` cô lập (`onnxruntime 1.32.0`, providers=`['CPUExecutionProvider']`, không cài PyTorch, không chạm Python hệ thống)  
**Dữ liệu:** `eval/dev_55.jsonl` (**55** bài, **50** sự kiện vàng, **5** cặp positive) + `eval/hard_negatives_dev.jsonl` (**16** cặp đánh giá riêng)  
**Cảnh báo mẫu mỏng:** `positive_pairs = 5 < 15` — mọi metric chính bắt buộc đọc kèm `95% bootstrap CI`; tuyệt đối không coi điểm Dev là bằng chứng cuối cùng trước khi mở Hold-out.

## 1. Cấu hình dùng chung (công bằng với `events.py`)

- Chuẩn hóa đầu vào: recompute `tickers.py` `v2` (giống `eval_clustering.py`).
- Candidate blocking: `events.passes_blocking` (`ticker_window_hours=36.0`, `market_window_hours=18.0`).
- Chặn khác ngày: `date_conflict` guard từ `events.pair_similarity`.
- Liên kết & giới hạn thời gian: `complete` linkage, `ticker_max_span_hours=48.0`, `market_max_span_hours=24.0`, `duplicate_window_minutes=120.0`, `typo_char_threshold=0.85`.
- Đầu vào embedding: **chỉ dùng `title` gốc có dấu** với tiền tố chuẩn `"passage: "` (không trộn `summary` để tránh thiên vị VnExpress thiếu tóm tắt).
- Công thức `Hybrid`: `0.5 * lexical_score + 0.5 * embedding_cosine` (giữ `typo_ok` shortcut giống `events.py`). `Embedding-only` dùng thuần `embedding_cosine` (không có `typo_ok` shortcut, không có override `multi_ticker_threshold`).

## 2. Đo tài nguyên CPU & đánh giá khả thi GitHub Actions (`timeout-minutes: 20`, 0 đồng)

| Hạng mục | Số đo thực tế |
| --- | --- |
| Model weights (`onnx/model.onnx`) | **448.48 MB** |
| Tokenizer (`onnx/tokenizer.json`) | **16.29 MB** |
| Tổng kích thước model trên đĩa | **464.77 MB** |
| Kích thước `.venv-eval/Lib/site-packages` | **173.35 MB** (nhẹ hơn nhiều so với PyTorch CPU ~0.8–1.5 GB) |
| Thời gian tải lạnh model (cold download) | **17.449 s** |
| Thời gian nạp model từ đĩa (mean 3 lần) | **2.163 s** (`[1.884, 2.346, 2.257]`) |
| Encode CPU 55 tiêu đề (lần đầu) | **345.99 ms** |
| Encode CPU 55 tiêu đề (ổn định, mean 5 lần) | **327.73 ms** (median `327.55 ms`, ~**5.96 ms/bài**) |
| Ngoại suy encode 200 tiêu đề (CPU local) | **~1192 ms** (~1.19 s) |
| CPU local | `AMD64 Family 25 Model 117 Stepping 2, AuthenticAMD` (`AMD64`, `16` logical cores) |

**Đánh giá tính khả thi với GitHub Actions (`timeout-minutes: 20`, 0 đồng, lịch 30 phút):**
- **Về runtime CPU:** Hoàn toàn **rất khả thi**. Thời gian nạp model (~`2.2s`) + encode 55 bài (`~0.33s`) chỉ mất vài giây — chiếm **< 1%** ngân sách `20 phút`, và thậm chí nhẹ hơn rất nhiều so với tải/chạy BARTpho-LoRA.
- **Về tải & cache:** Model FP32 nặng `464.8 MB` + dependencies `173.3 MB` có thể lưu trong GitHub Actions Cache (giới hạn 10 GB/repo miễn phí) để tránh tải lại mỗi 30 phút. Ngoài ra còn có bản lượng tử hóa INT8 (~`113 MB`) nếu muốn giảm thêm dung lượng cache/RAM, nhưng cần đo kiểm lại độ chính xác.
- **Về rủi ro kỹ thuật:** Nút thắt không nằm ở tốc độ hay chi phí CPU, mà nằm ở **chất lượng phân biệt ranh giới sự kiện** (xem Mục 3–5 bên dưới).

## 3. Bảng so sánh tổng thể (`Lexical` vs `Embedding-only` vs `Hybrid`)

| Hệ thống | Ngưỡng | Cụm | B-Cubed P | B-Cubed R | B-Cubed F1 (95% CI) | Pairwise P | Pairwise R | Pairwise F1 (95% CI) | Same-pub dup | Cross-pub same | HN False Merge |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: |
| `lexical` | `0.45` | 53 | 1.000 | 0.945 | 0.972 [0.947, 0.991] | 1.000 | 0.400 | 0.571 [0.000, 1.000] | 1/1 (100%) | 1/4 (25%) | 0/16 (0.0%) |
| `embedding_only` | `0.89` | 34 | 0.648 | 0.964 | 0.775 [0.718, 0.830] | 0.094 | 0.600 | 0.162 [0.000, 0.333] | 1/1 (100%) | 2/4 (50%) | 3/16 (18.8%) |
| `embedding_only` | `0.91` | 46 | 0.882 | 0.964 | 0.921 [0.879, 0.957] | 0.250 | 0.600 | 0.353 [0.000, 0.632] | 1/1 (100%) | 2/4 (50%) | 0/16 (0.0%) |
| `embedding_only` | `0.93` | 51 | 0.964 | 0.945 | 0.954 [0.918, 0.982] | 0.500 | 0.400 | 0.444 [0.000, 0.800] | 1/1 (100%) | 1/4 (25%) | 0/16 (0.0%) |
| `embedding_only` | `0.95` | 54 | 1.000 | 0.927 | 0.962 [0.937, 0.981] | 1.000 | 0.200 | 0.333 [0.000, 0.800] | 1/1 (100%) | 0/4 (0%) | 0/16 (0.0%) |
| `hybrid` | `0.55` | 42 | 0.791 | 0.945 | 0.861 [0.813, 0.909] | 0.125 | 0.400 | 0.190 [0.000, 0.400] | 1/1 (100%) | 1/4 (25%) | 2/16 (12.5%) |
| `hybrid` | `0.60` | 49 | 0.927 | 0.945 | 0.936 [0.899, 0.968] | 0.333 | 0.400 | 0.364 [0.000, 0.706] | 1/1 (100%) | 1/4 (25%) | 1/16 (6.2%) |
| `hybrid` | `0.65` | 51 | 0.964 | 0.945 | 0.954 [0.922, 0.981] | 0.500 | 0.400 | 0.444 [0.000, 0.800] | 1/1 (100%) | 1/4 (25%) | 0/16 (0.0%) |
| `hybrid` | `0.70` | 53 | 1.000 | 0.945 | 0.972 [0.947, 0.991] | 1.000 | 0.400 | 0.571 [0.000, 1.000] | 1/1 (100%) | 1/4 (25%) | 0/16 (0.0%) |

*(Lưu ý: Do `45/55` bài là singleton, B-Cubed F1 của `all_singleton` vốn đã là `0.952`. Cần nhìn đồng thời **Pairwise P/R/F1** và **Hard Negatives False Merge Rate** để thấy rõ trade-off.)*

## 4. Điểm tương đồng chi tiết: 5 cặp Positive & Top cặp Hard Negatives

### 4.1. Cả 5 cặp Positive (gồm 3 ca FN của `Lexical`)

| Cặp | Slice | Δt | `lex` | `emb_cos` | `hybrid` | Titles (A / B) |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `us-20261218-01` ↔ `us-20261218-02` | `cross_publisher_same_event` | `0.37h` | `0.6921` | `0.9488` | `0.8204` | Chứng khoán Mỹ tăng bùng nổ nhờ cổ phiếu công nghệ được mua mạnh, giá dầu tăng 4% / Giá dầu, chứng khoán Mỹ cùng tăng mạnh |
| `vn-20261222-07` ↔ `vn-20261222-08` | `cross_publisher_same_event` | `0.19h` | `0.2582` | `0.9257` | `0.5920` | VN-Index lần đầu thủng 1.600 điểm sau 9 tháng / VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp |
| `vn-20261221-05` ↔ `vn-20261221-06` | `cross_publisher_same_event` | `0.65h` | `0.2066` | `0.9112` | `0.5589` | VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục / Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm |
| `vn-20261223-02` ↔ `vn-20261223-04` | `cross_publisher_same_event` | `1.21h` | `0.0094` | `0.8953` | `0.4523` | Chứng khoán khớp lệnh thấp nhất một năm rưỡi / VN-Index lại được “vớt” từ đáy 1600 điểm |
| `vn-20261222-05` ↔ `vn-20261222-06` | `same_publisher_duplicate` | `0.0h` | `0.8341` | `0.9916` | `0.9129` | Blog chứng khoán: Có cầu bắt đáy quanh 1600 điểm / Blog chứng khoán: Có cầu bắt đáy quay 1600 điểm |

### 4.2. Top 10 cặp Hard Negatives có `emb_cosine` cao nhất (16 cặp đánh giá riêng)

| Cặp | Category | Blocked? | Δt | `lex` | `emb_cos` | `hybrid` | Titles (A / B) |
| --- | --- | :---: | ---: | ---: | ---: | ---: | --- |
| `us-20261219-01` ↔ `us-20261218-02` | `adjacent_trading_day` | `N` | `25.12h` | `0.8307` | `0.9702` | `0.9004` | Cả chứng khoán Mỹ và giá dầu cùng tăng mạnh tuần này / Giá dầu, chứng khoán Mỹ cùng tăng mạnh |
| `vn-20261221-04` ↔ `vn-20261218-02` | `same_series_diff_day` | `N` | `71.78h` | `0.0243` | `0.9548` | `0.4895` | Blog chứng khoán: Nguy cơ phá đáy / Blog chứng khoán: Lực cản nặng dần |
| `vn-20261218-01` ↔ `vn-20261217-02` | `opposite_direction_flow` | `N` | `22.71h` | `0.4285` | `0.9463` | `0.6874` | Khối ngoại bất ngờ mua ròng 142 tỷ đồng phiên cuối tuần / Khối ngoại tiếp tục xả hàng, bán ròng 744 tỷ |
| `vn-20261222-08` ↔ `vn-20261221-06` | `adjacent_trading_day` | `N` | `24.07h` | `0.3106` | `0.9442` | `0.6274` | VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp / Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm |
| `vn-20261223-04` ↔ `vn-20261222-08` | `adjacent_trading_day` | `N` | `23.99h` | `0.4449` | `0.9417` | `0.6933` | VN-Index lại được “vớt” từ đáy 1600 điểm / VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp |
| `vn-20261222-02` ↔ `vn-20261221-02` | `opposite_direction_flow` | `N` | `25.77h` | `0.4033` | `0.9386` | `0.6710` | Khối ngoại gây ấn tượng khi bất ngờ mua ròng gần 400 tỷ / Khối ngoại vẫn xả hàng đều đặn, bán ròng thêm hơn 700 tỷ đồng phiên nay |
| `vn-20261222-05` ↔ `vn-20261221-04` | `same_series_diff_day` | `N` | `23.92h` | `0.2492` | `0.9290` | `0.5891` | Blog chứng khoán: Có cầu bắt đáy quanh 1600 điểm / Blog chứng khoán: Nguy cơ phá đáy |
| `vn-20261222-05` ↔ `vn-20261222-08` | `blog_vs_news_same_day` | `Y` | `0.82h` | `0.3375` | `0.9287` | `0.6331` | Blog chứng khoán: Có cầu bắt đáy quanh 1600 điểm / VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp |
| `us-20261223-01` ↔ `us-20261222-01` | `adjacent_trading_day` | `N` | `23.52h` | `0.3158` | `0.9266` | `0.6212` | Chứng khoán Mỹ mất điểm vì cổ phiếu chip lại bị xả, giá dầu leo thang mạnh / Chứng khoán Mỹ tăng bốn phiên liên tiếp, giá dầu giữ đà đi lên |
| `vn-20261223-01` ↔ `vn-20261222-02` | `opposite_direction_flow` | `N` | `23.18h` | `0.4522` | `0.9158` | `0.6840` | Khối ngoại quay lại bán ròng / Khối ngoại gây ấn tượng khi bất ngờ mua ròng gần 400 tỷ |

## 5. Phân tích lỗi FP mới phát sinh & FN còn lại

### `embedding_only` @ `0.89` — FP=29, FN=2, HN=3/16
- **[FP]** `vn-20261223-01` ↔ `vn-20261223-04` (`Δt=7.08h`, `lex=0.0592`, `emb=0.8900`, `hyb=0.4746`): *Khối ngoại quay lại bán ròng* / *VN-Index lại được “vớt” từ đáy 1600 điểm*
- **[FP]** `vn-20261223-01` ↔ `vn-20261223-05` (`Δt=10.64h`, `lex=0.1799`, `emb=0.9007`, `hyb=0.5403`): *Khối ngoại quay lại bán ròng* / *Sắc đỏ tiếp tục lan rộng, thanh khoản thấp “giật mình”*
- **[FP]** `vn-20261223-02` ↔ `vn-20261223-03` (`Δt=0.23h`, `lex=0.0140`, `emb=0.9009`, `hyb=0.4575`): *Chứng khoán khớp lệnh thấp nhất một năm rưỡi* / *Blog chứng khoán: Dòng tiền quá yếu*
- **[FP]** `vn-20261223-04` ↔ `vn-20261223-05` (`Δt=3.56h`, `lex=0.0169`, `emb=0.9045`, `hyb=0.4607`): *VN-Index lại được “vớt” từ đáy 1600 điểm* / *Sắc đỏ tiếp tục lan rộng, thanh khoản thấp “giật mình”*
- **[FP]** `vn-20261222-03` ↔ `vn-20261222-05` (`Δt=7.06h`, `lex=0.0516`, `emb=0.8965`, `hyb=0.4740`): *VN-Index phục hồi nhẹ, hướng tới vùng 1635 điểm* / *Blog chứng khoán: Có cầu bắt đáy quanh 1600 điểm*
- **[FP]** `vn-20261222-03` ↔ `vn-20261222-06` (`Δt=7.06h`, `lex=0.0508`, `emb=0.8984`, `hyb=0.4746`): *VN-Index phục hồi nhẹ, hướng tới vùng 1635 điểm* / *Blog chứng khoán: Có cầu bắt đáy quay 1600 điểm*
- **[FP]** `vn-20261222-03` ↔ `vn-20261222-07` (`Δt=7.68h`, `lex=0.1520`, `emb=0.9345`, `hyb=0.5432`): *VN-Index phục hồi nhẹ, hướng tới vùng 1635 điểm* / *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng*
- **[FP]** `vn-20261222-03` ↔ `vn-20261222-08` (`Δt=7.88h`, `lex=0.2207`, `emb=0.9324`, `hyb=0.5765`): *VN-Index phục hồi nhẹ, hướng tới vùng 1635 điểm* / *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp*
- **[FP]** `vn-20261222-03` ↔ `vn-20261222-10` (`Δt=11.32h`, `lex=0.1334`, `emb=0.9335`, `hyb=0.5335`): *VN-Index phục hồi nhẹ, hướng tới vùng 1635 điểm* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261222-05` ↔ `vn-20261222-07` (`Δt=0.62h`, `lex=0.2335`, `emb=0.8996`, `hyb=0.5665`): *Blog chứng khoán: Có cầu bắt đáy quanh 1600 điểm* / *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng*
- **[FP]** `vn-20261222-05` ↔ `vn-20261222-08` (`Δt=0.82h`, `lex=0.3375`, `emb=0.9287`, `hyb=0.6331`): *Blog chứng khoán: Có cầu bắt đáy quanh 1600 điểm* / *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp*
- **[FP]** `vn-20261222-05` ↔ `vn-20261222-10` (`Δt=4.26h`, `lex=0.2388`, `emb=0.9252`, `hyb=0.5820`): *Blog chứng khoán: Có cầu bắt đáy quanh 1600 điểm* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261222-06` ↔ `vn-20261222-07` (`Δt=0.62h`, `lex=0.2315`, `emb=0.9029`, `hyb=0.5672`): *Blog chứng khoán: Có cầu bắt đáy quay 1600 điểm* / *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng*
- **[FP]** `vn-20261222-06` ↔ `vn-20261222-08` (`Δt=0.82h`, `lex=0.3509`, `emb=0.9298`, `hyb=0.6403`): *Blog chứng khoán: Có cầu bắt đáy quay 1600 điểm* / *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp*
- **[FP]** `vn-20261222-06` ↔ `vn-20261222-10` (`Δt=4.26h`, `lex=0.2367`, `emb=0.9277`, `hyb=0.5822`): *Blog chứng khoán: Có cầu bắt đáy quay 1600 điểm* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261222-07` ↔ `vn-20261222-10` (`Δt=3.63h`, `lex=0.2585`, `emb=0.9410`, `hyb=0.5997`): *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261222-08` ↔ `vn-20261222-10` (`Δt=3.44h`, `lex=0.2781`, `emb=0.9473`, `hyb=0.6127`): *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261222-09` ↔ `vn-20261222-11` (`Δt=3.45h`, `lex=0.1977`, `emb=0.8979`, `hyb=0.5478`): *Hơn 1,5 tỷ USD vốn ngoại chuẩn bị "bơm" vào thị trường, cổ phiếu nào sẽ hút tiền mạnh nhất năm 2027?* / *Dự báo 2027: Lợi nhuận doanh nghiệp tăng 13,1%, VN-Index có thể quay lại 1900 điểm trong nửa cuối năm*
- **[FP]** `vn-20261222-12` ↔ `vn-20261221-04` (`Δt=16.26h`, `lex=0.1221`, `emb=0.8911`, `hyb=0.5066`): *Cổ phiếu công nghệ Mỹ đã thực sự thoát hiểm hay chưa?* / *Blog chứng khoán: Nguy cơ phá đáy*
- **[FP]** `vn-20261221-01` ↔ `vn-20261221-06` (`Δt=6.2h`, `lex=0.3174`, `emb=0.9200`, `hyb=0.6187`): *Công ty chứng khoán nhận định gì về đáy 1600 điểm?* / *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm*
- **[FP]** `vn-20261221-05` ↔ `vn-20261221-09` (`Δt=5.08h`, `lex=0.3565`, `emb=0.9265`, `hyb=0.6415`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *VN-Index trước nguy cơ lập kỷ lục buồn: Liệu có 4 tháng giảm liên tiếp lần đầu sau 20 năm?*
- **[FP]** `vn-20261220-01` ↔ `vn-20261219-01` (`Δt=13.95h`, `lex=0.1143`, `emb=0.8938`, `hyb=0.5040`): *Hợp đồng Quyền chọn chỉ số: Bước tiến mới cho thị trường chứng khoán phái sinh Việt Nam* / *5 lưu ý khi canh mua cổ phiếu giữa lúc thị trường rung lắc*
- **[FP]** `vn-20261219-02` ↔ `vn-20261218-01` (`Δt=11.91h`, `lex=0.1343`, `emb=0.8921`, `hyb=0.5132`): *Phó Chủ tịch Ủy ban Chứng khoán: Dự báo năm 2027 nhiều thách thức thu hút vốn ngoại* / *Khối ngoại bất ngờ mua ròng 142 tỷ đồng phiên cuối tuần*
- **[FP]** `vn-20261218-02` ↔ `vn-20261218-03` (`Δt=0.83h`, `lex=0.3859`, `emb=0.9045`, `hyb=0.6452`): *Blog chứng khoán: Lực cản nặng dần* / *Thanh khoản sôi động, áp lực chốt lời vẫn đè nặng*
- **[FP]** `vn-20261218-04` ↔ `vn-20261217-01` (`Δt=9.58h`, `lex=0.0942`, `emb=0.9116`, `hyb=0.5029`): *Nhà đầu tư bắt đáy cổ phiếu Dược Cửu Long* / *Mắc kẹt vì trung bình giá cổ phiếu*
- **[FP]** `vn-20261218-05` ↔ `vn-20261217-04` (`Δt=15.97h`, `lex=0.1018`, `emb=0.9285`, `hyb=0.5152`): *VN-Index tiếp tục giảm, vùng hỗ trợ 1630-1640 cần lưu ý* / *Áp lực bán tăng, cổ phiếu nhỏ bị chốt lời, VN-Index mất mốc 1650*
- **[FP]** `vn-20261217-02` ↔ `vn-20261217-06` (`Δt=9.88h`, `lex=0.2565`, `emb=0.8921`, `hyb=0.5743`): *Khối ngoại tiếp tục xả hàng, bán ròng 744 tỷ* / *Dòng tiền tiếp tục “né” cổ phiếu blue-chips*
- **[FP]** `vn-20261217-03` ↔ `vn-20261217-05` (`Δt=4.98h`, `lex=0.3328`, `emb=0.9085`, `hyb=0.6206`): *Áp lực bán của khối ngoại còn kéo dài sang năm 2027 sau khi xả ròng gần 138 nghìn tỷ năm 2026?* / *Sản lượng điện khí ước tính tăng gần 80% trong năm 2027, cổ phiếu nào được gọi tên?*
- **[FP]** `us-20261217-01` ↔ `us-20261216-02` (`Δt=25.95h`, `lex=0.2681`, `emb=0.9076`, `hyb=0.5878`): *Nvidia mất gần một nửa giá trị vốn hóa thị trường chỉ sau hơn hai tháng* / *Chứng khoán Mỹ sụt mạnh vì cổ phiếu Nvidia tiếp tục bị xả, giá dầu thô thấp nhất 4 tháng*
- **[FN]** `vn-20261223-02` ↔ `vn-20261223-04` (`Δt=1.21h`, `lex=0.0094`, `emb=0.8953`, `hyb=0.4523`): *Chứng khoán khớp lệnh thấp nhất một năm rưỡi* / *VN-Index lại được “vớt” từ đáy 1600 điểm*
- **[FN]** `vn-20261221-05` ↔ `vn-20261221-06` (`Δt=0.65h`, `lex=0.2066`, `emb=0.9112`, `hyb=0.5589`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm*

### `embedding_only` @ `0.91` — FP=9, FN=2, HN=0/16
- **[FP]** `vn-20261222-03` ↔ `vn-20261222-07` (`Δt=7.68h`, `lex=0.1520`, `emb=0.9345`, `hyb=0.5432`): *VN-Index phục hồi nhẹ, hướng tới vùng 1635 điểm* / *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng*
- **[FP]** `vn-20261222-03` ↔ `vn-20261222-08` (`Δt=7.88h`, `lex=0.2207`, `emb=0.9324`, `hyb=0.5765`): *VN-Index phục hồi nhẹ, hướng tới vùng 1635 điểm* / *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp*
- **[FP]** `vn-20261222-03` ↔ `vn-20261222-10` (`Δt=11.32h`, `lex=0.1334`, `emb=0.9335`, `hyb=0.5335`): *VN-Index phục hồi nhẹ, hướng tới vùng 1635 điểm* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261222-07` ↔ `vn-20261222-10` (`Δt=3.63h`, `lex=0.2585`, `emb=0.9410`, `hyb=0.5997`): *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261222-08` ↔ `vn-20261222-10` (`Δt=3.44h`, `lex=0.2781`, `emb=0.9473`, `hyb=0.6127`): *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261221-01` ↔ `vn-20261221-06` (`Δt=6.2h`, `lex=0.3174`, `emb=0.9200`, `hyb=0.6187`): *Công ty chứng khoán nhận định gì về đáy 1600 điểm?* / *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm*
- **[FP]** `vn-20261221-05` ↔ `vn-20261221-09` (`Δt=5.08h`, `lex=0.3565`, `emb=0.9265`, `hyb=0.6415`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *VN-Index trước nguy cơ lập kỷ lục buồn: Liệu có 4 tháng giảm liên tiếp lần đầu sau 20 năm?*
- **[FP]** `vn-20261218-04` ↔ `vn-20261217-01` (`Δt=9.58h`, `lex=0.0942`, `emb=0.9116`, `hyb=0.5029`): *Nhà đầu tư bắt đáy cổ phiếu Dược Cửu Long* / *Mắc kẹt vì trung bình giá cổ phiếu*
- **[FP]** `vn-20261218-05` ↔ `vn-20261217-04` (`Δt=15.97h`, `lex=0.1018`, `emb=0.9285`, `hyb=0.5152`): *VN-Index tiếp tục giảm, vùng hỗ trợ 1630-1640 cần lưu ý* / *Áp lực bán tăng, cổ phiếu nhỏ bị chốt lời, VN-Index mất mốc 1650*
- **[FN]** `vn-20261223-02` ↔ `vn-20261223-04` (`Δt=1.21h`, `lex=0.0094`, `emb=0.8953`, `hyb=0.4523`): *Chứng khoán khớp lệnh thấp nhất một năm rưỡi* / *VN-Index lại được “vớt” từ đáy 1600 điểm*
- **[FN]** `vn-20261221-05` ↔ `vn-20261221-06` (`Δt=0.65h`, `lex=0.2066`, `emb=0.9112`, `hyb=0.5589`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm*

### `embedding_only` @ `0.93` — FP=2, FN=3, HN=0/16
- **[FP]** `vn-20261222-03` ↔ `vn-20261222-07` (`Δt=7.68h`, `lex=0.1520`, `emb=0.9345`, `hyb=0.5432`): *VN-Index phục hồi nhẹ, hướng tới vùng 1635 điểm* / *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng*
- **[FP]** `vn-20261222-08` ↔ `vn-20261222-10` (`Δt=3.44h`, `lex=0.2781`, `emb=0.9473`, `hyb=0.6127`): *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FN]** `vn-20261223-02` ↔ `vn-20261223-04` (`Δt=1.21h`, `lex=0.0094`, `emb=0.8953`, `hyb=0.4523`): *Chứng khoán khớp lệnh thấp nhất một năm rưỡi* / *VN-Index lại được “vớt” từ đáy 1600 điểm*
- **[FN]** `vn-20261222-07` ↔ `vn-20261222-08` (`Δt=0.19h`, `lex=0.2582`, `emb=0.9257`, `hyb=0.5920`): *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng* / *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp*
- **[FN]** `vn-20261221-05` ↔ `vn-20261221-06` (`Δt=0.65h`, `lex=0.2066`, `emb=0.9112`, `hyb=0.5589`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm*

### `embedding_only` @ `0.95` — FP=0, FN=4, HN=0/16
- **[FP]** Không có.
- **[FN]** `vn-20261223-02` ↔ `vn-20261223-04` (`Δt=1.21h`, `lex=0.0094`, `emb=0.8953`, `hyb=0.4523`): *Chứng khoán khớp lệnh thấp nhất một năm rưỡi* / *VN-Index lại được “vớt” từ đáy 1600 điểm*
- **[FN]** `vn-20261222-07` ↔ `vn-20261222-08` (`Δt=0.19h`, `lex=0.2582`, `emb=0.9257`, `hyb=0.5920`): *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng* / *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp*
- **[FN]** `vn-20261221-05` ↔ `vn-20261221-06` (`Δt=0.65h`, `lex=0.2066`, `emb=0.9112`, `hyb=0.5589`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm*
- **[FN]** `us-20261218-01` ↔ `us-20261218-02` (`Δt=0.37h`, `lex=0.6921`, `emb=0.9488`, `hyb=0.8204`): *Chứng khoán Mỹ tăng bùng nổ nhờ cổ phiếu công nghệ được mua mạnh, giá dầu tăng 4%* / *Giá dầu, chứng khoán Mỹ cùng tăng mạnh*

### `hybrid` @ `0.55` — FP=14, FN=3, HN=2/16
- **[FP]** `vn-20261223-02` ↔ `vn-20261223-05` (`Δt=4.77h`, `lex=0.2277`, `emb=0.8959`, `hyb=0.5618`): *Chứng khoán khớp lệnh thấp nhất một năm rưỡi* / *Sắc đỏ tiếp tục lan rộng, thanh khoản thấp “giật mình”*
- **[FP]** `vn-20261222-05` ↔ `vn-20261222-07` (`Δt=0.62h`, `lex=0.2335`, `emb=0.8996`, `hyb=0.5665`): *Blog chứng khoán: Có cầu bắt đáy quanh 1600 điểm* / *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng*
- **[FP]** `vn-20261222-05` ↔ `vn-20261222-10` (`Δt=4.26h`, `lex=0.2388`, `emb=0.9252`, `hyb=0.5820`): *Blog chứng khoán: Có cầu bắt đáy quanh 1600 điểm* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261222-06` ↔ `vn-20261222-07` (`Δt=0.62h`, `lex=0.2315`, `emb=0.9029`, `hyb=0.5672`): *Blog chứng khoán: Có cầu bắt đáy quay 1600 điểm* / *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng*
- **[FP]** `vn-20261222-06` ↔ `vn-20261222-10` (`Δt=4.26h`, `lex=0.2367`, `emb=0.9277`, `hyb=0.5822`): *Blog chứng khoán: Có cầu bắt đáy quay 1600 điểm* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261222-07` ↔ `vn-20261222-10` (`Δt=3.63h`, `lex=0.2585`, `emb=0.9410`, `hyb=0.5997`): *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng* / *Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm*
- **[FP]** `vn-20261222-08` ↔ `vn-20261221-01` (`Δt=17.87h`, `lex=0.3958`, `emb=0.9190`, `hyb=0.6574`): *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp* / *Công ty chứng khoán nhận định gì về đáy 1600 điểm?*
- **[FP]** `vn-20261222-09` ↔ `vn-20261221-02` (`Δt=16.29h`, `lex=0.2384`, `emb=0.8886`, `hyb=0.5635`): *Hơn 1,5 tỷ USD vốn ngoại chuẩn bị "bơm" vào thị trường, cổ phiếu nào sẽ hút tiền mạnh nhất năm 2027?* / *Khối ngoại vẫn xả hàng đều đặn, bán ròng thêm hơn 700 tỷ đồng phiên nay*
- **[FP]** `vn-20261221-05` ↔ `vn-20261221-09` (`Δt=5.08h`, `lex=0.3565`, `emb=0.9265`, `hyb=0.6415`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *VN-Index trước nguy cơ lập kỷ lục buồn: Liệu có 4 tháng giảm liên tiếp lần đầu sau 20 năm?*
- **[FP]** `vn-20261221-06` ↔ `vn-20261221-08` (`Δt=3.42h`, `lex=0.2382`, `emb=0.8965`, `hyb=0.5674`): *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm* / *Gộp cổ phiếu về HoSE có giúp VN-Index tăng điểm mạnh?*
- **[FP]** `vn-20261218-01` ↔ `vn-20261218-04` (`Δt=5.05h`, `lex=0.2187`, `emb=0.8827`, `hyb=0.5507`): *Khối ngoại bất ngờ mua ròng 142 tỷ đồng phiên cuối tuần* / *Nhà đầu tư bắt đáy cổ phiếu Dược Cửu Long*
- **[FP]** `vn-20261218-02` ↔ `vn-20261218-03` (`Δt=0.83h`, `lex=0.3859`, `emb=0.9045`, `hyb=0.6452`): *Blog chứng khoán: Lực cản nặng dần* / *Thanh khoản sôi động, áp lực chốt lời vẫn đè nặng*
- **[FP]** `vn-20261217-02` ↔ `vn-20261217-03` (`Δt=2.35h`, `lex=0.4199`, `emb=0.9071`, `hyb=0.6635`): *Khối ngoại tiếp tục xả hàng, bán ròng 744 tỷ* / *Áp lực bán của khối ngoại còn kéo dài sang năm 2027 sau khi xả ròng gần 138 nghìn tỷ năm 2026?*
- **[FP]** `us-20261217-01` ↔ `us-20261216-02` (`Δt=25.95h`, `lex=0.2681`, `emb=0.9076`, `hyb=0.5878`): *Nvidia mất gần một nửa giá trị vốn hóa thị trường chỉ sau hơn hai tháng* / *Chứng khoán Mỹ sụt mạnh vì cổ phiếu Nvidia tiếp tục bị xả, giá dầu thô thấp nhất 4 tháng*
- **[FN]** `vn-20261223-02` ↔ `vn-20261223-04` (`Δt=1.21h`, `lex=0.0094`, `emb=0.8953`, `hyb=0.4523`): *Chứng khoán khớp lệnh thấp nhất một năm rưỡi* / *VN-Index lại được “vớt” từ đáy 1600 điểm*
- **[FN]** `vn-20261222-07` ↔ `vn-20261222-08` (`Δt=0.19h`, `lex=0.2582`, `emb=0.9257`, `hyb=0.5920`): *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng* / *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp*
- **[FN]** `vn-20261221-05` ↔ `vn-20261221-06` (`Δt=0.65h`, `lex=0.2066`, `emb=0.9112`, `hyb=0.5589`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm*

### `hybrid` @ `0.60` — FP=4, FN=3, HN=1/16
- **[FP]** `vn-20261222-08` ↔ `vn-20261221-01` (`Δt=17.87h`, `lex=0.3958`, `emb=0.9190`, `hyb=0.6574`): *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp* / *Công ty chứng khoán nhận định gì về đáy 1600 điểm?*
- **[FP]** `vn-20261221-05` ↔ `vn-20261221-09` (`Δt=5.08h`, `lex=0.3565`, `emb=0.9265`, `hyb=0.6415`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *VN-Index trước nguy cơ lập kỷ lục buồn: Liệu có 4 tháng giảm liên tiếp lần đầu sau 20 năm?*
- **[FP]** `vn-20261218-02` ↔ `vn-20261218-03` (`Δt=0.83h`, `lex=0.3859`, `emb=0.9045`, `hyb=0.6452`): *Blog chứng khoán: Lực cản nặng dần* / *Thanh khoản sôi động, áp lực chốt lời vẫn đè nặng*
- **[FP]** `vn-20261217-02` ↔ `vn-20261217-03` (`Δt=2.35h`, `lex=0.4199`, `emb=0.9071`, `hyb=0.6635`): *Khối ngoại tiếp tục xả hàng, bán ròng 744 tỷ* / *Áp lực bán của khối ngoại còn kéo dài sang năm 2027 sau khi xả ròng gần 138 nghìn tỷ năm 2026?*
- **[FN]** `vn-20261223-02` ↔ `vn-20261223-04` (`Δt=1.21h`, `lex=0.0094`, `emb=0.8953`, `hyb=0.4523`): *Chứng khoán khớp lệnh thấp nhất một năm rưỡi* / *VN-Index lại được “vớt” từ đáy 1600 điểm*
- **[FN]** `vn-20261222-07` ↔ `vn-20261222-08` (`Δt=0.19h`, `lex=0.2582`, `emb=0.9257`, `hyb=0.5920`): *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng* / *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp*
- **[FN]** `vn-20261221-05` ↔ `vn-20261221-06` (`Δt=0.65h`, `lex=0.2066`, `emb=0.9112`, `hyb=0.5589`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm*

### `hybrid` @ `0.65` — FP=2, FN=3, HN=0/16
- **[FP]** `vn-20261222-08` ↔ `vn-20261221-01` (`Δt=17.87h`, `lex=0.3958`, `emb=0.9190`, `hyb=0.6574`): *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp* / *Công ty chứng khoán nhận định gì về đáy 1600 điểm?*
- **[FP]** `vn-20261217-02` ↔ `vn-20261217-03` (`Δt=2.35h`, `lex=0.4199`, `emb=0.9071`, `hyb=0.6635`): *Khối ngoại tiếp tục xả hàng, bán ròng 744 tỷ* / *Áp lực bán của khối ngoại còn kéo dài sang năm 2027 sau khi xả ròng gần 138 nghìn tỷ năm 2026?*
- **[FN]** `vn-20261223-02` ↔ `vn-20261223-04` (`Δt=1.21h`, `lex=0.0094`, `emb=0.8953`, `hyb=0.4523`): *Chứng khoán khớp lệnh thấp nhất một năm rưỡi* / *VN-Index lại được “vớt” từ đáy 1600 điểm*
- **[FN]** `vn-20261222-07` ↔ `vn-20261222-08` (`Δt=0.19h`, `lex=0.2582`, `emb=0.9257`, `hyb=0.5920`): *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng* / *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp*
- **[FN]** `vn-20261221-05` ↔ `vn-20261221-06` (`Δt=0.65h`, `lex=0.2066`, `emb=0.9112`, `hyb=0.5589`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm*

### `hybrid` @ `0.70` — FP=0, FN=3, HN=0/16
- **[FP]** Không có.
- **[FN]** `vn-20261223-02` ↔ `vn-20261223-04` (`Δt=1.21h`, `lex=0.0094`, `emb=0.8953`, `hyb=0.4523`): *Chứng khoán khớp lệnh thấp nhất một năm rưỡi* / *VN-Index lại được “vớt” từ đáy 1600 điểm*
- **[FN]** `vn-20261222-07` ↔ `vn-20261222-08` (`Δt=0.19h`, `lex=0.2582`, `emb=0.9257`, `hyb=0.5920`): *VN-Index lần đầu thủng 1.600 điểm sau 9 tháng* / *VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp*
- **[FN]** `vn-20261221-05` ↔ `vn-20261221-06` (`Δt=0.65h`, `lex=0.2066`, `emb=0.9112`, `hyb=0.5589`): *VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục* / *Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm*

## 6. Tóm tắt định lượng & nhận định kỹ thuật

- **Baseline `lexical` @ `0.45`:** Pairwise P=`1.000`, R=`0.400`, F1=`0.571`, FP=`0`, HN=`0/16`.
- **Cấu hình embedding/hybrid có FP=0 và HN=0 tốt nhất trên Dev:** `hybrid` @ `0.70` → Pairwise P=`1.000`, R=`0.400`, F1=`0.571` [0.000, 1.000], Cross-pub=`1/4 (25%)`.
- **Lưu ý chống overfitting:** `dev_55.jsonl` chỉ có `5` cặp positive (`3` ca FN do paraphrase tiêu đề `VN-Index`). Mọi kết luận giữ/bỏ embedding **chưa được phép chốt cho production** trước khi xác nhận trên tập Hold-out độc lập (embargo >= 48h).

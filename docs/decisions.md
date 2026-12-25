# Architecture Decision Records (ADRs) — Market Brief

Tài liệu ghi nhận các quyết định kiến trúc cốt lõi của dự án **Market Brief** theo chuẩn Mid-level AI Engineer, gắn chặt với bằng chứng định lượng trên tập Dev đóng băng (`dev-20261225`, 55 bài) và ràng buộc vận hành **0 đồng** (GitHub Actions CPU + GitHub Pages tĩnh, không yêu cầu API key từ người dùng).

> **Lưu ý kỷ luật đánh giá:** Tập `dev-20261225` chỉ có `55` bài (`5` cặp positive cho gom sự kiện). Mọi quyết định sản xuất có rủi ro overfit đều giữ trạng thái chờ kiểm chứng trên tập **Hold-out** độc lập (embargo `>= 48h`), kèm **human spot-check** và **20% `intra-annotator κ`**.

---

## ADR-001 — Extractive Reranker + Fail-Closed Gate vs Generative LLM

- **Trạng thái:** `Accepted` *(kiến trúc tổng thể production; backend chọn câu cụ thể do ADR-003 quyết định sau Hold-out)*
- **Ngày:** `2026-12-25`

### Bối cảnh
- Market Brief tổng hợp tin chứng khoán Việt Nam và Hoa Kỳ trên hạ tầng **0 đồng** (GitHub Actions CPU, trang tĩnh GitHub Pages, không đăng nhập/không nhập API key).
- Bản tin tài chính có **dung sai bằng 0** đối với ảo giác số liệu (điểm số VN-Index, phần trăm tăng/giảm, giá trị mua/bán ròng tỷ đồng/USD, hoặc gán nhầm mã cổ phiếu).
- Nếu dùng LLM sinh tự do (generative summarization), rủi ro bịa/biến dạng số liệu, lệch chủ thể, hoặc tốn chi phí API/GPU liên tục là không chấp nhận được đối với sản phẩm miễn phí.

### Quyết định
Áp dụng kiến trúc **trích xuất có kiểm chứng (extractive sentence selection/reranking) + cổng chặn an toàn fail-closed (`source_match`)**:
1. Giới hạn không gian đầu ra vào đúng các câu hoàn chỉnh nguyên văn trong bài gốc (`evidence` cắt ở `1024` token, tối đa `MAX_SENTENCE_CANDIDATES = 12` ứng viên, độ dài `8..25` từ theo `MAX_EXCERPT_WORDS`).
2. Mọi câu có chứa khẳng định số liệu (`NUMERIC`) bắt buộc khớp nguyên văn `sentence_key` với câu gốc, không mở đầu bằng hồi chỉ (`ANAPHORA`) và phải chứa chủ thể tường minh (`MARKET_SUBJECT`).
3. **Fail-closed:** nếu không có câu nào vượt cổng kiểm chứng (hoặc lỗi tải nguồn/model), hệ thống hiển thị chỉ tiêu đề (`summary: null`), tuyệt đối không ép sinh câu không an toàn.
4. Định kỳ kiểm chứng lại câu đã xuất bản mỗi `6 giờ` (`RECHECK_INTERVAL`) so với nội dung bài gốc.

### Bằng chứng định lượng (`eval/dev_summarization_scored.md`, Dev 55)
- Nhờ khóa không gian đầu ra vào câu gốc và kiểm chứng nguyên văn, tỷ lệ **`numbers_ok`** đạt mức rất cao trên cả 4 phương pháp (0 ca bịa số liệu):
  - `lead1_raw`: **`10/10 (100.0%)`**
  - `title_overlap_candidate`: **`52/52 (100.0%)`**
  - `first_valid_candidate`: **`50/52 (96.2%)`**
  - `bartpho_cached`: **`48/50 (96.0%)`**

### Phương án thay thế & Đánh đổi
- **Generative LLM (API thương mại hoặc model tự host):** Diễn đạt mượt và tổng hợp được đa đoạn, nhưng phát sinh chi phí/key, độ trễ cao, khó kiểm toán số liệu tự động và tiềm ẩn rủi ro hallucination nghiêm trọng trong miền tài chính.
- **Đánh đổi chấp nhận:** Không tổng hợp được thông tin trải dài qua nhiều đoạn văn; `Fallback Rate` cao hơn khi bài gốc không có một câu đơn lẻ đủ rõ chủ thể và ý chính.

### Hệ quả & Điều kiện xem xét lại
- Đảm bảo an toàn số liệu, khả năng tái lập và chi phí 0 đồng.
- Chỉ xem xét lại hướng generative nếu có ngân sách/hạ tầng riêng và pipeline kiểm chứng số liệu + thực thể tự động đạt độ chính xác tương đương trên tập Hold-out đủ lớn.

---

## ADR-002 — Lexical + Complete-Linkage vs Off-the-Shelf Bi-Encoder Embedding (`multilingual-e5-small` ONNX)

- **Trạng thái:** `Accepted` *(giữ lexical-only; chưa đưa embedding vào production, chờ xác nhận Hold-out trước khi mở GĐ3)*
- **Ngày:** `2026-12-25`

### Bối cảnh
- Trên tập Dev (`eval/dev_clustering_report.md`: `55` bài, `50` sự kiện vàng, `5` cặp positive gồm `1` `same_publisher_duplicate` + `4` `cross_publisher_same_event`, và `16` cặp Hard Negatives đánh giá riêng), baseline lexical `events.py` (`complete` linkage, `threshold=0.45`) đạt:
  - Blocking Recall: **`5/5 (100.0%)`**
  - B-Cubed F1: **`0.972 [0.947, 0.991]`** *(lưu ý `all_singleton` cũng đạt `0.952` do `45/55` bài là singleton)*
  - Pairwise: **P = `1.000`**, **R = `0.400`**, **F1 = `0.571 [0.000, 1.000]`**, **FP = `0`**, **HN False Merge = `0/16 (0.0%)`**.
- Cả `3/3 (100.0%)` ca FN đều thuộc nhóm `title_vocab_mismatch` (vượt cổng `>= 30%` trên Dev), nên đã kích hoạt thí nghiệm offline với bi-encoder nhẹ `intfloat/multilingual-e5-small` (`onnx/model.onnx`, `fp32`, dim=`384`, prefix `"passage: "`) trong môi trường cô lập `.venv-eval/` (`onnxruntime 1.32.0` CPU, không cài PyTorch).

### Quyết định
**Không đưa** model embedding off-the-shelf (`464.77 MB` ≈ `465 MB` trọng số + tokenizer, kèm `173.35 MB` phụ thuộc `.venv-eval`) vào pipeline production. Tiếp tục giữ baseline **Lexical + Complete-Linkage** (`events.py`) cho bước đóng băng trước Hold-out.

### Bằng chứng định lượng (`eval/dev_embedding_experiment.md`)
1. **CPU runtime KHÔNG phải nút thắt:**
   - Tải lạnh model: `17.449 s`; nạp từ đĩa (mean 3 lần): `2.163 s`.
   - Encode CPU 55 tiêu đề ổn định: **`327.73 ms`** (median `327.55 ms`, `~5.96 ms/bài`; ngoại suy 200 tiêu đề `~1.19 s`), chiếm **`< 1%`** ngân sách `20 phút` của GitHub Actions.
2. **Nút thắt nằm ở phân phối cosine bị co hẹp `[0.88, 0.97]` gây nhầm ranh giới sự kiện:**
   - Ngược chiều dòng vốn khối ngoại (`opposite_direction_flow`): **`0.9463`** (*"Khối ngoại bất ngờ mua ròng 142 tỷ đồng phiên cuối tuần"* vs *"Khối ngoại tiếp tục xả hàng, bán ròng 744 tỷ"*).
   - Phiên sáng/trong phiên vs chốt phiên (`vn-20261222-08` vs `vn-20261222-10`): **`0.9473`** (*"VN-Index đảo chiều hồi từ đáy 1600 điểm..."* vs *"Cổ phiếu trụ ép VN-Index rơi sát mốc 1600 điểm"*).
   - Blog vs tin tức cùng ngày (`blog_vs_news_same_day`): **`0.9298`** (`quay 1600` vs `VN-Index đảo chiều hồi...`) / **`0.9287`** (`quanh 1600`).
   - Hai phiên giao dịch liền kề (`adjacent_trading_day`): **`0.9702`** (`us-20261219-01` vs `us-20261218-02`).
3. **Không có cấu hình zero-FP/zero-HN nào vượt `Lexical @ 0.45`:**

| Hệ thống | Ngưỡng | Pairwise P | Pairwise R | Pairwise F1 (95% CI) | FP | Cross-pub same | HN False Merge |
| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| `lexical` | `0.45` | `1.000` | `0.400` | `0.571 [0.000, 1.000]` | `0` | `1/4 (25%)` | `0/16 (0.0%)` |
| `embedding_only` | `0.91` | `0.250` | `0.600` | `0.353 [0.000, 0.632]` | `9` | `2/4 (50%)` | `0/16 (0.0%)` |
| `embedding_only` | `0.93` | `0.500` | `0.400` | `0.444 [0.000, 0.800]` | `2` | `1/4 (25%)` | `0/16 (0.0%)` |
| `embedding_only` | `0.95` | `1.000` | `0.200` | `0.333 [0.000, 0.800]` | `0` | `0/4 (0%)` | `0/16 (0.0%)` |
| `hybrid` (`0.5/0.5`) | `0.70` | `1.000` | `0.400` | `0.571 [0.000, 1.000]` | `0` | `1/4 (25%)` | `0/16 (0.0%)` |

### Phương án thay thế & Đánh đổi
- **Chấp nhận `embedding_only` ở ngưỡng `0.91` hoặc `hybrid @ 0.65`:** Cứu thêm tối đa `1` cặp cross-pub (`embedding_only @ 0.91`) nhưng kéo theo `9` cặp FP (Precision rơi xuống `0.250`), làm sai lệch cụm sự kiện tài chính nghiêm trọng hơn là tách cụm.
- **Đánh đổi:** Giữ `Lexical @ 0.45` chấp nhận bỏ sót một số cặp paraphrase nặng khác góc giật tít (`Recall = 0.400` trên Dev mỏng), đổi lấy **Precision `1.000`**, `0/16` gộp nhầm hard negatives và chi phí bảo trì gần như bằng 0.

### Hệ quả & Điều kiện xem xét lại
- Không phình kích thước cache/artifact production bởi `~465 MB` embedding model không mang lại lợi ích ròng.
- Chỉ xem xét lại khi có tập dữ liệu có nhãn lớn hơn nhiều để **fine-tune** bi-encoder theo miền chứng khoán Việt Nam (contrastive trên cặp cùng phiên / hard negatives khác phiên & ngược chiều) hoặc thử **cross-encoder reranker** chứng minh vượt `lexical` ở mức `HN False Merge Rate <= 0.05`.

---

## ADR-003 — Cổng "Fix hay Kill BARTpho" & Nút thắt `source_match`

- **Trạng thái:** **`[Chờ xác nhận Hold-out + human spot-check & 20% intra-annotator κ]`** *(Dev đã tỉa micro-overfit và đóng băng; `summarize.py` production giữ nguyên)*
- **Ngày:** `2026-12-25`

### Bối cảnh
- Pipeline hiện dùng `vinai/bartpho-syllable@36eee8b4...` + LoRA adapter giải mã AES-GCM (`model/bartpho.enc`), yêu cầu `HF_TOKEN`, `BARTPHO_BUNDLE_KEY` và cài đặt PyTorch CPU lúc chạy CI.
- Phân tích mã nguồn `summarize.py` (`generate()`) cho thấy encoder chỉ nhận `" ".join(evidence)` mà **không truyền `title`**, nên decoder tối ưu log-prob hoàn toàn mù về trọng tâm tiêu đề.
- Cần đối chứng công bằng BARTpho với các baseline CPU siêu nhẹ (`lead1_raw`, `first_valid_candidate`, `title_overlap_candidate`) để tránh giữ mô hình nặng theo quán tính.

### Bằng chứng định lượng

1. **Vòng chấm mù `blind_sheet_4methods.jsonl` (`164` dòng, `gate_v1` — `eval/dev_summarization_scored.md`):**

| Method | Summarized (`ok`) | Fallback Rate | `main_idea_ok` | `subject_ok` | `numbers_ok` | Pass \| Summarized | E2E Usable Rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `lead1_raw` | `10/55` | `45/55 (81.8%)` | `7/10 (70.0%)` | `9/10 (90.0%)` | `10/10 (100.0%)` | `6/10 (60.0%)` | `6/55 (10.9%)` |
| `first_valid_candidate` | `52/55` | `3/55 (5.5%)` | `34/52 (65.4%)` | `38/52 (73.1%)` | `50/52 (96.2%)` | `26/52 (50.0%)` | **`26/55 (47.3%)`** |
| `title_overlap_candidate` | `52/55` | `3/55 (5.5%)` | **`39/52 (75.0%)`** | `29/52 (55.8%)` | **`52/52 (100.0%)`** | `22/52 (42.3%)` | `22/55 (40.0%)` |
| `bartpho_cached` | `50/55` | `5/55 (9.1%)` | **`29/50 (58.0%)`** | `40/50 (80.0%)` | `48/50 (96.0%)` | `26/50 (52.0%)` | **`26/55 (47.3%)`** |

- **`bartpho_cached` hòa `first_valid_candidate` ở `26/55 = 47.3%` E2E Usable Rate** dù tốn PyTorch + secret + chi phí vận hành cao hơn.
- **`bartpho_cached` có `main_idea_ok` thấp nhất (`58.0%`)**, khớp trực tiếp với nguyên nhân kiến trúc `generate()` không truyền `title` vào encoder (nhiều ca lệch sang biến động chung hoặc ngược sắc thái tiêu đề).
- **`title_overlap_candidate` đạt `main_idea_ok` cao nhất (`75.0%`) và `numbers_ok` tuyệt đối (`100.0%`)**, nhưng tụt E2E do rớt `subject_ok` (`29/52 = 55.8%`, `23/52` ca rớt) vì `gate_v1` còn lọt hồi chỉ và từ nối chuyển ý.

2. **Thí nghiệm offline `gate_v2_clean` trên Dev 55 (`eval/dev_gate_v2_experiment.md`):**
   - Đã **loại bỏ toàn bộ pattern micro-overfit** theo từng bài Dev (`đồng thái`, `động thái của`, `một hướng đi/số ... khác`, `còn hôm nay`, `có điều`, `rõ ràng đây là`, `ở chiều mua/bán ròng`, `với phần còn lại`, `với/trước/sau phiên ... này`, `chỉ số (?!...)`, `nói cách khác`, và toàn bộ `ANAPHORA_MID_V2`).
   - Chỉ giữ các lớp quy tắc ngôn ngữ tiếng Việt tổng quát: chặn câu hỏi (`?`, `"?`, `?”`), mảnh câu chữ thường, ngoặc kép đôi không cân xứng (`“...` thiếu `”` / `...”` thiếu `“` / `"` lẻ; giữ dấu `’` sở hữu cách), nhóm từ nối chuyển ý phổ quát đầu câu, nhóm hồi chỉ tổng quát đầu câu và `\bnhóm(?:\s+[^,.?!;:]{1,25})?\s+này\b`.

| Method | Gate | Fallback Rate | `gate_reject` | Mean / p95 ms | Câu đổi | Regress từ v1 PASS | E2E Known Pass (blind) | Câu mới chờ chấm mù |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `first_valid_candidate` | `gate_v1` | `3/55 (5.5%)` | `2/55 (3.6%)` | `9.12 / 12.66` | — | — | `26/55 (47.3%)` | `0` |
| `first_valid_candidate` | `gate_v2_clean` | `4/55 (7.3%)` | `3/55 (5.5%)` | `17.97 / 27.79` | `6` | **`0`** | **`27/55 (49.1%)`** | `2` |
| `title_overlap_candidate` | `gate_v1` | `3/55 (5.5%)` | `2/55 (3.6%)` | `9.00 / 13.14` | — | — | `22/55 (40.0%)` | `0` |
| `title_overlap_candidate` | `gate_v2_clean` | `4/55 (7.3%)` | `3/55 (5.5%)` | `18.39 / 27.78` | `8` | **`0`** | `24/55 (43.6%)` | `2` |
| `bartpho_cached` *(ref)* | `cache` | `5/55 (9.1%)` | `2/55 (3.6%)` | n/a | — | — | `26/55 (47.3%)` | `0` |

*(Ghi chú: ở `title_overlap_candidate`, ca `vn-20261220-02` bị thay do ngoặc kép mở thiếu đóng `“...` nhưng câu mới cũng đạt `PASS` trên blind sheet nên số regression thực từ v1 PASS là **`0`**.)*

### Quyết định (có điều kiện — chưa kích hoạt trên production)
- **Tạm giữ nguyên `summarize.py` production** trong thời gian khóa Dev.
- Chỉ thực thi một trong hai nhánh sau khi hoàn tất đủ 3 bước kiểm chứng **(a)** chấm mù bổ sung các câu mới của `gate_v2_clean`, **(b)** human spot-check độc lập + chấm lại 20% mẫu đo `intra-annotator κ` (mục tiêu `>= 0.80`), và **(c)** đánh giá trên tập **Hold-out** mới (embargo `>= 48h`):
  - **Nhánh Kill (ưu tiên nếu baseline nhẹ hòa hoặc vượt):** Gỡ PyTorch + BARTpho-LoRA + secret dependency khỏi production, chạy `gate_v2_clean` + selector CPU thuần (~18 ms / bài (~1s cho 55 bài), 0 đồng, loại bỏ rủi ro runtime/cold-start).
  - **Nhánh Fix (chỉ chọn nếu chứng minh lợi ích ròng):** Sửa `generate()` để truyền `title` vào encoder (cùng `gate_v2_clean`) và chạy benchmark Hold-out chứng minh mức tăng E2E vượt rõ cả `first_valid_candidate` lẫn `title_overlap_candidate` đủ bù chi phí PyTorch CPU.

### Phương án thay thế & Đánh đổi
- **Giữ nguyên BARTpho hiện tại không kiểm chứng thêm:** Kéo theo rủi ro vận hành/cold-start và độ phức tạp secret trong khi bằng chứng Dev chưa cho thấy vượt trội so với `first_valid_candidate`.
- **Sửa production `summarize.py` ngay theo kết quả Dev:** Vi phạm kỷ luật chống rò rỉ dữ liệu vì Dev chỉ có 55 bài và các câu mới của `gate_v2_clean` vẫn chưa chấm mù hết.

### Hệ quả & Điều kiện xem xét lại
- Thiết lập rõ nút thắt thực sự nằm ở **`source_match`** (và thiếu `title` trong encoder), thay vì mặc định đổ lỗi cho mô hình.
- Khóa hoàn toàn bộ quy tắc `gate_v2_clean` trước khi thu thập và chấm Hold-out; cập nhật trạng thái ADR-003 từ `[Chờ xác nhận...]` sang `Accepted (Kill)` hoặc `Accepted (Fix)` sau khi có báo cáo Hold-out.

---

## ADR-004 — LKG Per-File Atomic Replace & Anti-Survivorship-Bias Telemetry (0 đồng)

- **Trạng thái:** `Accepted` *(đã triển khai trong `build.py`, `summarize.py`, `ops.py`, `.github/workflows/publish.yml`; kiểm chứng bởi 6 Recovery Drills trong `test_recovery.py`)*
- **Ngày:** `2026-12-25`

### Bối cảnh
- Thư mục `site/` chứa hỗn hợp **file sinh tự động** (`index.html`, `bulletin.json`, `tickers.json`, `health.json`) và **static assets cố định** (`app.js`, `styles.css`, `ticker.html`, `legal-search.js`, `legal-index.json`).
- Trước đây tồn tại 3 rủi ro vận hành lớn:
  1. `build.py` ghi trực tiếp vào `site/` không qua validation gate — lỗi HTML/JSON hoặc build hỏng giữa chừng có thể làm hỏng bản tin đang live hoặc bẩn `summary-cache.json`.
  2. Bước `Install source reader` có `continue-on-error: true`; khi `pip install` lỗi, `fetch_article()` bắt `ImportError` im lặng và ở lượt recheck 6 giờ có thể xóa sạch toàn bộ summary đã verified.
  3. Nếu chỉ đo độ tin cậy từ `site/health.json`, mọi lần build thất bại đều không chạy bước lưu snapshot (`Save snapshot`), tạo ra **thiên vị sống sót (survivorship bias)** khiến Update Success Rate luôn trông như 100%.

### Quyết định
1. **Per-file `os.replace()` + Hard Validation Gate (KHÔNG swap thư mục `site/`):**
   - `build.py` ghi tạm các file sinh tự động (`index.html`, `bulletin.json`, `tickers.json`, `health.json`) cùng filesystem trong `site/`.
   - Chạy `validate_build_outputs()` (kiểm tra cú pháp/schema JSON, HTML không rỗng / còn `{{...}}`, `>= 1` bài hợp lệ, toàn vẹn URL tham chiếu của `events`).
   - Chỉ khi validation **PASS** mới `os.replace()` **từng file** đích (bảo toàn static assets cố định) và **chỉ sau đó** mới ghi `summary-cache.json` bằng `os.replace()`.
2. **Tách `degraded` (soft-warning) khỏi hard-fail:**
   - **Hard-fail (giữ nguyên LKG byte-for-byte):** Cả 3/3 RSS feed lỗi, `0` bài hợp lệ, hoặc staged output lỗi validation.
   - **Soft-warning (`status: "degraded"`, vẫn publish để không đóng băng tin mới):** `< 3/3` feed lỗi, tụt số bài có summary verified, `reader_unavailable`, `credentials_unavailable`, hoặc lỗi runtime inference.
3. **Tách `ImportError` & lỗi mạng tạm thời khỏi xóa summary:**
   - `fetch_article()` **re-raise `ImportError`** để `summarize_articles()` bật `reader_unavailable = True` và **bỏ qua lượt recheck 6 giờ**, giữ nguyên summary đã verified.
   - Phân loại lỗi tải HTML rõ ràng (`classify_fetch_error()`): lỗi mạng tạm thời (`429`, `5xx`, `timeout`, `OSError`) được bảo vệ bởi `RECHECK_GRACE_PERIOD = 24h`, tách hẳn khỏi `404`/`410` và trường hợp tải được bài nhưng nội dung gốc đổi (`source_match` mismatch → xóa `summary = None`).
4. **Telemetry 0 đồng chống survivorship bias:**
   - `site/health.json` (cửa sổ trượt `14 ngày` / tối đa `336` bản dựng) + `$GITHUB_STEP_SUMMARY` chỉ đo **chất lượng của các bản dựng đã publish** (freshness, thời gian từng bước, lỗi RSS/HTML theo publisher, 3 thùng fallback `fetch_error`/`gate_reject`/`runtime_error`, độ phủ ticker) và gắn cờ `survivorship_bias_warning: true`.
   - **Update Success Rate & Build Duration thực** (bao gồm `failure`, `cancelled`, `timed_out`) bắt buộc đo từ **GitHub Actions Workflow Runs API** thông qua `ops.py`.
   - CI `.github/workflows/publish.yml` chạy đầy đủ cả `python -m unittest` lẫn `node --test test_*.js` trên lịch thống nhất `*/30 * * * *`.

### Bằng chứng định lượng & Kiểm chứng
- Đã kiểm chứng tự động bằng **6 Recovery Drills** trong `test_recovery.py`:
  1. `All-feeds-down` → thoát non-zero, giữ nguyên LKG byte-for-byte.
  2. `Single-source-down` → publish `degraded`, giữ bài cũ còn hạn 7 ngày, ghi URL lỗi.
  3. `Recheck network flake vs content changed / 404` → bảo vệ summary trong grace period 24h khi flake, xóa khi nội dung gốc đổi.
  4. `Inference/Secret outage` → bài mới vẫn lên trang dạng tiêu đề, bài cũ giữ nguyên summary.
  5. `Corrupt output gate` → chặn `os.replace()`, không ghi đè `site/*` và không ghi `summary-cache.json`.
  6. `Source reader ImportError` → đánh dấu `degraded`, bỏ qua recheck 6h để không xóa summary đã verified.
- Đính kèm unit test cho `ops.py` kiểm chứng bất biến cộng dồn fallback buckets, rolling window 336 bản dựng, `$GITHUB_STEP_SUMMARY` và CLI tính metric từ Actions Workflow Runs JSON (gồm cả run thất bại).

### Phương án thay thế & Đánh đổi
- **Swap nguyên thư mục `site/`:** Đơn giản về mặt giao dịch nhưng dễ xóa nhầm hoặc lệch phiên bản các static assets cố định (`app.js`, `styles.css`, `ticker.html`, `legal-index.json`).
- **Dùng dịch vụ monitoring/APM trả phí (Datadog/Sentry):** Vượt ràng buộc 0 đồng và không cần thiết với kiến trúc static site chạy định kỳ 30 phút.
- **Đánh đổi:** Phải duy trì đồng thời 2 nguồn telemetry (`site/health.json` + Actions API via `ops.py`); chấp nhận cửa sổ giữ bài cũ 24h khi publisher gặp lỗi mạng tạm thời.

### Hệ quả & Điều kiện xem xét lại
- Loại bỏ hoàn toàn silent data loss từ `ImportError`, ngăn publish artifact hỏng, giữ website hoạt động khi lỗi cục bộ và cung cấp số liệu độ tin cậy trung thực cho `docs/ops-report.md`.
- Chỉ xem xét lại khi số lượng publisher/lưu lượng tăng vượt giới hạn miễn phí của GitHub Actions hoặc chuyển từ static Pages sang backend có cơ sở dữ liệu/lịch chạy riêng.

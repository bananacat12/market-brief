# Ghi chú Buổi 1 — Baseline gom sự kiện offline (GĐ1)

**Ngày thực hiện:** `2026-12-25`  
**Phạm vi:** Mục 4 của `plan-mid-level.md` — chạy hoàn toàn offline, thuần Python stdlib, **không sửa file production**, **không dùng embedding**, **không hardcode theo 20 bài mẫu**.

---

## 1. Xác minh schema & độ phủ mã trên `summary-cache.json` (Bước 1)

Chạy kiểm tra read-only trên toàn bộ **55 bản ghi** của `summary-cache.json`:

1. **Ô nhiễm schema `tickers`:** Đúng **`7/55` bản ghi có key `"tickers"`** (trong đó **`2/55` khác rỗng**, đều là `us:NVDA`).
   - Nguyên nhân trong `build.py` (dòng 195–211): `previous` đọc từ `site/bulletin.json` (vốn đã được gắn trường `tickers`) được nạp vào `cached.setdefault(item["url"], item)` và gộp vào `selected = select_articles(current + previous, now)`. Khi bài rớt khỏi RSS live (`current`), object từ `previous` lọt vào `selected` rồi được `cached.update(...)` ghi ngược `"tickers"` vào `summary-cache.json`.
   - Danh sách 7 bản ghi mang `"tickers"` trong cache:
     - `2026-12-22` (`vn`, `[]`): *Blog chứng khoán: Có cầu bắt đáy quay 1600 điểm*
     - `2026-12-16` (`us`, `['us:NVDA']`): *Chứng khoán Mỹ sụt mạnh vì cổ phiếu Nvidia tiếp tục bị xả, giá dầu thô thấp nhất 4 tháng*
     - `2026-12-16` (`us`, `[]`): *Dòng vốn ETF đổ mạnh vào cổ phiếu Mỹ ngay khi Fed tăng lãi suất*
     - `2026-12-17` (`us`, `[]`): *Dow Jones hồi phục sau chuỗi 5 phiên giảm liên tiếp, giá dầu tăng 3%*
     - `2026-12-17` (`us`, `['us:NVDA']`): *Nvidia mất gần một nửa giá trị vốn hóa thị trường chỉ sau hơn hai tháng*
     - `2026-12-19` (`vn`, `[]`): *Thuế quan không phải yếu tố chi phối xuất khẩu, FDI và chứng khoán Việt Nam*
     - `2026-12-18` (`us`, `[]`): *Giá dầu, chứng khoán Mỹ cùng tăng mạnh*
2. **Độ phủ mã khi chạy lại `tag_article()` từ `tickers.py` + `tickers.json`:** Chỉ gắn được **`5/55` bài**:
   - `vn`: **`1/45`** (`vn:DCL` — *Nhà đầu tư bắt đáy cổ phiếu Dược Cửu Long*)
   - `us`: **`4/10`** (3 bài `us:NVDA`, 1 bài đa mã `us:AMD, us:AVGO, us:INTC`)
3. **2 ca bỏ sót mã rõ rệt trong `summary` (do regex `PREFIX_STOCK_CONTEXT` / `SUFFIX_STOCK_CONTEXT` hẹp):**
   - *Hơn 1,5 tỷ USD vốn ngoại chuẩn bị "bơm" vào thị trường...* (`summary`: `"Các cổ phiếu khác cũng có giá trị giải ngân đáng chú ý gồm VPB, MSN, VNM, VCB và FPT."`) → `tag_article()` trả về `[]`.
   - *Khối ngoại gây ấn tượng khi bất ngờ mua ròng gần 400 tỷ* (`summary`: `"MBB, VPB, FPT, DMX, KLB, MWG và SSI cũng nằm trong nhóm hỗ trợ chỉ số."`) → `tag_article()` trả về `[]`.

---

## 2. Kết quả chạy `events.py` trên `eval/dev_pilot.jsonl` (Bước 4)

- **Tập dữ liệu:** `20` bài đã xem (`16` sự kiện gold = `4` cặp positive + `12` singleton).
- **Blocking Recall:** **`4 / 4 (100,0%)`** (cả 4 cặp cùng sự kiện đều lọt qua `passes_blocking()`).
- **Cấu hình mặc định (không tinh chỉnh ăn gian theo mẫu):** `threshold=0.45`, `typo_char_threshold=0.75`, `ticker_window=36h`, `market_window=18h`, `score = 0.4 * char_3gram_cosine + 0.6 * masked_word_cosine` (chỉ tính trên `title`).

| Hệ thống | Số cụm | TP | FP | FN | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Gold | 16 | 4 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `All-singleton` | 20 | 0 | 0 | 4 | 0.000 | 0.000 | 0.000 |
| `Exact-match` (`build.py`) | 20 | 0 | 0 | 4 | 0.000 | 0.000 | 0.000 |
| **`Lexical baseline` (`events.py`)** | **18** | **2** | **0** | **2** | **1.000** | **0.500** | **0.667** |

Hai cụm gộp đúng (`TP = 2`):
- `evt-vn-20261222-bbcab8b6`: `vn-20261222-03` ↔ `vn-20261222-04` (`source_count=1`, `dup=1`, `Δt=0.00h`, `char=0.8854`, `word=0.8000`, `score=0.8341`).
- `evt-us-20261218-6f081d4a`: `us-20261218-01` ↔ `us-20261218-02` (`source_count=2`, `dup=0`, `Δt=0.37h`, `char=0.6902`, `word=0.6934`, `score=0.6921`).

---

## 3. Phân tích 5 ca lỗi & biên sát ngưỡng

### Ca lỗi thật (False Negatives — 2 cặp)

1. **`vn-20261222-01` ↔ `vn-20261222-02` (VN-Index chiều 22/12 — `title_vocab_mismatch`)**
   - A: *"VN-Index lần đầu thủng 1.600 điểm sau 9 tháng"* (VnExpress)
   - B: *"VN-Index đảo chiều hồi từ đáy 1600 điểm, cổ phiếu chứng khoán dẫn nhịp"* (VnEconomy)
   - Chỉ số: `blocked_ok=True`, `Δt=0.19h`, `char=0.4142`, `word=0.1543`, `score=0.2582`.
   - Nguyên nhân: Không phải thiếu mã hay rớt blocking — dù `1.600` đã chuẩn hóa thành `1600` và `VN-Index` đã bị che (đúng thiết kế entity masking), hai báo nhấn mạnh hai pha khác nhau của cùng phiên chiều (`"thủng 1600 sau 9 tháng"` vs `"đảo chiều hồi từ đáy 1600, chứng khoán dẫn nhịp"`), nên từ vựng nội dung trên `title` ít giao nhau.

2. **`vn-20261221-02` ↔ `vn-20261221-01` (VN-Index phiên 21/12 — `title_vocab_mismatch`)**
   - A: *"VN-Index xuống đáy 9 tháng sau chuỗi giảm liên tục"* (VnExpress)
   - B: *"Áp lực bán tháo tăng vọt, VN-Index tìm về đáy 1600 điểm"* (VnEconomy)
   - Chỉ số: `blocked_ok=True`, `Δt=0.65h`, `char=0.3397`, `word=0.1179`, `score=0.2066`.
   - Nguyên nhân: Lệch góc giật tít (khác từ vựng/paraphrase) — VnExpress nêu mốc thời gian `"đáy 9 tháng"`, VnEconomy nêu mốc điểm `"đáy 1600"` và `"áp lực bán tháo"`.

### Ca biên sát ngưỡng (Hard Negatives / Near-miss cần theo dõi)

3. **`vn-20261222-04` ↔ `vn-20261222-02` (Blog `"quay 1600"` vs VN-Index chiều 22/12 — biên nguy hiểm)**
   - Chỉ số: `blocked_ok=True`, `Δt=0.82h`, `char=0.3701`, `word=0.3381`, `score=0.3509` (tương tự bản `"quanh"` là `0.3375`).
   - Ý nghĩa: Điểm của cặp negative này (`0.3509`) **cao hơn cả hai cặp FN thật** (`0.2582` và `0.2066`). Điều đó chứng minh nếu hạ ngưỡng `threshold` để "ăn" 2 ca FN trên thì sẽ lập tức sinh False Positive gộp nhầm bài bình luận `Blog chứng khoán` vào tin diễn biến phiên.

4. **`vn-20261222-05` ↔ `vn-20261223-02` (Khối ngoại mua ròng 22/12 vs bán ròng 23/12 — dựa vào blocking thời gian)**
   - Chỉ số: `blocked_ok=False`, `Δt=23.18h`, `char=0.5495`, `word=0.3873`, `score=0.4522` (lưu ý `vn-20261222-05` cũng là ca `missing_ticker` trong `summary`: có `FPT, MWG, SSI` nhưng `tag_article()` trả về `[]`).
   - Ý nghĩa: Điểm lexical (`0.4522`) nhỉnh hơn ngưỡng `0.45`, hiện được chặn sạch nhờ `market_window=18h`. Nếu bài xuất hiện cách nhau ngắn hơn (ví dụ nhận định buổi sáng + tổng kết chiều), cần tính tới phân biệt hướng giao dịch (`mua ròng` vs `bán ròng`) và ngày phiên.

5. **`vn-20261222-02` ↔ `vn-20261223-01` (VN-Index 22/12 vs 23/12 — khác phiên giao dịch sát ngưỡng)**
   - Chỉ số: `blocked_ok=False`, `Δt=23.99h`, `char=0.4575`, `word=0.4364`, `score=0.4449`.
   - Ý nghĩa: Hai phiên liên tiếp cùng nhắc `"đáy 1600"` nên `masked_word_cosine` đạt `0.4364` rất sát `0.45`; hiện được tách an toàn bởi `market_window=18h` (`23.99h > 18h`). Cặp `us-20261217-01` ↔ `us-20261219-01` (cùng `us:NVDA`, `Δt=45.88h`, `score=0.0786`) cũng tách rất sạch cả khi kéo vào trong cửa sổ `36h`.

---

## 4. Trả lời 3 câu hỏi tự kiểm tra cuối Buổi 1

1. **Tại sao `summary-cache.json` có đúng `7/55` bản ghi chứa `tickers`, và vì sao baseline chỉ dùng `title` công bằng hơn?**
   - Vì `build.py` gộp `previous` (đọc từ `site/bulletin.json` vốn đã gắn `tickers`) vào `selected` và ghi ngược bằng `cached.update(...)` khi bài rớt khỏi RSS live; bài mới từ RSS không có `tickers` nên chỉ những bài từng đi qua đường `previous → selected → cached` mới bị rò trường này (`7/55`, không phải `0/55` hay `55/55`).
   - Baseline chỉ dùng `title` để tránh thiên vị nguồn: trong dữ liệu hiện tại, VnEconomy có `97,7%` bài có `summary` còn VnExpress chỉ có `9,1%` (`0/5` trên `bulletin.json`); nếu đưa `summary` vào similarity, các cặp VnEconomy–VnEconomy sẽ được lợi giả tạo so với cặp VnEconomy–VnExpress.
2. **Dựa vào số liệu nào để quy kết lỗi tách nhầm thuộc `tag_article()`, `passes_blocking()`, hay khác biệt từ vựng trên `title`?**
   - Tầng 1 (`tag_article()`): so sánh `tickers_recomputed` với thực tế bài (ví dụ `vn-20261222-05` nhắc `FPT, MWG, SSI` trong summary nhưng trả `[]`).
   - Tầng 2 (`passes_blocking()`): kiểm tra cờ `blocked_ok` và `Δt` so với ngưỡng `36h` (chung ticker) / `18h` (cùng thị trường). Trên Dev pilot, Blocking Recall = `4/4 (100%)` nên không có FN nào rớt ở bước này.
   - Tầng 3 (`title_vocab_mismatch`): khi `blocked_ok=True` và không có `date_conflict` nhưng `char_sim`, `word_sim`, `score` đều thấp hơn ngưỡng (ví dụ `0.2582` và `0.2066`), nguyên nhân trực tiếp là khác biệt từ vựng/góc giật tít trên `title`.
3. **Tại sao ghép tham lam theo ngưỡng + `max_time_span` vẫn có thể lỗi bắc cầu (chaining), và Buổi 2 xử lý thế nào?**
   - Ghép tham lam chỉ so bài mới với anchor của cụm (không ép mọi cặp trong cụm đều giống nhau) và phụ thuộc thứ tự duyệt; khi tập bài lớn, hai bài rất khác nhau ở hai đầu vẫn có thể lọt chung cụm nếu cùng hơi giống một bài cầu nối ở giữa (như bài tổng hợp `Blog chứng khoán`) miễn còn nằm trong `max_time_span`. Ở Buổi 2 sẽ chuyển sang **complete-linkage hoặc average-linkage** có ràng buộc đường kính thời gian (`<= 48h` cho doanh nghiệp, `<= 24h` cho chỉ số chung) để khóa lỗi chaining.

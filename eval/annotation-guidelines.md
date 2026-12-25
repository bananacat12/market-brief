# Hướng dẫn gán nhãn đánh giá (GĐ2) — Market Brief

**Phạm vi:** Hướng dẫn chuẩn hóa cho hai bài toán đánh giá offline của GĐ2:
1. **Gom sự kiện (Event Clustering)** trên các bài báo `VnEconomy` và `VnExpress` (`vn` / `us`).
2. **Đánh giá tóm tắt trích xuất (Summarization Rubric)** cho 4 phương pháp đối chứng trên cùng tập bài đóng băng.

**Nguyên tắc bảo vệ bản quyền:** Full-text / `paragraphs` chỉ lưu ở thư mục local bị gitignore (`eval/local/`). Chỉ commit metadata, hash SHA-256, nhãn gán tay và báo cáo tổng hợp lên git.

---

## 1. Mục đích & Phạm vi dữ liệu

- Nguồn hợp lệ: `VnEconomy` (`vneconomy.vn`), `VnExpress` (`vnexpress.net`).
- Thị trường: `vn` (Việt Nam), `us` (Hoa Kỳ).
- Không trộn cặp **Hard Negatives** vào điểm phân cụm tổng thể (đo riêng `False Merge Rate`).
- Mọi bài trong tập tính điểm — **bao gồm bài đứng riêng (singleton)** — đều bắt buộc phải có `gold_event_id`.

---

## 2. Quy tắc độ mịn sự kiện (Event Granularity Rules)

Chốt **TRƯỚC** khi gán nhãn để giảm mơ hồ và nâng độ nhất quán (`intra-annotator κ`).

### 2.1. Ranh giới phiên giao dịch (cứng)
- **Mỗi ngày giao dịch (`T` vs `T+1`) là một ranh giới sự kiện cứng.**
- Diễn biến `VN-Index`, `HNX-Index`, `Dow Jones`, `S&P 500`, `Nasdaq` của ngày `T` và ngày `T+1` luôn là **2 sự kiện khác nhau**, dù cùng xu hướng tăng/giảm quanh cùng mốc điểm (ví dụ `VN-Index` phiên `21/12`, `22/12`, `23/12` mang 3 `gold_event_id` khác nhau).
- Chú ý quy đổi múi giờ khi bài chứng khoán Mỹ xuất bản rạng sáng giờ Việt Nam (`UTC+7`): xác định theo **phiên giao dịch thực tế được tường thuật** trong bài.

### 2.2. Trong cùng một phiên giao dịch
- **Gộp cùng sự kiện (`same_event_cross_source` / cùng phiên):** Hai hoặc nhiều bài cùng tường thuật diễn biến chính hoặc một biến cố intraday cụ thể của cùng phiên đó (ví dụ: `VN-Index` thủng mốc `1.600` điểm chiều `22/12` từ VnEconomy và VnExpress; chứng khoán Mỹ + giá dầu tăng mạnh `18/12`).
- **Mặc định tách riêng:**
  - Bản nhận định/tường thuật riêng **phiên sáng** so với tổng kết **phiên chiều**, trừ khi cả hai cùng tường thuật trực tiếp một biến cố intraday cụ thể giống nhau.
  - Báo cáo **khối ngoại mua/bán ròng cuối ngày** là sự kiện tách chủ đề so với bản tin diễn biến chỉ số chung cùng ngày (và ngược lại, mua ròng ngày `T` luôn tách khỏi bán ròng ngày `T+1`).

### 2.3. Quy tắc riêng cho series `Blog chứng khoán:` (và chuyên mục bình luận định kỳ)
- **Khác ngày = khác sự kiện:** Tuyệt đối **không gộp** các bài `Blog chứng khoán:` khác ngày dù có chung tiền tố series (ví dụ: `"Blog chứng khoán: Nguy cơ phá đáy"` ngày `21/12` và `"Blog chứng khoán: Có cầu bắt đáy quanh 1600 điểm"` ngày `22/12`).
- **Bản đăng trùng / sửa typo cùng phiên:** Hai bản đăng lại hoặc sửa chính tả của **chính bài `Blog chứng khoán:`** trong cùng phiên (ví dụ: `"quanh 1600 điểm"` vs `"quay 1600 điểm"` cùng giờ `2026-12-22T09:20:48+00:00`) → **gộp chung `gold_event_id`**, xếp vào lát cắt **`same_publisher_duplicate`**.
- **Tách khỏi bản tin diễn biến chỉ số thông thường:** Bài bình luận/quan điểm thuộc series `Blog chứng khoán:` **tách riêng** khỏi bản tin tường thuật diễn biến `VN-Index` thông thường cùng ngày (khớp với `eval/dev_pilot.jsonl` và `eval/session1_notes.md`), trừ trường hợp bài hoàn toàn chỉ tường thuật thuần túy đúng một sự kiện cụ thể không mang tính bình luận định kỳ.

### 2.4. Sự kiện doanh nghiệp & mã cổ phiếu
- Cùng doanh nghiệp hoặc cùng `ticker` (`us:NVDA`, `vn:DCL`, ...) **chỉ đủ để mở ứng viên blocking, KHÔNG đủ để gộp**.
- Khác hành động/công bố/chủ đề luôn **tách riêng** (ví dụ: *tăng vốn điều lệ* vs *giao dịch nội bộ* vs *biến động vốn hóa* vs *nghị sĩ Mỹ kê khai nắm giữ cổ phiếu*).

### 2.5. Repost / Typo & Singleton
- **Repost / sửa typo (`same_publisher_duplicate`):** Gộp chung `gold_event_id` với bài gốc. Ghi nhận trong `sample_bucket` để báo cáo tách riêng với `same_event_cross_source`.
- **Singleton (`singleton`):** Bắt buộc gán `gold_event_id` duy nhất cho bài đó — **không được để `null` hoặc bỏ trống**.

---

## 3. Quy ước `gold_event_id`, Schema JSONL & `sample_bucket`

### 3.1. Định dạng `gold_event_id`
```text
evt-{market}-{YYYYMMDD}-{slug}
```
- `{market}`: `vn` hoặc `us`.
- `{YYYYMMDD}`: ngày diễn ra sự kiện/phiên giao dịch (UTC hoặc ngày phiên ghi rõ trong bài).
- `{slug}`: chuỗi ngắn chữ thường ASCII, nối bằng dấu `-`, mô tả chủ thể + hành động chính (ví dụ: `evt-vn-20261222-vnindex-1600`, `evt-vn-20261222-blog-bat-day-1600`, `evt-us-20261218-stocks-oil-rally`).

### 3.2. Schema một dòng JSONL
```json
{
  "article_id": "vn-20261222-01",
  "url": "https://vnexpress.net/vn-index-lan-dau-thung-1-600-diem-sau-9-thang-5158964.html",
  "title": "VN-Index lần đầu thủng 1.600 điểm sau 9 tháng",
  "publisher": "VnExpress",
  "market": "vn",
  "published_at": "2026-12-22T08:43:23+00:00",
  "tickers_in_cache": null,
  "tickers_recomputed": [],
  "gold_event_id": "evt-vn-20261222-vnindex-1600",
  "sample_bucket": "same_event_cross_source",
  "label_note": "Cùng phiên chiều 22/12 VN-Index thủng mốc 1.600 điểm với bài VnEconomy lúc 08:31Z"
}
```

### 3.3. Giá trị `sample_bucket` khuyến nghị
- `same_publisher_duplicate`: bản đăng lại / sửa typo cùng nguồn.
- `same_event_cross_source`: bài cùng sự kiện từ hai nguồn khác nhau (`VnEconomy` ↔ `VnExpress`).
- `same_event_same_source`: hai bài tường thuật khác nhau cùng một sự kiện từ cùng nguồn (không phải typo/repost).
- `hard_negative`: bài gần nhau về thời gian/từ vựng/mã/series nhưng **khác sự kiện** (dùng để theo dõi ranh giới).
- `singleton`: bài sự kiện riêng lẻ chỉ có 1 bài trong snapshot.

---

## 4. Quy tắc tách Dev / Hold-out & Chống rò rỉ (Anti-Leakage)

1. **Tách theo thời gian và nguồn gốc:**
   - **Dev:** Toàn bộ dữ liệu đã xem hoặc đã dùng để thiết kế/tinh chỉnh luật, regex, ngưỡng (gồm `summary-cache.json` / `site/bulletin.json` hiện có và đợt pilot).
   - **Hold-out:** Bài **mới hoàn toàn** thu thập sau thời điểm khóa Dev. Tuyệt đối không tái sử dụng bài đã xem khi chỉnh luật.
2. **Vùng đệm (Embargo) tối thiểu 48 giờ:**
   - Bắt buộc: `min(holdout.published_at) - max(dev.published_at) >= 48 giờ`.
3. **Loại bỏ sự kiện xuyên ranh giới:**
   - Rà soát bài đăng lại, bản sửa tiêu đề và bài follow-up đi qua ranh giới Dev–Hold-out.
   - Nếu một `gold_event_id` (hoặc `url`) xuất hiện ở cả Dev và Hold-out → **loại toàn bộ các bài thuộc sự kiện đó khỏi Hold-out** (dùng `filter_leaky_holdout()` trong `eval/eval_clustering.py`).
   - Báo cáo bắt buộc ghi rõ **số bài và số cụm bị loại**.
   - Kiểm tra tự động phải xác nhận **`0` `event_id` trùng** giữa Dev và Hold-out trước khi chấm điểm chính thức.
4. **Kỷ luật đóng băng:** Chốt luật, `tickers_version`, `dataset_version`, ngưỡng và cấu hình trên Dev trước khi mở điểm Hold-out. Nếu dùng lỗi trên Hold-out để tinh chỉnh, phải thu thập một đợt dữ liệu mới để đánh giá xác nhận.
5. **Cảnh báo mẫu mỏng:** Do lưu lượng thực tế thấp (`~7,2` bài/ngày), khi tổng số cặp positive **`< 15–20` cặp** (mặc định ngưỡng cảnh báo `15` trong `eval/eval_clustering.py`), bắt buộc gắn cảnh báo mẫu mỏng và báo kèm **`95% bootstrap CI`** cho mọi metric chính; nêu rõ giới hạn nếu lát cắt `us` hoặc `VnExpress` thiếu cụm đa bài.

---

## 5. Kiểm tra độ nhất quán nhãn (`intra-annotator κ`)

- Khi chỉ có **1 người** gán nhãn: chọn ngẫu nhiên **20% mẫu**, chờ **3–5 ngày**, **ẩn toàn bộ nhãn cũ** rồi tự chấm lại (cặp cùng/khác sự kiện hoặc rubric 3 tiêu chí).
- Gọi đúng thuật ngữ **`intra-annotator κ`** (Cohen's kappa nội bộ một người) — **không gọi là inter-annotator agreement**.
- Mục tiêu đề xuất: **`κ ≥ 0,80`**. Nếu `< 0,80`, rà lại các quy tắc gây bất đồng ở Mục 2 và cập nhật tài liệu này trước khi mở Hold-out.

---

## 6. Bộ cặp Hard Negatives riêng (`eval/hard_negatives.jsonl`)

Đánh giá hoàn toàn tách riêng bằng `False Merge Rate = false_merges / total_pairs` — **không trộn vào B-Cubed hay Pairwise tổng thể**.

Các nhóm cần phủ:
- `adjacent_trading_day`: 2 phiên giao dịch liền kề (`VN-Index` 22/12 vs 23/12, cùng nhắc mốc `1600`).
- `same_ticker_diff_event`: cùng mã cổ phiếu nhưng khác sự kiện (`us:NVDA` giảm vốn hóa vs nghị sĩ kê khai).
- `same_series_diff_day`: cùng tiền tố `Blog chứng khoán:` nhưng khác ngày.
- `blog_vs_news_same_day`: bài bình luận `Blog chứng khoán:` vs bản tin diễn biến `VN-Index` cùng ngày.
- `opposite_direction_flow`: khối ngoại mua ròng vs bán ròng ở hai phiên gần nhau.

Schema mẫu một dòng trong `eval/hard_negatives.jsonl`:
```json
{"article_a_id": "vn-20261222-02", "article_b_id": "vn-20261223-01", "category": "adjacent_trading_day", "reason": "Khác phiên giao dịch 22/12 vs 23/12 dù cùng nhắc đáy 1600 điểm"}
```
*(Có thể dùng `url_a` / `url_b` thay cho `article_a_id` / `article_b_id`.)*

---

## 7. Rubric chấm tay Tóm tắt (3 tiêu chí nhị phân, chấm mù)

Chấm mù (**ẩn tên phương pháp** — xuất từ `eval/eval_summarization.py --export-blind-sheet`). Mỗi bản tóm tắt chỉ tính **Pass** khi đạt **CẢ 3 tiêu chí**:

1. **`main_idea_ok` (Đúng ý chính):**
   - `true`: Bám sát trọng tâm tiêu đề/bài viết.
   - `false`: Trích câu phụ lạc đề, ngược sắc thái tiêu đề, hoặc là câu hỏi tu từ.
2. **`subject_ok` (Đúng chủ thể):**
   - `true`: Câu tự đứng được, rõ chủ thể/doanh nghiệp/chỉ số.
   - `false`: Chứa hồi chỉ mập mờ đầu câu hoặc ngữ cảnh lệ thuộc (`"Các cổ phiếu này..."`, `"Do đó..."`, `"Thỏa thuận này..."`, `"Thứ nhất..."`).
3. **`numbers_ok` (Đúng số liệu & đơn vị):**
   - `true`: Nếu không có số → `true`; nếu có số → **100% khớp nguyên văn câu nguồn** (verbatim match tự động) **và** giữ đúng chủ thể, đơn vị, bối cảnh thời điểm khi tách khỏi bài.
   - `false`: Sai số, thiếu đơn vị, đổi chủ thể/hướng tăng-giảm, hoặc câu nguồn mơ hồ làm sai nghĩa khi đứng riêng.

```text
Pass = main_idea_ok AND subject_ok AND numbers_ok
```

### 3 chỉ số bắt buộc báo kèm cả `%` lẫn `tử số / mẫu số`
1. **Fallback Rate:** `số bài không có tóm tắt / tổng số bài trong tập chấm`
2. **Rubric Pass | Summarized:** `số bài có tóm tắt đạt rubric / số bài có tóm tắt`
3. **End-to-End Usable Rate:** `số bài có tóm tắt đạt rubric / tổng số bài trong tập chấm`

Mọi báo cáo bắt buộc tách riêng 3 thùng lỗi theo từng nhà xuất bản: **`fetch_error`**, **`gate_reject`**, và **`runtime_error`**.

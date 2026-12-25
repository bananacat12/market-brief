# Offline Experiment: `source_match_v2` (`gate_v2_clean`) trên Dev 55

- Dataset: `dev-20261225` (`55` articles đóng băng từ `eval/dev_manifest.json`)
- Production `summarize.py` SHA-256 (KHÔNG chỉnh sửa): `58317f699ab5ed77f087209f60cfa185299f0e999c7e0b3e89a936daa306cb3b`
- Script thí nghiệm: `eval/exp_gate_v2_dev.py` (offline, chỉ đọc từ `summarize.py` và `eval/eval_summarization.py`).
- Latency `Mean / p95 ms` đo riêng bước lọc ứng viên (`gate`) + chọn câu (`select`) trên `evidence` đã cắt sẵn 1024 token.
- Đối chiếu chất lượng dựa trên bảng chấm mù `eval/local/dev-20261225/blind_sheet_4methods.jsonl`; những câu mới chưa từng xuất hiện trong blind sheet được đánh dấu rõ là **Chưa chấm mù**.

> **Trạng thái đóng băng trước Hold-out:** Đã tỉa bỏ toàn bộ các pattern micro-overfit theo từng bài Dev để chỉ giữ lại các lớp quy tắc ngôn ngữ tiếng Việt tổng quát (`gate_v2_clean`). Bộ quy tắc đã sẵn sàng đóng băng trước khi mở tập Hold-out (vẫn cần chấm mù các câu mới + human spot-check + 20% `intra-annotator κ` và kiểm chứng Hold-out trước khi sửa `summarize.py` production).

## Quy tắc `gate_v2_clean` (tổng quát, đã tỉa micro-overfit)

1. **`complete_v2` & kiểm tra ngoặc kép:**
   - Chặn câu hỏi kết thúc bằng `?`, `"?`, `?”` (`question_sentence`).
   - Chặn mảnh câu bắt đầu bằng chữ thường sau khi bỏ ngoặc mở (`lowercase_fragment`).
   - Chặn câu có ngoặc kép đôi không cân xứng (`unbalanced_quotes`): kiểm tra độ sâu `“`/`”` (bắt cả `“...` thiếu `”` lẫn `...”` thiếu `“`) và số lượng `"` lẻ; **không** chặn dấu nháy đơn `’` (sở hữu cách tiếng Anh).
   - Giữ yêu cầu kết thúc bằng `.`/`!` và không kết thúc bằng `...`.
2. **`ANAPHORA_HEAD_V2_CLEAN`:** Giữ toàn bộ mẫu `gate_v1` và chỉ giữ các lớp ngôn ngữ phổ quát đầu câu:
   - Từ nối chuyển ý phổ quát: `do đó`, `do vậy`, `vì vậy`, `vì thế`, `dù vậy`, `tuy vậy`, `cùng với đó`, `mặt khác`, `ngoài ra`, `bên cạnh đó`, `hơn nữa`, `ngược lại`, `trái lại`, `ở chiều ngược lại`, `thứ nhất`, `thứ hai`, `thứ ba`.
   - Hồi chỉ tổng quát đầu câu: `các cổ phiếu này/khác`, `động thái này`, `dự đoán/ảnh hưởng/xu hướng/diễn biến này`, `chúng tôi`.
3. **`ANAPHORA_GROUP_DEMO_V2_CLEAN`:** Chặn cụm danh từ chỉ định `\bnhóm(?:\s+[^,.?!;:]{1,25})?\s+này\b` (bao quát cả `nhóm này` lẫn `nhóm <X> này`).

### Các pattern micro-overfit theo bài Dev đã loại bỏ

- Đã gỡ bỏ khỏi `gate_v2` bản cũ: `đồng thái`, `động thái của`, `một (?:số|hướng đi) ... khác`, `còn hôm nay`, `có điều`, `rõ ràng đây là`, `ở chiều (?:mua|bán)\s+ròng`, `với phần còn lại`, `(?:với|trước|sau)\s+phiên ... này`, `chỉ số\s+(?!...)`, `nói cách khác`, toàn bộ `ANAPHORA_MID_V2` (`thỏa thuận này`, `chuỗi giảm này`, `chuỗi tăng này`, `ngưỡng này`, `nhóm này`, `điều này` giữa câu).

## Bảng so sánh tổng hợp `gate_v1` vs `gate_v2_clean`

| Method | Gate | Fallback Rate | `gate_reject` | `fetch_error` | Mean / p95 ms | Câu đổi vs v1 | Regress từ v1 PASS | E2E Known Pass (blind) | Câu mới chờ chấm mù |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `first_valid_candidate` | `gate_v1` | 3/55 (5.5%) | 2/55 (3.6%) | 1/55 (1.8%) | 9.12 / 12.66 | — | — | 26/55 (47.3%) | 0 |
| `first_valid_candidate` | `gate_v2_clean` | 4/55 (7.3%) | 3/55 (5.5%) | 1/55 (1.8%) | 17.97 / 27.79 | 6 | 0 | 27/55 (49.1%) | 2 |
| `title_overlap_candidate` | `gate_v1` | 3/55 (5.5%) | 2/55 (3.6%) | 1/55 (1.8%) | 9.00 / 13.14 | — | — | 22/55 (40.0%) | 0 |
| `title_overlap_candidate` | `gate_v2_clean` | 4/55 (7.3%) | 3/55 (5.5%) | 1/55 (1.8%) | 18.39 / 27.78 | 8 | 0 | 24/55 (43.6%) | 2 |
| `bartpho_cached` *(ref)* | `cache` | 5/55 (9.1%) | 2/55 (3.6%) | 3/55 (5.5%) | n/a *(live GPU/CPU cache)* | — | — | 26/55 (47.3%) | 0 |

> **Lưu ý:** Cột `E2E Known Pass (blind)` của `gate_v2_clean` là **cận dưới đã được xác nhận trong blind sheet** (cộng các câu giữ nguyên đạt PASS từ `gate_v1` và các câu đổi mới trùng với câu đã từng đạt PASS trong `blind_sheet_4methods.jsonl`). Các câu mới chưa có trong blind sheet cần chấm mù bổ sung để có E2E chính xác tuyệt đối.

## Phân rã theo nhà xuất bản

| Method | Gate | Publisher | OK | `fetch_error` | `gate_reject` |
| --- | --- | --- | ---: | ---: | ---: |
| `first_valid_candidate` | `gate_v1` | `VnEconomy` | 43/44 (97.7%) | 0/44 (0.0%) | 1/44 (2.3%) |
| `first_valid_candidate` | `gate_v1` | `VnExpress` | 9/11 (81.8%) | 1/11 (9.1%) | 1/11 (9.1%) |
| `first_valid_candidate` | `gate_v2_clean` | `VnEconomy` | 42/44 (95.5%) | 0/44 (0.0%) | 2/44 (4.5%) |
| `first_valid_candidate` | `gate_v2_clean` | `VnExpress` | 9/11 (81.8%) | 1/11 (9.1%) | 1/11 (9.1%) |
| `title_overlap_candidate` | `gate_v1` | `VnEconomy` | 43/44 (97.7%) | 0/44 (0.0%) | 1/44 (2.3%) |
| `title_overlap_candidate` | `gate_v1` | `VnExpress` | 9/11 (81.8%) | 1/11 (9.1%) | 1/11 (9.1%) |
| `title_overlap_candidate` | `gate_v2_clean` | `VnEconomy` | 42/44 (95.5%) | 0/44 (0.0%) | 2/44 (4.5%) |
| `title_overlap_candidate` | `gate_v2_clean` | `VnExpress` | 9/11 (81.8%) | 1/11 (9.1%) | 1/11 (9.1%) |

## Danh sách các câu đã đổi sang câu mới (so với `gate_v1`)

### `first_valid_candidate` (6 bài đổi; 1 bài mới sang `gate_reject`; 0 regression từ v1 PASS)

- Lý do `gate_v2_clean` chặn câu `gate_v1`: `anaphora_group_demo_v2_clean`: 1, `anaphora_head_v2_clean`: 4, `question_sentence`: 1
- Tác động theo blind sheet: giữ nguyên v1 PASS (`26`), đổi từ v1 PASS → v2_clean PASS (`0`), đổi từ v1 FAIL (`6`), câu mới đạt PASS (`1`, gồm `0` PASS→PASS và `1` FAIL→PASS), câu mới FAIL (`2`), chuyển sang `gate_reject` (`1`), chưa chấm mù (`2`).

| Article ID | Lý do chặn v1 | v1 (bị chặn) | v2_clean (câu mới) | Blind v1 → v2_clean |
| --- | --- | --- | --- | --- |
| `vn-20261222-09` | `anaphora_head_v2_clean` | Các cổ phiếu khác cũng có giá trị giải ngân đáng chú ý gồm VPB, MSN, VNM, VCB và FPT. | `None` *(gate_reject)* | FAIL → gate_reject |
| `vn-20261221-05` | `anaphora_head_v2_clean` | Dự đoán này khớp với diễn biến phiên đầu tuần khi VN-Index giao dịch dưới tham chiếu trong phần lớn thời gian. | Chỉ số biến động mạnh hơn trong khoảng nửa tiếng cuối khi đột ngột vọt lên tham chiếu, sau đó lại giảm sâu. | FAIL → Chưa chấm mù |
| `us-20261219-02` | `anaphora_group_demo_v2_clean` | Tổng giá trị cổ phiếu Nvidia mà nhóm 9 nghị sĩ này kê khai nằm trong khoảng từ 1,5 triệu đến 7 triệu USD. | Một số nghị sĩ khác cũng kê khai nắm giữ cổ phiếu Nvidia trị giá hơn 1 triệu USD. | FAIL → FAIL (blind sheet) |
| `vn-20261219-03` | `question_sentence` | Việt Nam cần làm gì để biến thỏa thuận này thành lợi thế lâu dài trong thu hút FDI? | Với Việt Nam, điều này đồng nghĩa lợi thế cạnh tranh dài hạn không nằm ở mức thuế suất cao hay thấp. | FAIL → FAIL (blind sheet) |
| `vn-20261217-03` | `anaphora_head_v2_clean` | Do đó, hiệu ứng tài sản trở thành nguồn áp lực giá quan trọng hơn. | Chênh lệch lãi suất giữa USD và VND cũng là một trong những nguyên nhân khiến khối ngoại bán ròng mạnh trong tháng 11. | FAIL → PASS (blind sheet) |
| `vn-20261217-06` | `anaphora_head_v2_clean` | Dù vậy ảnh hưởng tới điểm số cũng chưa nhiều. | Mặc dù sắc đỏ có phần áp đảo trong nhóm blue-chips nhưng mức độ ảnh hưởng tới điểm số vẫn còn hạn chế. | FAIL → Chưa chấm mù |

### `title_overlap_candidate` (8 bài đổi; 1 bài mới sang `gate_reject`; 0 regression từ v1 PASS)

- Lý do `gate_v2_clean` chặn câu `gate_v1`: `anaphora_group_demo_v2_clean`: 2, `anaphora_head_v2_clean`: 5, `unbalanced_quotes`: 1
- Tác động theo blind sheet: giữ nguyên v1 PASS (`21`), đổi từ v1 PASS → v2_clean PASS (`1`), đổi từ v1 FAIL (`7`), câu mới đạt PASS (`3`, gồm `1` PASS→PASS và `2` FAIL→PASS), câu mới FAIL (`2`), chuyển sang `gate_reject` (`1`), chưa chấm mù (`2`).

| Article ID | Lý do chặn v1 | v1 (bị chặn) | v2_clean (câu mới) | Blind v1 → v2_clean |
| --- | --- | --- | --- | --- |
| `vn-20261222-03` | `anaphora_head_v2_clean` | Chúng tôi đã dự báo VN-Index đã phục hồi trở lại khi thị trường chịu áp lực bán dừng lỗ, giải chấp ngắn hạn. | Kết phiên ngày 22/12, VN-Index tăng 0,93 điểm, đóng cửa tại 1619,59 điểm. | FAIL → PASS (blind sheet) |
| `vn-20261222-09` | `anaphora_head_v2_clean` | Các cổ phiếu khác cũng có giá trị giải ngân đáng chú ý gồm VPB, MSN, VNM, VCB và FPT. | `None` *(gate_reject)* | FAIL → gate_reject |
| `us-20261222-01` | `anaphora_group_demo_v2_clean` | Các tên tuổi lớn trong nhóm này tiếp tục đà tăng, dẫn dắt thị trường chung đi lên trong phiên ngày thứ Hai. | Tuần vừa rồi, cả ba chỉ số đều đã tăng mạnh trở lại và lấy lại trạng thái tăng nếu tính từ đầu năm. | FAIL → Chưa chấm mù |
| `vn-20261222-12` | `anaphora_head_v2_clean` | Mặt khác, lãi suất đang có xu hướng tăng trên toàn cầu và gây sức ép lên giá cổ phiếu. | Theo tờ báo Financial Times, thị trường chứng hoán Mỹ hiện đứng giữa hai luồng tín hiệu trái chiều. | FAIL → PASS (blind sheet) |
| `vn-20261221-08` | `anaphora_group_demo_v2_clean` | Giả định toàn bộ nhóm cổ phiếu này cùng tăng 1%, trong khi các mã còn lại đứng giá, VN-Index chỉ tăng khoảng 0,8 điểm. | VN-Index là chỉ số phản ánh biến động giá các cổ phiếu niêm yết trên HoSE, được tính theo phương pháp vốn hóa thị trường. | FAIL → FAIL (blind sheet) |
| `vn-20261220-02` | `unbalanced_quotes` | “VN-Index giảm 5,3 điểm (−0,3%), đóng cửa tại 1643,3 điểm. | Kết phiên ngày 18/12, VN-Index giảm 5,30 điểm, đóng cửa tại 1643,33 điểm. | PASS → PASS (blind sheet) |
| `vn-20261219-02` | `anaphora_head_v2_clean` | Cùng với đó, hạ tầng đăng ký, lưu ký, bù trừ và thanh toán chứng khoán tiếp tục được hoàn thiện. | Các sản phẩm đầu tư ngày càng đa dạng, hệ thống tổ chức và vận hành thị trường từng bước được hoàn thiện. | FAIL → FAIL (blind sheet) |
| `vn-20261217-04` | `anaphora_head_v2_clean` | Ảnh hưởng này khiến VN-Index giảm 0,54%, xuống mức 1648,63 điểm. | Thống kê rổ VN30 có 21 cổ phiếu đóng cửa thấp hơn giá chốt phiên sáng, chỉ 5 mã có cải thiện. | FAIL → Chưa chấm mù |

## Nhận định đánh giá khả năng vượt `bartpho_cached` (0 đồng / CPU thuần)

- **`first_valid_candidate` + `gate_v2_clean`:**
  - `Fallback Rate`: **3/55 (5.5%)** → **4/55 (7.3%)** (`gate_reject`: `2` → `3`).
  - Cận dưới blind-verified: **26/55 (47.3%)** → **27/55 (49.1%)** (`0` regression từ v1 PASS) — **vượt `bartpho_cached` (26/55 (47.3%))** ở mức `+1` bài (+1.8 điểm %), còn **2** câu mới chờ chấm mù bổ sung.
  - Chi phí CPU: **`17.97 ms`** trung bình (`p95 = 27.79 ms`), **0 đồng**, không phụ thuộc `HF_TOKEN`/`BARTPHO_BUNDLE_KEY`.
- **`title_overlap_candidate` + `gate_v2_clean`:**
  - `Fallback Rate`: **3/55 (5.5%)** → **4/55 (7.3%)** (`gate_reject`: `2` → `3`).
  - Cận dưới blind-verified: **22/55 (40.0%)** → **24/55 (43.6%)** (`0` regression từ v1 PASS) — thấp hơn `bartpho_cached` (26/55 (47.3%)) `-2` bài (-3.6 điểm %), còn **2** câu mới chờ chấm mù bổ sung.
  - Chi phí CPU: **`18.39 ms`** trung bình (`p95 = 27.78 ms`).
- **Lưu ý rủi ro & bước tiếp theo:**
  - Mặc dù đã loại bỏ các pattern micro-overfit theo từng bài Dev để giữ bộ quy tắc `gate_v2_clean` tổng quát, các quy tắc này vẫn được hình thành sau khi khảo sát Dev 55.
  - Trước khi sửa `summarize.py` production: (1) chấm mù bổ sung toàn bộ các câu mới của `gate_v2_clean` (kèm human spot-check + 20% `intra-annotator κ`), (2) đóng băng `gate_v2_clean` và đánh giá kiểm chứng độc lập trên tập **Hold-out** mới (embargo >= 48h), (3) chỉ merge vào `summarize.py` hoặc thực thi nhánh **Kill/Fix BARTpho** sau khi có số liệu Hold-out (xem `docs/decisions.md` — ADR-003).

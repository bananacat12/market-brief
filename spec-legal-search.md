# Spec — Giai đoạn 3: Tra cứu luật chứng khoán Việt Nam (`market-brief`)

**Trạng thái:** Bản nháp Scout chờ Codex review. Chỉ tạo `spec-legal-search.md`; **chưa** implement, commit, push hoặc deploy.  
**Ngày kiểm tra:** `2026-12-20` (ICT)  
**Repo:** `bananacat12/market-brief`  
**Web public:** https://bananacat12.github.io/market-brief/  
**Phạm vi giai đoạn 3:** Bổ sung mục **“Tra cứu luật chứng khoán”** chạy hoàn toàn phía client (JavaScript + chỉ mục JSON tĩnh) trên cùng GitHub Pages, cho phép tra cứu theo từ khóa tiếng Việt (có dấu hoặc không dấu) và theo số `Điều`/`Khoản`. Không cần API key, tài khoản, backend mới hay gọi LLM.  
**Ngoài phạm vi:** Tư vấn hoặc kết luận pháp lý cá nhân hóa, giải quyết tranh chấp, soạn hợp đồng, Luật Kế toán, Luật Thuế TNCN, suy luận/hỏi đáp bằng LLM, tự động cào nguồn pháp luật trong cron 10 phút, và chỉnh sửa luồng bản tin / trợ lý theo mã / cache BARTpho hiện có.

---

## 1. Bối cảnh mã nguồn hiện tại & nguyên tắc cô lập

Đã đọc trực tiếp trong `C:\Users\DELL\OneDrive\Desktop\source_project\market-brief`:

- [template.html](file:///C:/Users/DELL/OneDrive/Desktop/source_project/market-brief/template.html) — gồm `.masthead`, `#assistant-panel` (trợ lý theo mã, giai đoạn 2), `.search-panel` (`#ticker-search-form`, giai đoạn 1), `<noscript>` và `#bulletin-markets`.
- [site/app.js](file:///C:/Users/DELL/OneDrive/Desktop/source_project/market-brief/site/app.js) — vanilla JS, đã có sẵn `foldText`, `el`, `clearNode`, `sanitizeHttpUrl`, `isWordBoundaryAt`, `formatStamp`, `formatStampFull`, export các hàm thuần cho Node test (`test_assistant.js`).
  - **Lưu ý quan trọng:** `OUT_OF_SCOPE_PHRASES` trong `site/app.js` (dòng 474–484) đang chặn các cụm như `"luat chung khoan"`, `"dieu luat"`, `"phap ly"` trong **trợ lý theo mã**. Giai đoạn 3 **giữ nguyên** quy tắc này cho `#assistant-panel`, và tách riêng mục `#legal-search-panel` (trợ lý theo mã chỉ tra tin 7 ngày; mục tra cứu luật chỉ tra văn bản pháp luật).
- [site/styles.css](file:///C:/Users/DELL/OneDrive/Desktop/source_project/market-brief/site/styles.css) — bảng màu `--paper`, `--ink`, `--secondary`, `--green`, `--rule`, `--faded`, breakpoint mobile `650px`.
- [build.py](file:///C:/Users/DELL/OneDrive/Desktop/source_project/market-brief/build.py) — sinh `site/index.html`, `site/bulletin.json`, `site/tickers.json`, cập nhật `summary-cache.json`.
- [.github/workflows/publish.yml](file:///C:/Users/DELL/OneDrive/Desktop/source_project/market-brief/.github/workflows/publish.yml) — cron mỗi 10 phút (`7,17,27,37,47,57 * * * *`), commit `site/index.html`, `site/bulletin.json`, `site/tickers.json`, `summary-cache.json` và deploy toàn bộ thư mục `site/`.

**Ràng buộc giữ nguyên:** Bản tin VN/Mỹ, trợ lý theo mã (`#assistant-panel`), bộ lọc mã (`#ticker-search-form`), lịch quét 10 phút và cơ chế `summary-cache.json` / BARTpho-LoRA hoạt động **không đổi**.

---

## 2. Kiểm kê dữ liệu hiện tại

### 2.1. Văn bản pháp luật local (`sft_dpo\data`)

Nguồn: `C:\Users\DELL\OneDrive\Desktop\University\School\dự án CNTT\NLP\sft_dpo\data`

| File | Dung lượng / Dòng | Encoding | Văn bản xác định từ nội dung file | Ngày ban hành | Cấu trúc thực tế | Phạm vi giai đoạn 3 |
| --- | --- | --- | --- | --- | --- | --- |
| `luat_chung_khoan.doc.txt` | 280,767 B / 1,378 dòng | UTF-8 BOM (`\xef\xbb\xbf`) | **Luật Chứng khoán số 54/2019/QH14** (bản gốc, chưa hợp nhất 56/2024/QH15) | 26/11/2019 | **10 Chương**, **12 Mục**, **135 Điều** (1→135 liên tục, không trùng, không thiếu), **513 dòng Khoản**, **657 dòng Điểm**. Điều 134 ghi hiệu lực từ `01/01/2021`, bãi bỏ `70/2006/QH11` và `62/2010/QH12`. | **Trong phạm vi** (chỉ làm bản gốc 2019; **chưa** cập nhật sửa đổi 2024/2026). |
| `luat_ke_toan.doc.txt` | 101,055 B / 624 dòng | UTF-8 BOM | **Luật Kế toán số 88/2015/QH13** | 20/11/2015 | 74 Điều (1→74). | Ngoài phạm vi. |
| `luat_thue_tncn.doc.txt` | 39,787 B / 267 dòng | UTF-8 BOM | **Luật Thuế thu nhập cá nhân số 109/2025/QH15** | 10/12/2025 | 29 Điều (Điều 29 ghi hiệu lực chung 01/07/2026). | Ngoài phạm vi (lưu ý không nhầm với Luật 04/2007/QH12). |

### 2.2. Notebook `RAG+FineTuning_LLM.ipynb`

Nguồn: `C:\Users\DELL\Downloads\RAG+FineTuning_LLM.ipynb` (33 cell, 398,347 B, sửa lần cuối 18/05/2026).

- **Cell 2 (`clean_and_evaluate_dataset`):** Đọc UTF-8 (`errors='ignore'`), xóa ký tự điều khiển và dùng regex `re.sub(r'[ÐÏà¡±áþÿbjën]', '', text_data)`, sau đó gom ký tự đơn và dồn toàn bộ xuống dòng thành khoảng trắng.
  - **Lỗi nghiêm trọng:** Regex trên **xóa mất chữ cái tiếng Việt bình thường** (`b`, `j`, `e`, `n`, `à`, `á`) và làm mất cấu trúc dòng `Điều/Khoản/Điểm`. **Không tái sử dụng Cell 2.**
- **Cell 3 (`chunk_law_document`):** Chia đoạn theo `re.split(r'\n(?=Điều \d+\.)', content)` và xuất `knowledge_chunks.json` với schema `{source, article, content}`.
  - **Hạn chế:** (1) Không bỏ phần mở đầu (`QUỐC HỘI...`) trước Điều 1 nên sinh chunk `"Khác"`; (2) Không hỗ trợ số Điều có hậu tố chữ cái (ví dụ `Điều 12a.`); (3) Không giữ metadata `Chương`/`Mục`, `Khoản`/`Điểm`; (4) Không có `law_id`, `version_id`, `effective_from`, `effective_to`, `official_url`.
- **Cell 4:** Trộn ngẫu nhiên (`random.seed(42)`), cắt 50 chunk đầu làm test, phần còn lại làm train.
- **Cell 5 (đang comment):** Script gọi DeepSeek API để sinh QA. **Cảnh báo bảo mật:** Có chuỗi API key bị hardcode trong cell comment — **tuyệt đối không chép/commit notebook này vào repo public**, nên thu hồi/xoay key nếu còn dùng.
- **Cell 18 (RAG Python):** Dùng `underthesea`, `bkai-foundation-models/vietnamese-bi-encoder`, `FAISS`, `BM25Retriever`, `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`. Không phù hợp web tĩnh 0 đồng (nặng, cần Python/GPU/thư viện ML). Chỉ tái sử dụng ý tưởng kết hợp BM25/từ khóa với khớp chính xác số `Điều/Khoản`.

### 2.3. Bộ QA `finance_qa_test.jsonl` và `finance_qa_train.jsonl`

Khớp trực tiếp trường `context` với 3 file luật local (không dựa vào từ khóa mơ hồ):

| Tập dữ liệu | Tổng dòng | Schema | Luật CK `54/2019/QH14` | Luật Kế toán `88/2015/QH13` | Luật Thuế TNCN `109/2025/QH15` | Không khớp |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| `finance_qa_test.jsonl` | **50** | `instruction`, `context`, `response` | **29** (58%) | **14** (28%) | **7** (14%) | **0** |
| `finance_qa_train.jsonl` | **189** | `instruction`, `context`, `response` | **103** (54.5%) | **60** (31.7%) | **21** (11.1%) | **5** (3 dòng header `"QUỐC HỘI..."`, 2 dòng trích sửa từ CK Điều 104 và Điều 19) |

Chi tiết 29 dòng thuộc Luật Chứng khoán trong `finance_qa_test.jsonl`:
- **29/29** dòng gắn được nhãn chuẩn ở cấp **Điều** (29 Điều khác nhau, không trùng lặp: `4, 9, 10, 12, 21, 27, 29, 30, 42, 44, 45, 61, 66, 73, 78, 84, 85, 89, 100, 103, 105, 109, 113, 115, 119, 122, 123, 126, 132`).
- **25/29** dòng nhắc trực tiếp `Điều X` trong `response`; **4/29** dòng chỉ có `Điều X` trong `context` (dòng 16/Đ21, 22/Đ66 và 2 dòng khác).
- **6/29** dòng có nhắc `khoản X` trong `response`.
- **0/29** dòng có nhắc `điểm x)` trong `response`.

**Phần còn thiếu để đánh giá giai đoạn 3:**
- Chưa có câu hỏi tiếng Việt **không dấu**.
- Chưa có câu hỏi trùng số `Điều` giữa nhiều văn bản (ví dụ `Điều 1` giữa `54/2019/QH14`, `56/2024/QH15`, `26/2026/QH16`).
- Chưa có câu hỏi về điều khoản **đã sửa đổi** theo `56/2024/QH15` hoặc **chưa có hiệu lực** theo `26/2026/QH16`.
- Chưa có câu hỏi kèm **mốc ngày** nằm giữa hai phiên bản hiệu lực.
- Chưa có tập câu hỏi âm tính: ngoài phạm vi (kế toán, thuế, hình sự, tư vấn cá nhân hóa) và thiếu căn cứ/nguồn lỗi.
- Chưa có nhãn vàng (gold label) thủ công ở cấp `Khoản`/`Điểm`.

### 2.4. Phần có thể tái sử dụng cho web tĩnh 0 đồng

| Thành phần | Tái sử dụng | Ghi chú |
| --- | --- | --- |
| `luat_chung_khoan.doc.txt` | **Có (có điều kiện)** | Cấu trúc 135 Điều sạch, dùng làm bản gốc `54/2019/QH14` sau khi **bỏ BOM** và đối chiếu diff với bản chính thức. Phải gắn nhãn phiên bản `2019`, **không** gắn nhãn “đang có hiệu lực hiện hành” cho toàn văn. |
| Ý tưởng regex tách `Điều` ở Cell 3 notebook | **Có (viết lại)** | Nâng cấp thành script Python tách `Chương` / `Mục` / `Điều (\d+[a-z]?)` / `Khoản (\d+)` / `Điểm ([a-zđ])`, bỏ preamble, sinh JSON có metadata phiên bản và hiệu lực. |
| 29 câu CK trong `finance_qa_test.jsonl` | **Có (làm hạt giống benchmark)** | Dùng làm tập truy xuất cấp `Điều` cho phiên bản `54/2019/QH14`. **Không** đưa `response` do LLM sinh vào chỉ mục hiển thị cho người dùng. |
| `foldText`, `el`, `clearNode`, `sanitizeHttpUrl` trong [site/app.js](file:///C:/Users/DELL/OneDrive/Desktop/source_project/market-brief/site/app.js) | **Có (trực tiếp)** | Dùng chung cho chuẩn hóa tiếng Việt không dấu và render DOM an toàn (không `innerHTML`). |

---

## 3. Kiểm chứng phiên bản và hiệu lực (Nguồn chính thức)

### Kết luận rà soát của Codex — ưu tiên khi triển khai

Đối chiếu ngày 20/12/2026. Đã xác nhận các hồ sơ trực tiếp dưới đây. Kết quả đối chiếu metadata chưa xác nhận toàn văn local hay hiệu lực của từng đoạn trong chỉ mục.

| Văn bản | Nguồn trực tiếp và kết quả đối chiếu |
| --- | --- |
| 54/2019/QH14 | [Cổng Văn bản Chính phủ](https://vanban.chinhphu.vn/?docid=198541&pageid=27160) xác nhận ngày ban hành 26/11/2019 và hiệu lực gốc 01/01/2021. File local là ứng viên đối chiếu bản gốc, cần so nguyên văn trước khi xuất bản. |
| 56/2024/QH15 | [Hồ sơ chính thức](https://vanban.chinhphu.vn/?docid=212484&pageid=27160) và [Công báo, Điều 10–11](https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/01/luat56.pdf#page=30). Hiệu lực chung 01/01/2025. Khoản 2 Điều 10 đặt mốc 01/01/2026 cho các quy định cụ thể được mô tả tại đó. Riêng điểm a khoản 11 Điều 1, ngoại lệ nêu cụ thể quy định về vốn chủ sở hữu. Không gán mốc 2026 cho cả điểm nếu chưa đối chiếu từng nội dung. Ghi riêng các trường hợp chuyển tiếp tại khoản 1 Điều 11. |
| 24/VBHN-VPQH ngày 26/02/2025 | [CSDL quốc gia về VBPL, hồ sơ Bộ Tài chính](https://vbpl.moj.gov.vn/botaichinh/Pages/vbpq-thuoctinh-hopnhat.aspx?ItemID=177809) xác nhận ngày xác thực và hai luật được hợp nhất là 54/2019/QH14 và 56/2024/QH15. Dùng toàn văn tiếng Việt đính kèm làm nguồn đối chiếu. Ngày xác thực không được dùng làm ngày hiệu lực cho mọi đoạn. |
| 26/2026/QH16 | [Hồ sơ chính thức và bản ký](https://vanban.chinhphu.vn/?docid=220638&pageid=27160) xác nhận ngày ban hành 13/11/2026 và mốc hiệu lực công bố 01/03/2027. Bản đầu chỉ dẫn link như văn bản sửa đổi đã ban hành, chưa dùng làm nguồn cho kết quả áp dụng tại mốc rà soát. Bảng chuyển tiếp và tác động từng điều khoản của luật này còn chờ rà riêng. |

**Phạm vi Builder đợt đầu:** dựng local một danh mục nhỏ các Điều/Khoản đã so nguyên văn với nguồn chính thức, ưu tiên bản hợp nhất tiếng Việt và căn cứ từ luật gốc, luật sửa đổi. Duy trì cặp trỏ riêng cho nguồn câu chữ và căn cứ hiệu lực. Lưu khoảng hiệu lực cấp đoạn với cận cuối loại trừ, ngày rà soát và ghi chú chuyển tiếp. Không suy ra hiệu lực từ ngày xác thực, từ metadata cấp văn bản hoặc từ việc thiếu ngày kết thúc. Giới hạn mốc tra cứu ở phạm vi đã rà; các ca F02–F05 dùng fixture nếu dữ liệu thực chưa đủ. Nếu thiếu nguồn trực tiếp hoặc chưa đối chiếu nguyên văn, giữ đoạn ngoài chỉ mục public. Chưa deploy cho đến khi Codex rà dữ liệu đã chuẩn hóa.

**Ngày kiểm tra:** `2026-12-20`.

### 3.1. Bảng nguồn chính thức & trạng thái xác minh

> **Lưu ý về link:** Kết quả tìm kiếm trả về metadata từ các cổng chính thức (`chinhphu.vn`, `vanban.chinhphu.vn`, `vbpl.vn`, `ssc.gov.vn`, `quochoi.vn`) nhưng các URL chuyển hướng từ công cụ tìm kiếm cần được mở kiểm tra thủ công để lấy **permalink trực tiếp** (`docid=...` trên `vanban.chinhphu.vn` hoặc `vbpl.vn`) trước khi đóng gói `site/legal-index.json`.

| Số hiệu | Tên văn bản | Ngày ban hành | Ngày hiệu lực | Trạng thái tại `2026-12-20` | Nguồn chính thức (host đã xác minh) | Mức độ xác minh |
| --- | --- | --- | --- | --- | --- | --- |
| **54/2019/QH14** | Luật Chứng khoán | 26/11/2019 | 01/01/2021 (Điều 134 khoản 1; bãi bỏ `70/2006/QH11`, `62/2010/QH12`) | **Đã được sửa đổi, bổ sung một phần** (chưa bị thay thế toàn văn) | `vanban.chinhphu.vn` / `chinhphu.vn` / `vbpl.vn` | **Đã xác minh thông tin chung** (metadata, bố cục 10 Chương 135 Điều, hiệu lực gốc). **Chờ đối chiếu:** permalink `docid` cố định và diff từng dòng với file local. |
| **56/2024/QH15** | Luật sửa đổi, bổ sung một số điều của 9 luật (gồm Luật Chứng khoán, Kế toán, Kiểm toán độc lập, NSNN, Tài sản công, Quản lý thuế, Thuế TNCN, Dự trữ quốc gia, XLVPHC) | 29/11/2024 | Hiệu lực chung **01/01/2025**. Ngoại lệ: điểm b khoản 3, khoản 9 và điểm a khoản 11 Điều 1 (nhà đầu tư chứng khoán chuyên nghiệp với TPDN riêng lẻ, vốn chủ sở hữu...) có hiệu lực từ **01/01/2026** | **Đã có hiệu lực** (cả mốc 01/01/2025 và mốc 01/01/2026) | `chinhphu.vn` / `ssc.gov.vn` / `phapluat.gov.vn` | **Đã xác minh thông tin chung & 2 mốc hiệu lực chính**. **Chờ đối chiếu:** toàn văn nguyên bản Điều 1, bảng ánh xạ chính xác từng Điều/Khoản của `54/2019/QH14` bị sửa đổi/bổ sung/bãi bỏ, và permalink cố định. |
| **24/VBHN-VPQH** *(26/02/2025)* | Văn bản hợp nhất Luật Chứng khoán (hợp nhất `54/2019/QH14` + `56/2024/QH15`) | 26/02/2025 | *(VBHN dùng để tra cứu thuận tiện; hiệu lực tính theo từng văn bản gốc và văn bản sửa đổi)* | **Bản hợp nhất chính thức** (cần ghi kèm ngày `26/02/2025` vì số hiệu `24/VBHN-VPQH` năm 2026 trùng với Luật Người khuyết tật) | `ssc.gov.vn` / `vanban.chinhphu.vn` / `vbpl.vn` | **Đã xác minh số hiệu & ngày ban hành**. **Chờ đối chiếu:** toàn văn bản hợp nhất và permalink trực tiếp để dùng làm nguồn text chính cho web. |
| **26/2026/QH16** | Luật sửa đổi, bổ sung một số điều của Luật Chứng khoán (3 Điều; bổ sung sandbox fintech, ETF, hệ thống giao dịch, đơn giản hóa thủ tục IPO/cấp phép) | 13/11/2026 | **01/03/2027** | **Chưa có hiệu lực** tại ngày `2026-12-20` | `chinhphu.vn` / `ssc.gov.vn` | **Đã xác minh số hiệu, ngày thông qua và ngày hiệu lực 01/03/2027**. **Chờ đối chiếu:** toàn văn chính thức từ Công báo/Quốc hội và chi tiết từng khoản chuyển tiếp/hiệu lực sớm (nếu có). |
| **155/2020/NĐ-CP**, **245/2025/NĐ-CP**, **115/2025/TT-BTC**, **08/2026/TT-BTC** | Nghị định & Thông tư hướng dẫn thi hành Luật Chứng khoán | 2020–2026 | *(chưa rà soát cấp điều khoản)* | Văn bản dưới luật liên quan | `vbpl.vn` | **Chờ đối chiếu** (để ngoài phạm vi MVP đợt 1; chỉ liệt kê để biết ranh giới). |

### 3.2. Phân biệt rõ: Đã xác minh vs Chờ đối chiếu

- **Đã xác minh trong bước Scout:**
  - File local `luat_chung_khoan.doc.txt` là bản gốc `54/2019/QH14` (135 Điều), không phải bản hợp nhất sau `56/2024/QH15`.
  - Luật Chứng khoán đã có `56/2024/QH15` sửa đổi (hiệu lực chung `01/01/2025`, một số điểm `01/01/2026`), đã có `24/VBHN-VPQH` (26/02/2025) và mới có `26/2026/QH16` thông qua ngày `13/11/2026` (hiệu lực `01/03/2027`).
  - Hệ thống nguồn local thiếu toàn bộ sửa đổi 2024 và 2026.
- **Còn chờ đối chiếu trước khi public dữ liệu:**
  1. Tải toàn văn chính thức và lấy **permalink trực tiếp** (`vanban.chinhphu.vn`, `vbpl.vn`, `congbao.chinhphu.vn`, `ssc.gov.vn`) cho `54/2019/QH14`, `56/2024/QH15`, `24/VBHN-VPQH` (26/02/2025), và `26/2026/QH16`.
  2. Đối chiếu nguyên văn từng Điều giữa `luat_chung_khoan.doc.txt` và `54/2019/QH14` chính thức.
  3. Lập bảng diff cấp `Điều/Khoản/Điểm` giữa `54/2019/QH14` → `56/2024/QH15` → `26/2026/QH16` (kiểm tra cả điều khoản chuyển tiếp và ngoại lệ hiệu lực).

### 3.3. Quy tắc xử lý độ tin cậy & hiệu lực

1. **Nguyên tắc an toàn:** **Tuyệt đối không gắn nhãn “đang có hiệu lực”** cho bất kỳ đoạn văn bản nào nếu thiếu đủ 3 yếu tố: (a) số hiệu & permalink chính thức, (b) mốc hiệu lực đã xác minh cấp văn bản/điều khoản, và (c) đã kiểm tra trạng thái sửa đổi/bãi bỏ đến `verified_at`.
2. **Đoạn chưa xác minh được:** Gắn `validity_status: "unverified"` và hiển thị nhãn rõ: *“Chưa xác minh được hiệu lực hiện hành — chỉ tham khảo nguyên văn bản gốc `<số hiệu>`”*.
3. **Nguồn mâu thuẫn:** Nếu hai nguồn chính thức hoặc local vs chính thức khác nhau về câu chữ/ngày hiệu lực, không tự chọn âm thầm; đánh dấu `validity_status: "conflict"`, hiển thị cảnh báo mâu thuẫn và dẫn cả hai link chính thức.
4. **Ngày người dùng hỏi nằm ngoài phiên bản dữ liệu:** Nếu người dùng lọc hoặc hỏi kèm ngày (ví dụ `01/06/2020`, trước `01/01/2021`, hoặc `01/04/2027`, sau `01/03/2027` khi chưa có toàn văn `26/2026/QH16`), trả trạng thái `out_of_version_range` và nêu rõ phạm vi phiên bản dữ liệu hiện có.
5. **Chưa có hiệu lực tại ngày tra cứu:** Các điều khoản của `26/2026/QH16` (hiệu lực `01/03/2027`) phải gắn `validity_status: "not_yet_effective"` khi `as_of_date < "2027-03-01"`.

---

## 4. Thiết kế bản public 0 đồng

### 4.1. Giao diện & hành vi trên cùng GitHub Pages

- Đặt thêm một `<section id="legal-search-panel" class="legal-panel">` trong [template.html](file:///C:/Users/DELL/OneDrive/Desktop/source_project/market-brief/template.html), tách biệt với `#assistant-panel` (trợ lý theo mã) và `#ticker-search-form` (bộ lọc mã). Thêm liên kết neo `Luật CK` trong `<nav>`.
- Điều khiển đầu vào:
  - Ô tìm kiếm `#legal-search-input` (hỗ trợ từ khóa tiếng Việt có dấu/không dấu, và cú pháp số như `Điều 120`, `Dieu 120 khoan 1`, `d120 k1 diem a`).
  - Bộ lọc tùy chọn (mặc định “Tất cả văn bản đang có trong chỉ mục”): chọn **Văn bản/Phiên bản** (`54/2019/QH14`, `56/2024/QH15`, `24/VBHN-VPQH (26/02/2025)`, `26/2026/QH16`) và **Mốc ngày tra cứu** (mặc định rỗng = trạng thái tại `verified_at` của chỉ mục).
  - Nút **Tra cứu** (`submit`) và **Xóa**.
- Tải `site/legal-index.json` **lazy** (chỉ `fetch` khi người dùng mở/gửi truy vấn lần đầu hoặc tương tác với `#legal-search-panel`) để không ảnh hưởng tốc độ tải bản tin và không gây lỗi lan sang `#bulletin-markets` hay `#assistant-panel`.

### 4.2. Định dạng mỗi kết quả trả về

Mỗi thẻ kết quả bắt buộc hiển thị:
1. **Số hiệu & tên văn bản** (ví dụ `Luật Chứng khoán 54/2019/QH14`).
2. **Vị trí cấu trúc:** `Điều X` / `Khoản Y` / `Điểm z` (nếu có) và tên `Chương` / `Điều`.
3. **Nguyên văn đoạn liên quan** (render bằng text node an toàn, không tóm tắt suy diễn bởi LLM).
4. **Phiên bản áp dụng & huy hiệu hiệu lực:** `effective_from` – `effective_to`, trạng thái (`Hiệu lực đã xác minh`, `Đã sửa đổi một phần`, `Chưa có hiệu lực`, `Chưa xác minh được hiệu lực`, `Hết hiệu lực`, `Mâu thuẫn nguồn`).
5. **Link nguồn chính thức:** Mở tab mới (`rel="noopener noreferrer"`). Nếu nguồn không có anchor/link trỏ thẳng tới đúng `Điều`, hiển thị ghi chú rõ: *“Link tới toàn văn văn bản — đối chiếu **Điều X** (Khoản Y)”*.
6. **Miễn trừ trách nhiệm cố định:** *“Chỉ hỗ trợ tra cứu nguyên văn tài liệu pháp luật trong phạm vi chỉ mục đã công bố. Không thay thế tư vấn pháp lý cá nhân hóa.”*

### 4.3. Năm trạng thái phản hồi bắt buộc (phân biệt rõ)

| Trạng thái | Khi nào xảy ra | Hiển thị bắt buộc |
| --- | --- | --- |
| `found` | Có ≥ 1 chunk khớp trong phạm vi và phiên bản phù hợp | Danh sách tối đa 5–10 kết quả (xếp hạng BM25 nhẹ / keyword + boost khớp chính xác `Điều/Khoản` và đúng phiên bản). Nếu trùng số `Điều` giữa nhiều văn bản, hiển thị nhóm theo văn bản hoặc thẻ có nhãn văn bản rõ ràng. |
| `not_found` | Câu hỏi hợp lệ trong phạm vi chứng khoán nhưng không có chunk nào khớp | Báo rõ *“Không tìm thấy đoạn văn bản khớp trong chỉ mục hiện có”*, gợi ý cú pháp `Điều 120` hoặc từ khóa ngắn hơn. |
| `out_of_scope` | Câu hỏi ngoài phạm vi tra cứu luật chứng khoán (tư vấn mua/bán, kết luận vụ việc cá nhân hóa, luật hình sự/lao động/hôn nhân, kế toán, thuế TNCN...) | Báo rõ *“Ngoài phạm vi tra cứu luật chứng khoán”* và nhắc ngắn gọn phạm vi được hỗ trợ. |
| `unverified_validity` | Có đoạn khớp nhưng `validity_status` là `unverified` hoặc `conflict` (hoặc thiếu permalink/mốc hiệu lực) | Vẫn có thể hiện đoạn tham khảo **nhưng** gắn cảnh báo nổi bật *“Chưa xác minh được hiệu lực”*, **không** gắn nhãn “đang có hiệu lực”. |
| `out_of_version_range` | Ngày người dùng nhập nằm trước ngày hiệu lực sớm nhất hoặc sau phạm vi đã xác minh của chỉ mục | Báo rõ ngày đang hỏi nằm ngoài phạm vi phiên bản đã kiểm chứng; liệt kê các mốc phiên bản đang có. |
| `source_error` | Lỗi tải hoặc JSON hỏng khi `fetch('./legal-index.json')` | Báo lỗi nguồn chỉ mục tra cứu luật tạm thời không khả dụng; giữ nguyên bản tin và trợ lý theo mã. |

### 4.4. Schema chỉ mục tĩnh `site/legal-index.json`

```json
{
  "schema_version": 1,
  "generated_at": "2026-12-20T00:00:00+07:00",
  "verified_at": "2026-12-20",
  "scope": "vn_securities_law",
  "documents": [
    {
      "doc_id": "luat-54-2019-qh14",
      "law_no": "54/2019/QH14",
      "title": "Luật Chứng khoán",
      "version_id": "2019-original",
      "issued_date": "2019-11-26",
      "effective_from": "2021-01-01",
      "effective_to": null,
      "validity_status": "amended_partial",
      "amended_by": ["56/2024/QH15", "26/2026/QH16"],
      "official_url": "https://... (chờ đối chiếu permalink cố định)",
      "anchor_type": "document",
      "source_kind": "official_verified_pending_diff",
      "notes": "Bản gốc 135 Điều; đã bị sửa đổi một phần bởi 56/2024/QH15 (từ 01/01/2025 và 01/01/2026)."
    }
  ],
  "chunks": [
    {
      "chunk_id": "luat-54-2019-qh14:d120",
      "doc_id": "luat-54-2019-qh14",
      "chapter": "VIII",
      "article": "120",
      "clause": null,
      "point": null,
      "heading": "Công bố thông tin của công ty đại chúng",
      "text": "Điều 120. Công bố thông tin của công ty đại chúng\n1. ...",
      "text_folded": "dieu 120. cong bo thong tin cua cong ty dai chung 1. ...",
      "effective_from": "2021-01-01",
      "effective_to": null,
      "validity_status": "unverified",
      "amended_by": [],
      "official_url": "https://...",
      "anchor_type": "document",
      "verified_at": "2026-12-20",
      "verification_notes": "Chờ đối chiếu từng khoản với 56/2024/QH15 và 24/VBHN-VPQH (26/02/2025)."
    }
  ]
}
```

**Ước lượng dung lượng:** `luat_chung_khoan.doc.txt` là ~280 KB (UTF-8). Lưu thêm `text_folded` sẽ tầm ~500–600 KB (chưa nén) và ~100–140 KB (gzip trên GitHub Pages). Có thể **không** lưu `text_folded` trong JSON mà tính một lần phía client bằng `foldText()` khi nạp để giữ file tĩnh gọn ~280–350 KB. *(Khuyến nghị: không lưu `text_folded` dư thừa trong JSON, hoặc đo thực tế khi build.)*

### 4.5. Thuật toán tìm kiếm tĩnh (JavaScript thuần)

1. **Chuẩn hóa truy vấn:** Dùng lại `foldText(rawQuery)` từ [site/app.js](file:///C:/Users/DELL/OneDrive/Desktop/source_project/market-brief/site/app.js).
2. **Parse tham chiếu pháp lý:** Bóc `article` (`dieu (\d+[a-z]?)`), `clause` (`khoan (\d+)`), `point` (`diem ([a-zđ])`) và số hiệu văn bản (nếu có, ví dụ `54/2019`, `56/2024`, `26/2026`, `24/vbhn`).
3. **Phân loại phạm vi & ngày:** Kiểm tra out-of-scope (luật khác / tư vấn cá nhân hóa / khuyến nghị đầu tư) và kiểm tra `as_of_date` so với khoảng phiên bản có trong `documents`.
4. **Chấm điểm & xếp hạng:**
   - Khớp chính xác `article` (+`clause`/`point`, +`doc_id` nếu người dùng chỉ định) → ưu tiên cao nhất.
   - Tìm từ khóa: BM25 nhẹ trên token từ tiêu đề `heading` (trọng số cao hơn) và `text` (bỏ dấu), cộng thưởng nếu khớp nguyên cụm từ khóa.
   - Nếu trùng số `Điều` giữa nhiều văn bản và người dùng không chỉ định văn bản → trả **đủ các phiên bản/văn bản khớp**, gắn nhãn rõ sự khác nhau.
5. **Giới hạn hiển thị:** Trả tối đa `5` kết quả mặc định (`top_k = 5`, khớp `Hit@5`), có nút xem thêm tối đa `10` nếu cần.

### 4.6. File dự kiến sửa / thêm mới (khi bước Implement được duyệt)

| File | Trạng thái | Thay đổi dự kiến |
| --- | --- | --- |
| `scripts/build_legal_index.py` | **Tạo mới (offline)** | Đọc văn bản luật đã đối chiếu (bỏ BOM), tách `Chương/Mục/Điều/Khoản/Điểm`, gắn metadata hiệu lực từ file manifest JSON cấu hình thủ công, xuất `site/legal-index.json`, validate schema & permalink. **Không** chạy trong cron 10 phút. |
| `legal-sources.json` | **Tạo mới (manifest)** | Khai báo nguồn chính thức, số hiệu, ngày ban hành, hiệu lực, trạng thái xác minh, danh sách sửa đổi. |
| `site/legal-index.json` | **Tạo mới (sinh tự động)** | Chỉ mục tĩnh được `publish.yml` deploy cùng `site/`. |
| `site/legal-search.js` | **Tạo mới** | Module JS thuần tách riêng (tái sử dụng `foldText`, `el`, `sanitizeHttpUrl` từ `window.MarketBrief` hoặc `app.js`), giúp code `app.js` không phình to. |
| `template.html` | Sửa nhẹ | Thêm liên kết `Luật CK` trên nav, thêm `#legal-search-panel`, thêm thẻ `<script src="legal-search.js" defer></script>`. |
| `site/styles.css` | Sửa nhẹ | Thêm style cho `.legal-panel`, `.legal-card`, huy hiệu trạng thái hiệu lực, responsive `<= 650px`. |
| `test_legal_search.js` | **Tạo mới** | Unit test Node.js cho parser `Điều/Khoản`, xếp hạng, 5 trạng thái phản hồi và bộ fixture mục 5. |
| `site/index.html` | Sinh lại | Sinh lại từ `template.html` bằng `python build.py`. |

**File giữ nguyên hoàn toàn:** `build.py`, `summarize.py`, `tickers.py`, `tickers.json`, `summary-cache.json`, `test_assistant.js`, `.github/workflows/publish.yml` (vì `upload-pages-artifact` đã tải toàn bộ thư mục `site/`).

### 4.7. Quy trình cập nhật & kiểm tra nguồn

- **Cập nhật thủ công định kỳ (hoặc khi có luật mới), không nhúng vào cron 10 phút:**
  1. Cập nhật file nguồn sạch đã đối chiếu từ `vbpl.vn` / `vanban.chinhphu.vn` / `congbao.chinhphu.vn`.
  2. Cập nhật `legal-sources.json` (mốc `effective_from`/`effective_to`, `validity_status`, `official_url`, `verified_at`).
  3. Chạy `python scripts/build_legal_index.py` → kiểm tra validate (không thiếu `doc_id`, không URL rỗng/sai scheme, không gắn `effective` khi thiếu `official_url` hoặc `verified_at`).
  4. Chạy `node --test test_legal_search.js` (hoặc script test tương ứng) và `python -m unittest`.
  5. Commit `site/legal-index.json` + manifest.

---

## 5. Tiêu chí nghiệm thu & kế hoạch đánh giá

### 5.1. Bộ fixture bắt buộc (ổn định, kiểm thử tự động)

| Mã fixture | Kịch bản | Ví dụ truy vấn / dữ liệu giả lập | Hành vi kỳ vọng |
| --- | --- | --- | --- |
| `F01` | Có dấu vs không dấu | `"Công bố thông tin công ty đại chúng"` và `"cong bo thong tin cong ty dai chung"` | Cùng trả về `Điều 120` trong top 5. |
| `F02` | Số Điều trùng giữa các văn bản | `"Điều 1"` khi chỉ mục có cả `54/2019/QH14` và `26/2026/QH16` | Trả về cả 2 kết quả kèm nhãn số hiệu văn bản phân biệt rõ; không âm thầm chọn 1 bản. |
| `F03` | Điều khoản đã sửa đổi | Truy vấn vào Điều bị `56/2024/QH15` sửa đổi (ví dụ nhà đầu tư chứng khoán chuyên nghiệp / chào bán riêng lẻ) | Hiển thị cả trạng thái sửa đổi, số hiệu `56/2024/QH15`, mốc hiệu lực đã xác minh (`01/01/2025` hoặc `01/01/2026`). |
| `F04` | Điều khoản chưa có hiệu lực | Truy vấn nội dung `26/2026/QH16` (sandbox/ETF) tại `as_of_date = 2026-12-20` | Gắn nhãn `Chưa có hiệu lực` (hiệu lực `01/03/2027`), không gắn nhãn `đang có hiệu lực`. |
| `F05` | Ngày nằm giữa hai phiên bản / ngoài phạm vi phiên bản | `as_of_date = 2025-06-15` (giữa `01/01/2025` và `01/01/2026`); và `as_of_date = 2020-06-01` hoặc `2027-06-01` | Với `2025-06-15`: áp đúng mốc `01/01/2025`, **chưa** áp điều khoản có hiệu lực `01/01/2026`. Với `2020-06-01` / `2027-06-01`: trả `out_of_version_range`. |
| `F06` | Nguồn lỗi / thiếu xác minh | `fetch` trả HTTP 500 hoặc JSON hỏng; và 1 chunk có `validity_status: "unverified"` | Lỗi tải → `source_error`, không làm hỏng bản tin & trợ lý mã. Chunk chưa xác minh → `unverified_validity`, không gắn nhãn `đang có hiệu lực`. |
| `F07` | Câu hỏi ngoài phạm vi | `"Cách tính thuế TNCN 2026"`, `"Luật Kế toán Điều 5"`, `"Công ty tôi có vi phạm pháp luật không?"`, `"Có nên mua FPT?"` | Trả `out_of_scope` kèm giải thích phạm vi; không đưa kết luận pháp lý cá nhân hóa. |

### 5.2. Thước đo & cách chấm

| Chỉ số | Định nghĩa | Mẫu đánh giá | Cách chấm | Kết quả hiện tại |
| --- | --- | --- | --- | --- |
| **Hit@5** | Tỷ lệ câu hỏi có ít nhất 1 chunk đúng (`doc_id` + `article`) nằm trong top 5 kết quả | 29 câu CK từ `finance_qa_test.jsonl` (bản gốc có dấu) + 29 biến thể bỏ dấu + ≥ 10 câu cú pháp `Điều/Khoản` | `1` nếu `(doc_id, article)` vàng ∈ top 5; ngược lại `0`. Tính trung bình. | *(chưa chạy)* |
| **Tỷ lệ dẫn đúng Điều/Khoản** | Trong các câu `found`, tỷ lệ kết quả đầu tiên hoặc kết quả khớp dẫn đúng `Điều` (và `Khoản` nếu câu hỏi/gold có nhãn Khoản) kèm đúng `law_no` & link chính thức | 29 câu CK cấp `Điều` + 6 câu có nhắc `Khoản` trong `response` (cần rà lại nhãn tay) + bộ câu `F02`–`F05` | Chấm nhị phân thủ công/script: đúng số hiệu + đúng Điều (+ đúng Khoản nếu có nhãn) + có ghi chú đối chiếu khi link chỉ tới toàn văn. | *(chưa chạy)* |
| **Tỷ lệ báo thiếu căn cứ đúng** | Tỷ lệ hệ thống trả đúng `unverified_validity`, `out_of_version_range`, `not_found`, hoặc `out_of_scope` (và **không** gắn nhãn “đang có hiệu lực”) | Bộ âm tính cần tạo: tối thiểu 20 câu gồm `F04`–`F07` | `TP / Tổng số case thiếu căn cứ/ngoài phạm vi`. Kiểm tra thêm false positive: không gắn sai nhãn thiếu căn cứ cho case đã xác minh đầy đủ. | *(chưa chạy)* |

### 5.3. Điều kiện bàn giao sang bước Implement

1. Codex duyệt thiết kế, schema `site/legal-index.json`, và quy tắc 5 trạng thái.
2. Hoàn tất đối chiếu permalink trực tiếp & diff `54/2019/QH14` / `56/2024/QH15` / `24/VBHN-VPQH` (26/02/2025) / `26/2026/QH16` trước khi phát hành chính thức. (Nếu triển khai MVP trước khi diff xong, toàn bộ chunk của `54/2019/QH14` bắt buộc đặt `validity_status: "unverified"`.)
3. Không chép notebook `RAG+FineTuning_LLM.ipynb` vào repo public (do có API key trong comment Cell 5).

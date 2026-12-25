# Báo cáo chẩn đoán live VnExpress (`eval/vnexpress_probe.md`)

**Thời gian chạy:** `2026-12-25` (ICT, ~`09:53 +07:00`)  
**Môi trường:** `Windows-11-10.0.26300-SP0`, `Python 3.12.6`, `requests 2.32.5` (mạng local)  
**Mục tiêu:** Kiểm chứng giả thuyết VnExpress lỗi trên `site/bulletin.json` (`0/5` summary) do thiếu header `User-Agent` hay do đổi DOM selector `article.fck_detail p.Normal`.

---

## 1. Các chế độ request đã thử

1. **`no_ua_header`:** `headers={"User-Agent": None}` — loại bỏ hoàn toàn header `User-Agent` (`sent_ua = null`).
2. **`default_requests_ua`:** không truyền `headers` — mô phỏng hành vi cũ của `summarize.py` (`sent_ua = python-requests/2.32.5`).
3. **`with_fetch_headers`:** `headers=summarize.FETCH_HEADERS` (`sent_ua = VN-US Market Brief (public article verifier)`).

Timeout: `(5, 8)` giống `summarize.py`. Parser: `BeautifulSoup(resp.content, "html.parser")`.

---

## 2. Kết quả chi tiết (5 URL đại diện từ `summary-cache.json`)

| # | Trạng thái trong `summary-cache.json` | URL | Mode | HTTP Status | Redirect? | Content Length (bytes) | `article.fck_detail p.Normal` | `og:description` |
| --- | --- | --- | --- | ---: | --- | ---: | ---: | --- |
| 1 | `summary_to_recheck` (`vn`) | `https://vnexpress.net/vn-index-lan-dau-thung-1-600-diem-sau-9-thang-5158964.html` | `no_ua_header` | **200** | Không | 283,066 | **12** | Có |
| 1 | `summary_to_recheck` (`vn`) | `https://vnexpress.net/vn-index-lan-dau-thung-1-600-diem-sau-9-thang-5158964.html` | `default_requests_ua` | **200** | Không | 283,066 | **12** | Có |
| 1 | `summary_to_recheck` (`vn`) | `https://vnexpress.net/vn-index-lan-dau-thung-1-600-diem-sau-9-thang-5158964.html` | `with_fetch_headers` | **200** | Không | 283,066 | **12** | Có |
| 2 | `summary_to_recheck` (`us`) | `https://vnexpress.net/gia-dau-chung-khoan-my-cung-tang-manh-5157425.html` | `no_ua_header` | **200** | Không | 280,716 | **9** | Có |
| 2 | `summary_to_recheck` (`us`) | `https://vnexpress.net/gia-dau-chung-khoan-my-cung-tang-manh-5157425.html` | `default_requests_ua` | **200** | Không | 280,716 | **9** | Có |
| 2 | `summary_to_recheck` (`us`) | `https://vnexpress.net/gia-dau-chung-khoan-my-cung-tang-manh-5157425.html` | `with_fetch_headers` | **200** | Không | 280,716 | **9** | Có |
| 3 | `summary_retry_at` (`vn`) | `https://vnexpress.net/chung-khoan-khop-lenh-thap-nhat-mot-nam-ruoi-5159401.html` | `no_ua_header` | **200** | Không | 282,276 | **12** | Có |
| 3 | `summary_retry_at` (`vn`) | `https://vnexpress.net/chung-khoan-khop-lenh-thap-nhat-mot-nam-ruoi-5159401.html` | `default_requests_ua` | **200** | Không | 282,276 | **12** | Có |
| 3 | `summary_retry_at` (`vn`) | `https://vnexpress.net/chung-khoan-khop-lenh-thap-nhat-mot-nam-ruoi-5159401.html` | `with_fetch_headers` | **200** | Không | 282,276 | **12** | Có |
| 4 | `checked_null` (`vn`) | `https://vnexpress.net/lpbank-lay-y-kien-co-dong-ve-tang-von-dieu-le-5159097.html` | `no_ua_header` | **200** | Không | 281,321 | **5** | Có |
| 4 | `checked_null` (`vn`) | `https://vnexpress.net/lpbank-lay-y-kien-co-dong-ve-tang-von-dieu-le-5159097.html` | `default_requests_ua` | **200** | Không | 281,321 | **5** | Có |
| 4 | `checked_null` (`vn`) | `https://vnexpress.net/lpbank-lay-y-kien-co-dong-ve-tang-von-dieu-le-5159097.html` | `with_fetch_headers` | **200** | Không | 281,321 | **5** | Có |
| 5 | `verified_summary` (`vn`) | `https://vnexpress.net/nha-dau-tu-bat-day-co-phieu-duoc-cuu-long-5157662.html` | `no_ua_header` | **200** | Không | 285,469 | **12** | Có |
| 5 | `verified_summary` (`vn`) | `https://vnexpress.net/nha-dau-tu-bat-day-co-phieu-duoc-cuu-long-5157662.html` | `default_requests_ua` | **200** | Không | 285,469 | **12** | Có |
| 5 | `verified_summary` (`vn`) | `https://vnexpress.net/nha-dau-tu-bat-day-co-phieu-duoc-cuu-long-5157662.html` | `with_fetch_headers` | **200** | Không | 285,469 | **12** | Có |

---

## 3. Nhận xét & kết luận chẩn đoán

1. **Loại trừ nguyên nhân đổi DOM selector:** Trên cả 5/5 URL (bao gồm cả 2 URL `summary_to_recheck`, 1 URL `summary_retry_at`, 1 URL `checked_null`, và 1 URL `verified_summary`), selector `article.fck_detail p.Normal` trích được từ **5 đến 12 đoạn** và đều có `meta[property="og:description"]` — không có redirect bất thường, kích thước payload ~280–285 KB.
2. **Loại trừ chặn `User-Agent` trên IP local:** Kết quả giống hệt nhau giữa `no_ua_header`, `default_requests_ua` (`python-requests/2.32.5`) và `with_fetch_headers` (`VN-US Market Brief (public article verifier)`): **15/15 request trả HTTP 200**.
3. **Giả thuyết còn lại cần xác minh trên GitHub Actions runner (`[Cần đo thêm]`):** Vì local fetch 100% thành công nhưng `summary-cache.json` thực tế từ CI chỉ còn `1/11` VnExpress có summary (`6/11` bị đẩy sang `summary_to_recheck`, `3/11` kẹt `summary_retry_at`), nguyên nhân khả dĩ nhất là **IP datacenter của GitHub Actions bị VnExpress giới hạn/chặn (`403`/`429`), timeout `(5, 8)` hoặc lỗi mạng quốc tế từ runner**. Sau khi commit bản sửa `summarize.py` có log `status=` và loại exception (đã hoàn thành ở Mốc 1), cần xem log trực tiếp trên lượt chạy GitHub Actions kế tiếp để chốt nguyên nhân gốc.
4. **Hệ quả cho thu thập snapshot GĐ2:** Trên máy local, `eval/collect_snapshot.py` hiện có thể tải đủ full-text của cả VnExpress lẫn VnEconomy để đóng băng snapshot sạch (lưu tại `eval/local/`, đã gitignore).

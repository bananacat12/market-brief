# Bản tin thị trường VN / Mỹ

Trang đọc tin cá nhân, dùng GitHub Pages và GitHub Actions. Hai lần cập nhật mỗi ngày, lúc 07:21 và 18:21 giờ Việt Nam.

`build.py` đọc RSS của VnEconomy và VnExpress, phân loại thị trường theo tiêu đề, loại bài trùng và hiển thị tiêu đề, nhà xuất bản, ngày đăng cùng liên kết bài gốc. Bài trong bảy ngày gần nhất được giữ lại khi nguồn tạm gián đoạn. Trang hiển thị các bản tin đã xuất bản của nguồn, không tạo nhận định giá hoặc dùng mô hình để diễn giải số liệu.

Chạy `python build.py`, rồi `python -m http.server 8000 --directory site` để xem trang ở máy local. Bản dựng ở `site/` gồm HTML tĩnh và bản tin JSON dùng khi nguồn gặp lỗi.

# Bản tin thị trường VN / Mỹ

Trang đọc tin cá nhân, dùng GitHub Pages và GitHub Actions. Hai lần cập nhật mỗi ngày, lúc 07:21 và 18:21 giờ Việt Nam.

`build.py` đọc RSS của VnEconomy và VnExpress, phân loại thị trường theo tiêu đề, loại bài trùng và hiển thị tiêu đề, nhà xuất bản, ngày đăng cùng liên kết bài gốc. Bài trong bảy ngày gần nhất được giữ lại khi nguồn tạm gián đoạn.

GitHub Actions chạy BARTpho-LoRA trên CPU chuẩn, tối đa ba bài chưa xử lý mỗi thị trường mỗi lượt. Mô hình đề xuất bản tóm tắt, sau đó bộ kiểm tra chỉ chọn một câu hoàn chỉnh khớp với bài nguồn, tối đa 25 từ. Câu có số phải khớp nguyên câu và có mã hoặc chủ thể nhận diện được. Nếu ứng viên chứa một câu có số không qua kiểm tra, ứng viên đó bị loại. Thiếu câu đủ bằng chứng hoặc nguồn/model gián đoạn thì bài chỉ có tiêu đề và link.

Model gốc là [BARTpho-syllable của VinAI](https://huggingface.co/vinai/bartpho-syllable), tại cùng revision dùng khi train adapter. GitHub Actions cần hai repository secrets là `HF_TOKEN` và `BARTPHO_BUNDLE_KEY`. Bundle trong repo được mã hóa và chỉ chứa adapter cùng tokenizer, không chứa dữ liệu train hay dự đoán test. Trang công khai chỉ nhận HTML, CSS và JSON bản tin.

Chạy `python build.py`, rồi `python -m http.server 8000 --directory site` để xem trang ở máy local. Bản dựng ở `site/` gồm HTML tĩnh và bản tin JSON dùng khi nguồn gặp lỗi.

# Bản tin thị trường VN / Mỹ

Trang đọc tin cá nhân, dùng GitHub Pages và GitHub Actions. Lịch quét tin chạy mỗi 30 phút (`cron: "*/30 * * * *"` trong `.github/workflows/publish.yml`, đồng nhất với footer và trigger ngoài nếu dùng `workflow_dispatch`). GitHub có thể xếp hàng các lượt chạy.

`build.py` đọc RSS của VnEconomy và VnExpress, phân loại thị trường theo tiêu đề, loại bài trùng và hiển thị tiêu đề, nhà xuất bản, ngày đăng cùng liên kết bài gốc. Bài trong bảy ngày gần nhất được giữ lại khi nguồn tạm gián đoạn.

GitHub Actions chạy BARTpho-LoRA trên CPU chuẩn cho URL chưa qua inference và có toàn văn truy cập được. Model chấm điểm các câu nguồn đã qua kiểm tra và chọn một câu tối đa 25 từ làm tóm tắt trích xuất. Câu có số phải khớp nguyên câu và có mã hoặc chủ thể nhận diện được. Các lượt quét sau dùng lại kết quả theo URL và đối chiếu lại với nguồn định kỳ. Thiếu câu đủ bằng chứng hoặc nguồn/model gián đoạn thì bài chỉ có tiêu đề và link.

Model gốc là [BARTpho-syllable của VinAI](https://huggingface.co/vinai/bartpho-syllable), tại cùng revision dùng khi train adapter. GitHub Actions cần hai repository secrets là `HF_TOKEN` và `BARTPHO_BUNDLE_KEY`. Bundle trong repo được mã hóa và chỉ chứa adapter cùng tokenizer, không chứa dữ liệu train hay dự đoán test. Trang công khai chỉ nhận HTML, CSS và JSON bản tin.

Chạy `python build.py`, rồi `python -m http.server 8000 --directory site` để xem trang ở máy local. Bản dựng ở `site/` gồm HTML tĩnh, bản tin JSON và telemetry `site/health.json` (chỉ đo chất lượng bản dựng thành công — dùng `python ops.py` với GitHub Actions Workflow Runs API để tính Update Success Rate thực). `build.py` ghi từng file sinh tự động qua file tạm + Validation Gate rồi mới `os.replace()` và cập nhật `summary-cache.json`, bảo vệ nguyên vẹn static assets khi có lỗi.

Kiểm thử tự động: `python -m unittest` (gồm cả `eval/test_metrics.py` và 6 Recovery Drills trong `test_recovery.py`) và `node --test test_*.js`.

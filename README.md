# Market Brief

**Bản tin chứng khoán Việt Nam và Hoa Kỳ, cập nhật tự động.**

Market Brief gom tin từ RSS tiếng Việt vào một trang theo dõi 7 ngày. Với bài có toàn văn và đủ bằng chứng, BARTpho-LoRA chọn một câu tóm tắt từ chính bài gốc. Mỗi tin đều có liên kết để đọc và đối chiếu nguồn.

[**Xem bản tin trực tiếp**](https://bananacat12.github.io/market-brief/) · [Lịch sử cập nhật](https://github.com/bananacat12/market-brief/actions/workflows/publish.yml)

[![Ảnh chụp Market Brief với mục hỏi nhanh và tìm tin theo mã cổ phiếu](docs/market-brief-preview.png)](https://bananacat12.github.io/market-brief/)

## Trải nghiệm bản tin

| Thao tác | Thử trên demo |
| --- | --- |
| Đọc tin theo thị trường | Chọn **Việt Nam** hoặc **Hoa Kỳ** để xem tin và mở bài gốc. |
| Tra cứu doanh nghiệp | Tìm **FPT** hoặc **NVDA** để lọc tin theo mã, mở hồ sơ mã hoặc thêm vào danh sách theo dõi trên trình duyệt. Phạm vi gồm 10 mã HOSE và 10 mã NASDAQ. |
| Hỏi nhanh | Nhập **NVDA có tin gì mới?** để xem tối đa ba tin đã gắn mã trong bản tin hiện có. |
| Tra cứu luật chứng khoán | Thử **Điều 10 khoản 2** trong mục tra cứu thử nghiệm với các điều khoản đã rà soát. |

**Ví dụ trên bản tin thật.** Câu hỏi “NVDA có tin gì mới?” trả về tin đã gắn mã Nvidia, kèm ngày đăng, nguồn và liên kết bài gốc.

[![Kết quả hỏi nhanh về NVDA, hiển thị một tin từ VnEconomy và liên kết bài gốc](docs/market-brief-query.png)](https://bananacat12.github.io/market-brief/)

## Kiến trúc

```mermaid
flowchart LR
    A["RSS · VnEconomy / VnExpress"] --> B["Thu thập, phân loại và lọc trùng"]
    B --> C["BARTpho-LoRA · chọn câu nguồn"]
    C --> D["Kiểm tra bản dựng"]
    D --> E["GitHub Pages · HTML và JSON"]
```

- **Thu thập.** [build.py](build.py) phân loại tin theo tiêu đề. Khi nguồn gián đoạn, bản dựng giữ tin đã lưu còn trong cửa sổ 7 ngày.
- **Tóm tắt.** [summarize.py](summarize.py) chạy inference trên CPU cho URL mới có toàn văn và chọn một câu dài tối đa 25 từ. Câu có số phải khớp nguyên câu nguồn và có chủ thể nhận diện được. Kết quả được lưu theo URL và định kỳ đối chiếu lại với nguồn. Khi thiếu câu đạt kiểm tra, trang vẫn hiển thị tiêu đề và liên kết bài gốc.
- **Xuất bản.** [Workflow](.github/workflows/publish.yml) kiểm tra bản dựng trước khi thay thế các tệp sinh tự động trong `site/`. Workflow chạy theo lịch 30 phút, khi push lên `main` hoặc khi kích hoạt thủ công. GitHub có thể xếp hàng các lượt chạy.

## Đánh giá tóm tắt

Kết quả sơ bộ trên tập phát triển gồm 55 bài. Một bài được tính là **có tóm tắt đạt yêu cầu** khi câu trích nêu đúng ý chính, có chủ thể rõ và giữ đúng số liệu. Tỷ lệ tính trên cả 55 bài, bao gồm bài không có tóm tắt.

| Phương pháp | Bài có tóm tắt đạt yêu cầu |
| --- | ---: |
| Câu đầu tiên của bài | 6/55 (10,9%) |
| Câu hợp lệ có độ trùng với tiêu đề cao nhất | 22/55 (40,0%) |
| Câu hợp lệ đầu tiên | 26/55 (47,3%) |
| BARTpho-LoRA từ cache bản tin | 26/55 (47,3%) |

BARTpho-LoRA và baseline câu hợp lệ đầu tiên đạt cùng tỷ lệ trong vòng chấm này. Baseline chạy trên toàn văn đã đóng băng với tokenizer xấp xỉ, còn kết quả BARTpho-LoRA lấy từ cache của bản tin thật. So sánh trên cùng đầu vào và tập holdout là bước kiểm chứng tiếp theo. [Xem báo cáo và phương pháp chấm](eval/dev_summarization_scored.md).

## Chạy local

Để xem snapshot có sẵn, chạy từ thư mục gốc rồi mở [localhost:8000](http://localhost:8000/).

```sh
python -m http.server 8000 --directory site
```

Để dựng bản tin mới từ RSS, cài trình đọc nguồn rồi chạy bản dựng.

```sh
python -m pip install -r requirements-sources.txt
python build.py
```

## Kiểm thử và vận hành

CI dùng Python 3.12 và Node.js 22.

```sh
python -m unittest
node --test test_*.js
```

Workflow dùng [BARTpho-syllable của VinAI](https://huggingface.co/vinai/bartpho-syllable) tại revision đã dùng để huấn luyện adapter. Inference cần hai repository secrets `HF_TOKEN` và `BARTPHO_BUNDLE_KEY`. Bundle mã hóa chứa adapter và tokenizer.

[site/health.json](site/health.json) ghi chất lượng của bản dựng đã xuất bản. [ops.py](ops.py) tính tỷ lệ cập nhật thành công từ lịch sử workflow.

```sh
python ops.py --repo bananacat12/market-brief --health-json site/health.json
```

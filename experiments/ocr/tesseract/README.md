# Thử Tesseract trên cùng bộ ảnh OCR

Experiment riêng ngày 06/11/2026. Chỉ đọc ảnh và kết quả cũ ở thư mục cha; toàn bộ code, model, cache và kết quả mới nằm dưới `experiments/ocr/tesseract/`. Không sửa file Paddle/VietOCR, không tải video, không cào thêm, không thay quyết định baseline hiện tại.

## Kết quả đã chạy

- Trang so sánh ảnh gốc, ba bộ đọc và Tesseract đọc cả ảnh (`experiments/ocr/tesseract/output/sample-20261106/review.html`; generated local artifact).
- Kết quả từng ảnh (`experiments/ocr/tesseract/output/sample-20261106/results.jsonl`; generated local artifact), thống kê (`experiments/ocr/tesseract/output/sample-20261106/summary.json`; generated local artifact), đánh giá từng dòng (`experiments/ocr/tesseract/output/sample-20261106/evaluation.json`; generated local artifact).

| Bộ đọc cùng vùng chữ | Lỗi ký tự / 362 ký tự tham chiếu | CER |
| --- | ---: | ---: |
| Paddle tiny | 55 | 15,19% |
| VietOCR seq2seq | 24 | 6,63% |
| Tesseract best, `vie+eng`, PSM 7 | 43 | 11,88% |

Đây là kết quả trên 14 dòng tham chiếu tạm ở 4 ảnh, không phải độ chính xác toàn bộ data. Các dòng bị bỏ trống vẫn được tính lỗi xóa ký tự, không loại khỏi phép đo. Tesseract đọc đúng nhiều dấu và câu, nhưng bỏ trống các vùng như `CHA MẸ HỒ VĂN TÌNH`, `GIÁ BITCOIN`, `chút nhé!`; đọc `350 km` thành `550 km`. VietOCR vẫn tốt hơn trên mẫu này với cấu hình đã thử; chưa đủ bằng chứng kết luận model nào tốt hơn trong mọi trường hợp hoặc đổi baseline đã chốt.

Chế độ toàn ảnh trả về chữ ở 30/30 ảnh, nhưng có nhiều chữ rác từ nền tại các ảnh không có vùng chữ rõ. Con số này không có nghĩa phát hiện nội dung hữu ích tốt hơn 24/30 ảnh của chế độ vùng chữ. Chưa có nhãn toàn ảnh để tính CER cho chế độ này.

Lượt chính mất 210,66 giây (~3 phút 31 giây): 49,00 giây cho 29 lượt đọc toàn ảnh và 160,96 giây cho 451 crop mới. Một ảnh ở mỗi chế độ được tái sử dụng từ smoke test, nên tổng tập đối chiếu vẫn là 30 ảnh và 471 vùng. Hai chế độ đều không có lỗi chạy; vùng chữ có kết quả ở 24 ảnh, 6 ảnh không có vùng đầu vào. Thời gian gồm mở CLI và nạp model mỗi lần, không phải benchmark tốc độ thuần model.

Đỉnh bộ nhớ container gồm page cache khoảng 176 MiB; Python RSS cao nhất khoảng 140 MiB. Không so trực tiếp số bộ nhớ cgroup này với RSS VietOCR cũ. Docker image ~2,45 GB do dùng chung base experiment Paddle; kích thước này không phải dung lượng runtime Tesseract tối thiểu.

8 test pass trong Docker. Cache replay đạt 30/30 hit cho từng chế độ, không gọi engine lại. Checksum 140 file cũ được lưu trước khi chạy và kiểm lại; ảnh, code và output cũ không đổi. Các bằng chứng lưu riêng tại `output/original-files.sha256.json`, `output/sample-20261106/verification.json`, `output/runtime-image.json`, `output/system-versions.txt`.

## Thiết lập

Dùng Tesseract 5.5.0, model chính thức `tessdata_best` cho tiếng Việt và tiếng Anh, thứ tự `vie+eng`, engine LSTM `--oem 1`, tối đa 2 thread. Hai model tổng 27.836.151 byte; revision và checksum ở `data/models-best/manifest.json`. Các model distro được cài theo dependency của Tesseract không được dùng trong lượt đo này.

Thử trên cùng 30 ảnh và hai chế độ riêng:

1. `full_image`: Tesseract tự phát hiện và đọc chữ trên toàn ảnh gốc, `--psm 11` cho chữ rải rác.
2. `fixed_regions`: Tesseract đọc đúng 471 vùng chữ đã lưu từ Paddle, `--psm 7` cho từng dòng, để đối chiếu với VietOCR. Dùng cùng phép chỉnh phối cảnh/xoay crop; vùng chữ thấp được phóng lên tối thiểu 48 pixel nếu giới hạn 4× cho phép, thêm viền trắng 10 pixel theo hướng dẫn Tesseract. Không ghi crop ra ổ đĩa.

Không thử nhiều cấu hình rồi chọn kết quả tốt nhất theo nhãn. RGB giữ nguyên; không sửa chữ bằng LLM, không thêm từ khóa hay dictionary theo topic. `--dpi 300` là gợi ý cho engine, không tự tạo chi tiết ảnh mới. Các bước tiền xử lý và cấu hình được lưu trong summary/cache key.

TSV chứa chữ, vị trí từ và confidence thang 0–100. Confidence không phải xác suất đúng đã hiệu chuẩn và không so trực tiếp với điểm VietOCR/Paddle. `no_text_detected` là một quan sát rỗng; lỗi lệnh, timeout hoặc TSV sai schema được ghi riêng. Hai lỗi liên tiếp dừng chế độ đang lỗi, chế độ còn lại vẫn độc lập.

## Đối chiếu chất lượng

Giữ nguyên 14 dòng tham chiếu tạm tại `../reference-regions-20261105.json`, được chép từ ảnh trước lượt VietOCR. CER dùng cùng NFC, không phân biệt hoa/thường, gộp khoảng trắng, giữ dấu và dấu câu. Đây chỉ là 362 ký tự của 4 ảnh được chọn để chẩn đoán; nhãn do agent đọc cần người dùng review, không phải benchmark đại diện.

CER chỉ áp dụng cho `fixed_regions`, nơi mỗi dòng tham chiếu khớp một vùng chữ cụ thể của cả ba bộ đọc. Không tính CER toàn ảnh vì chưa có bản chép tay đầy đủ. Tesseract có thể tìm được chữ ở ảnh mà Paddle không tìm ra vùng, hoặc bỏ sót ở chỗ khác; xem phần toàn ảnh riêng trên trang review.

## Chạy lại

Từ thư mục `experiments/ocr/tesseract`, build image:

```sh
docker build -t thesis-ocr:tesseract-cpu .
```

Image tái sử dụng base `thesis-ocr:ppocrv6-tiny-cpu` có sẵn để dùng cùng hàm crop OpenCV/Pillow. Không import hoặc chạy model Paddle/PyTorch khi nhận dạng Tesseract. Đây là image experiment, chưa tối ưu kích thước deployment.

Model đã được chuẩn bị sẵn. Để tải lại vào một thư mục mới, chạy `prepare_models.py --output data/models-best-new` trong container có mạng; bước này lấy cả hai model ở cùng revision chính thức và ghi checksum. Không ghi đè thư mục model đã có.

Chạy OCR offline; thư mục cha gắn chỉ đọc, chỉ thư mục experiment mới được ghi:

```sh
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  --cpus 2 --memory 1g --memory-swap 2g \
  --tmpfs /tmp:rw,size=128m,mode=1777 \
  --mount "type=bind,src=$(realpath ..),dst=/work,readonly" \
  --mount "type=bind,src=$PWD,dst=/work/tesseract" \
  -e PYTHONPATH=/work -e PYTHONDONTWRITEBYTECODE=1 \
  thesis-ocr:tesseract-cpu \
  --output "output/run-$(date +%Y%m%dT%H%M%S)" \
  --labels ../reference-regions-20261105.json
```

Mặc định dùng cache theo hash ảnh, model, cấu hình, mode và baseline. Chỉ định `--cache output/cache-new` để đo inference lại mà không xóa cache cũ. Mỗi output phải là thư mục mới.

Chạy test:

```sh
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  --tmpfs /tmp:rw,size=128m,mode=1777 \
  --mount "type=bind,src=$(realpath ..),dst=/work,readonly" \
  -e PYTHONPATH=/work -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint python thesis-ocr:tesseract-cpu \
  -m unittest discover -s tests -v
```

Unit test dùng engine/subprocess giả để kiểm parsing, lỗi, geometry, cache và bảo toàn input; smoke test và lượt 30 ảnh dùng Tesseract thật.

## Cách đọc số đo tài nguyên

Từng lần gọi CLI phải mở tiến trình và nạp model lại, gồm một lần cho mỗi ảnh toàn phần và một lần cho mỗi crop. Thời gian này thuộc cách triển khai CLI của experiment; chưa so tốc độ thuần model với VietOCR nạp sẵn trong tiến trình. Cache được báo riêng và không tính thành inference mới.

`python_peak_rss_mib` đo tiến trình điều phối; `largest_child_peak_rss_mib` đo tiến trình con lớn nhất. Không cộng hai số rồi coi là đỉnh RAM chính xác của hệ thống. `container_peak_memory_mib_including_cache` đo đỉnh bộ nhớ cgroup, gồm cả page cache, nếu môi trường Docker cung cấp. Các số này khác định nghĩa với RSS của tiến trình VietOCR cũ.

## Tài liệu chính thức

- [Cách dùng và ngôn ngữ](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html).
- [Model fast/best](https://tesseract-ocr.github.io/tessdoc/Data-Files.html).
- [Crop, viền ảnh và chế độ phân đoạn](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html).

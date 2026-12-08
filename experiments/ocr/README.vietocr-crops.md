# Review ảnh crop trước khi VietOCR nhận dạng

Lượt kiểm tra riêng ngày 06/11/2026 dùng đúng 30 ảnh, các vùng Paddle đã lưu và model VietOCR `vgg_seq2seq` cũ. Code mới nằm tại `compare_vietocr_crops.py`, tái sử dụng nguyên hàm `crop_region()` và vòng xử lý cũ. Không sửa model, tọa độ, phép cắt hoặc các kết quả trước đó.

Mở bảng review có crop (`experiments/ocr/output/vietocr-crops-20261106/run/review.html`; generated local artifact).

Đã chạy lại đủ 30 ảnh: 471 crop được lưu, không dùng cache nhận dạng; 6 ảnh không có vùng Paddle nên không gọi VietOCR. PNG tổng khoảng 5,97 MB. Thời gian xử lý gồm lưu crop khoảng 40,10 giây, chưa gồm khởi tạo model. Text nhận dạng không đổi so với lượt VietOCR cũ; CER trên 14 dòng tham chiếu tạm vẫn 6,63%. 26 test pass; kiểm tra toàn bộ PNG khớp pixel với crop gốc và 501 đường dẫn ảnh của trang review đều tồn tại. 226 file đã có trước lượt này giữ nguyên checksum.

Mỗi dòng trong bảng hiển thị chỉ số vùng chữ, ảnh crop thật, text Paddle và text VietOCR. Ảnh gốc bên trái có polygon và chỉ số tương ứng. Bấm crop để xem PNG ở kích thước gốc; cách hiển thị thu nhỏ trên trang không thay đổi pixel trong file.

## Bằng chứng ảnh đầu vào

`CropRecorder` lưu PNG ngay trước lời gọi `Predictor.predict()`, rồi chuyển đúng đối tượng PIL đó cho model. PNG không mất dữ liệu; metadata lưu kích thước, SHA-256 file và SHA-256 pixel RGB. Kiểm tra pixel sau lời gọi để phát hiện model sửa ảnh tại chỗ. Text/score và thứ tự vùng được đối chiếu trước khi gắn crop vào JSONL và bảng review.

Đây là ảnh sau chỉnh phối cảnh và xoay vùng cao theo hàm crop hiện tại, trước bước resize bên trong VietOCR. Config không đổi: chiều cao 32 pixel, chiều rộng giới hạn 32–512 pixel. Trang chưa hiển thị tensor sau resize/chuẩn hóa của model. Ảnh không có vùng Paddle thì không có crop để đọc.

Lượt này dùng cache mới bên trong output mới, vì vậy mọi vùng đều được nhận dạng lại. Nếu chạy lỗi, giữ lại log/kết quả từng ảnh để kiểm tra; không ghép crop với kết quả cũ từ cache. Các thư mục output cũ vẫn được gắn chỉ đọc.

Artifact trong `output/vietocr-crops-20261106/run/`:

- `review.html`: ảnh gốc, crop và text cùng bảng.
- `crops/*.png`: pixel crop thật được gửi vào recognizer.
- `results.jsonl`: mỗi vùng có `region_index` và metadata `crop`.
- `crop-manifest.json`: thứ tự capture, hash, kích thước và dự đoán.
- `summary.json`, `evaluation.json`: số đo và đánh giá cùng 14 dòng tham chiếu tạm trước đây.
- `verification.json`: đối chiếu pixel PNG, tọa độ, liên kết HTML và kết quả cũ.

## Chạy lại

Dùng image `thesis-ocr:vietocr-cpu` hiện có, không cài thêm package. Từ `experiments/ocr`, tạo thư mục chứa các lượt review mới và chạy:

```sh
mkdir -p output/vietocr-crop-review
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  --cpus 2 --memory 2g --memory-swap 3g \
  --tmpfs /tmp:rw,size=256m,mode=1777 \
  --mount "type=bind,src=$PWD,dst=/work,readonly" \
  --mount "type=bind,src=$PWD/output/vietocr-crop-review,dst=/work/output/vietocr-crop-review" \
  -w /work -e HOME=/tmp -e TORCH_HOME=/tmp/torch \
  -e PYTHONDONTWRITEBYTECODE=1 --entrypoint python \
  thesis-ocr:vietocr-cpu compare_vietocr_crops.py \
  --output "output/vietocr-crop-review/run-$(date +%Y%m%dT%H%M%S)"
```

Mỗi lượt yêu cầu output mới; code không ghi đè một lượt đã tồn tại. Test cùng lệnh của README OCR với image VietOCR: `python -m unittest discover -s tests -q` trong container. Test mới kiểm tra pixel thật, mutation, ánh xạ crop/text, link HTML, nhận dạng lại và trường hợp không có vùng chữ.

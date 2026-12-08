# Thử nghiệm OCR trên ảnh đã thu thập

Chạy thử ngày 05/11/2026 bằng PaddleOCR PP-OCRv6 tiny trên CPU. Đây là experiment độc lập; chưa tích hợp vào scraper hoặc processor. Không tải video/audio, không cào thêm và không thay đổi object trong MinIO.

Sau khi review kết quả, người dùng đã chọn Paddle phát hiện vùng chữ + VietOCR `vgg_seq2seq` nhận dạng làm baseline cho bản đầu, chưa cần thử thêm model ngay. Bước tiếp theo là review thêm ảnh và so sánh BERTopic có/không có OCR trên cùng sample; xem [quyết định và điều kiện đánh giá lại](../../docs/research/ocr-research-notes.md).

## Xem kết quả

- Trang đối chiếu ảnh gốc, vùng chữ và OCR (`experiments/ocr/output/sample-20261105/review.html`; generated local artifact).
- Kết quả từng ảnh (`experiments/ocr/output/sample-20261105/results.jsonl`; generated local artifact).
- Thống kê và cấu hình đầy đủ (`experiments/ocr/output/sample-20261105/summary.json`; generated local artifact).
- Manifest ảnh (`experiments/ocr/data/sample-20261105/sample.json`; generated local artifact), manifest model và checksum (`experiments/ocr/data/models/models.json`; generated local artifact).

Mở `review.html` bằng trình duyệt. Ảnh dùng đường dẫn tương đối tới `data/`; giữ nguyên cấu trúc thư mục khi di chuyển. Trang chạy offline, không cần MinIO hoặc service nền. Các artifact trong `data/` và `output/` được bỏ qua bởi Git.

## Mẫu và cấu hình

- Chọn 10 item mỗi nguồn Threads, TikTok, YouTube từ sample 2.000 item của experiment BERTopic, seed 42. Mỗi item lấy ảnh `STORED` đầu tiên, bỏ ảnh trùng hash. News RSS trong dataset này không có ảnh lưu nên không tham gia.
- 30 ảnh, tổng 6.760.302 byte; giữ title/caption và danh tính item để nối lại với raw. Đây là mẫu kiểm tra cơ chế, không đại diện đầy đủ các kênh hoặc loại ảnh.
- Detector `PP-OCRv6_tiny_det`, recognizer `PP-OCRv6_tiny_rec`; model chính thức, revision và SHA-256 được lưu trong manifest.
- `paddleocr==3.7.0`, `paddlepaddle==3.3.1`; phiên bản dependency thực tế nằm trong summary và `output/environment.txt`.
- Hai CPU thread, batch nhận dạng 1, cạnh ảnh phát hiện tối đa 960; tắt MKL-DNN, nhận dạng chiều chữ và chỉnh hình tài liệu.
- Giữ mọi vùng chữ engine trả về (`text_rec_score_thresh=0.0`) để xem cả nhiễu. Chưa chọn ngưỡng lọc chất lượng, sửa dấu hoặc dùng LLM.
- Model tải trước; lượt OCR chạy trong Docker không có mạng, giới hạn 2 CPU và 2 GiB RAM.

## Kết quả quan sát

| Nguồn | Có chữ trả về | Không phát hiện chữ | Lỗi chạy |
| --- | ---: | ---: | ---: |
| Threads | 5 | 5 | 0 |
| TikTok | 9 | 1 | 0 |
| YouTube | 10 | 0 | 0 |

`success` chỉ có nghĩa engine trả về ít nhất một đoạn chữ. `no_text_detected` chỉ có nghĩa engine không trả về chữ, không khẳng định ảnh không có chữ. Lỗi đọc ảnh/model/OCR được ghi riêng; hai lỗi liên tiếp dừng các ảnh còn lại.

- Lượt chính: 29 ảnh thực sự chạy OCR, 1 ảnh dùng cache từ smoke test; tổng inference 12,4665 giây, trung vị 0,3274 giây/ảnh, lớn nhất 2,346 giây.
- Xử lý mẫu 12,5063 giây, chưa gồm import 0,8979 giây và khởi tạo model 0,842 giây. Đây là số đo một lượt, chưa phải benchmark throughput ổn định.
- RAM cao nhất của tiến trình 705,19 MiB; model 6.533.062 byte, Docker image khoảng 2,31 GB. Kích thước model không phải kích thước runtime.
- Chạy lại cùng mẫu/cấu hình: 30/30 cache hit, không inference lại; text và vùng chữ giữ nguyên. Cache khóa theo hash ảnh, model, phiên bản và cấu hình.
- 12 unit test pass trong Docker: chọn mẫu, bảo toàn input, kiểm hash, phân biệt rỗng/lỗi, schema vùng chữ, escape HTML, cache và dừng sau lỗi liên tiếp.

Kiểm tra tay một số ảnh thấy đọc được ý chính ở tiêu đề rõ, nhưng dấu tiếng Việt vẫn sai; chữ nhỏ, chữ cách điệu, logo và chữ xoay có thể thành nhiễu. Ví dụ thumbnail xe buýt điện đọc được nội dung về Daewoo và VinFast nhưng sai nhiều dấu. Ở lượt Paddle ban đầu chưa có bản chép tay để đo CER/WER hoặc so sánh VietOCR/Tesseract. Điểm engine không phải xác suất đúng đã được hiệu chuẩn. Lượt VietOCR tiếp theo được ghi riêng bên dưới.

## Cách chạy lại

Từ thư mục `experiments/ocr`, build image:

```sh
docker build -t thesis-ocr:ppocrv6-tiny-cpu .
```

Chạy test:

```sh
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  --tmpfs /tmp:rw,size=128m,mode=1777 \
  --mount "type=bind,src=$PWD,dst=/work,readonly" -w /work \
  -e PYTHONDONTWRITEBYTECODE=1 --entrypoint python \
  thesis-ocr:ppocrv6-tiny-cpu -m unittest discover -s tests -v
```

Chạy với ảnh/model đã chuẩn bị; dùng thư mục output mới mỗi lượt:

```sh
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  --cpus 2 --memory 2g --memory-swap 3g \
  --tmpfs /tmp:rw,size=512m,mode=1777 \
  --mount "type=bind,src=$PWD,dst=/work" -w /work \
  -e HOME=/tmp -e PADDLE_PDX_CACHE_HOME=/tmp/paddlex \
  -e PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True \
  -e PYTHONDONTWRITEBYTECODE=1 thesis-ocr:ppocrv6-tiny-cpu \
  --sample data/sample-20261105/sample.json --models data/models \
  --output "output/run-$(date +%Y%m%dT%H%M%S)"
```

Mặc định tái dùng cache. Muốn đo inference lại, chỉ định `--cache` tới một thư mục mới. Không cần xóa cache cũ.

## Trách nhiệm các file

- `prepare.py select`: chọn manifest từ raw JSONL bằng thư viện chuẩn.
- `prepare.py export`: đọc đúng object đã chọn qua SDK S3 của container scraper hiện có; kiểm kích thước/hash. Không ghi object và không xuất credentials.
- `prepare.py models`: tải ba file inference của mỗi model chính thức trên Hugging Face, ghim revision/checksum vào manifest. Chỉ bước chuẩn bị này cần mạng.
- `main.py`: kiểm hash, OCR/cache, xuất JSONL, thống kê và HTML đối chiếu. Giữ nguyên ảnh và caption gốc.
- `tests/test_ocr.py`: test cơ chế bằng engine giả; kết quả model thật được kiểm tra riêng qua lượt 30 ảnh.

## Nguồn model

- [PP-OCRv6](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/algorithm/PP-OCRv6/PP-OCRv6.en.md).
- [Detector tiny](https://huggingface.co/PaddlePaddle/PP-OCRv6_tiny_det), [recognizer tiny](https://huggingface.co/PaddlePaddle/PP-OCRv6_tiny_rec).
- [Cấu hình pipeline OCR](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/pipeline_usage/OCR.en.md).

## Đối chiếu VietOCR ngày 05/11/2026

Mở trang Paddle / VietOCR cạnh nhau (`experiments/ocr/output/vietocr-sample-20261105/review.html`; generated local artifact), summary (`experiments/ocr/output/vietocr-sample-20261105/summary.json`; generated local artifact), đánh giá từng dòng (`experiments/ocr/output/vietocr-sample-20261105/evaluation.json`; generated local artifact).

Kiểm tra trực tiếp dictionary của checkpoint `PP-OCRv6_tiny_rec` đang dùng cho thấy thiếu nhiều ký tự tiếng Việt như `ư`, `ạ`, `ầ`, `ệ`, `ọ`, `ộ`, `ờ`, `ủ`, `ứ`, `ự`; không có ký tự dấu tổ hợp để bù lại. Vì vậy, vấn đề không chỉ là ảnh khó đọc hoặc model nhỏ. Không sửa dictionary tùy tiện vì phải khớp trọng số đã huấn luyện.

Lượt mới dùng VietOCR `vgg_seq2seq` đọc lại đúng các vùng chữ đã lưu từ Paddle, tổng 471 vùng trên cùng 30 ảnh. Không chạy lại detector hoặc chọn ảnh mới, không sửa caption. Crop được chỉnh phối cảnh theo 4 góc và xoay vùng chữ đứng theo quy ước Paddle; không lưu thêm ảnh crop. Cả hai kết quả và vị trí vùng chữ được giữ để review.

- VietOCR từ [repository chính thức](https://github.com/pbcquoc/vietocr), commit `fe8c3a7fc714aec57ab81cec844eb3adf0c1636c`; config và trọng số từ địa chỉ tác giả công bố.
- Kiểm tra đủ alphabet tiếng Việt trước khi khởi tạo. Config CPU, greedy decoding, tắt tải trọng số backbone; chỉ dùng checkpoint OCR local. Không dùng LLM sửa kết quả.
- Docker dùng `torch==2.15.0+cpu`, `torchvision==0.29.2+cpu`; không cài CUDA. Cài phần runtime cần dùng của VietOCR, không cài các dependency chỉ phục vụ huấn luyện. Phiên bản đầy đủ ở `output/environment-vietocr.txt`.
- Trọng số VietOCR 89.575.371 byte (~89,6 MB). Image thử nghiệm ~3,53 GB, tái dùng các layer của image Paddle cũ; đây không phải kích thước model hoặc một image deployment đã tối ưu.

Kết quả: 24 ảnh có chữ, 6 ảnh không có vùng chữ đầu vào nên không được cải thiện bằng cách đổi recognizer. Không có lỗi inference. Lượt chính nhận dạng mới 23 ảnh, 1 ảnh dùng cache smoke test, 6 ảnh không gọi recognizer: tổng recognition 27,1897 giây; toàn bộ xử lý mẫu 27,3316 giây, chưa gồm import 2,3659 giây và tải model 1,1187 giây. RAM tiến trình cao nhất 871,7 MiB. Số đo này chỉ gồm bước đọc vùng chữ đã có, không bao gồm detector Paddle chạy đồng thời.

Tao chép lại bằng mắt 14 dòng ở 4 ảnh trước khi chạy VietOCR, lưu tại [reference-regions-20261105.json](reference-regions-20261105.json). Đây là nhãn tạm do agent đọc, cần người dùng kiểm tra; là các vùng chữ tiếng Việt được chọn để chẩn đoán, không phải benchmark đại diện. CER chuẩn hóa NFC, không phân biệt hoa/thường, gộp khoảng trắng nhưng giữ dấu và dấu câu; tổng 362 ký tự tham chiếu:

| Bộ đọc chữ | Số lỗi ký tự | CER trên 14 dòng |
| --- | ---: | ---: |
| Paddle tiny | 55 | 15,19% |
| VietOCR seq2seq | 24 | 6,63% |

Ví dụ cả 4 dòng tin xe buýt điện được VietOCR đọc đúng theo nhãn tạm. Tuy nhiên có dòng nhỏ bị thêm từ như `Nha`, `thuy`, `nghiệt`; tên riêng/dấu vẫn có thể sai, chữ Trung không được hỗ trợ và có thể thành chuỗi Latin vô nghĩa. CER giảm trên mẫu này không có nghĩa toàn bộ OCR đạt độ chính xác 93,37%. Chưa chốt engine production hoặc đưa tự động toàn bộ OCR vào embedding.

21 test pass trong Docker sau khi bổ sung test crop, alphabet, giới hạn tải, cache, CER và so sánh. Unit test dùng recognizer giả; lượt thực tế dùng model thật. Kiểm tra riêng raw baseline/ảnh không đổi và cache không nhận dạng lại.

Chạy lại trong thư mục experiment:

```sh
docker build -f Dockerfile.vietocr -t thesis-ocr:vietocr-cpu .

docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  --cpus 2 --memory 2g --memory-swap 3g \
  --tmpfs /tmp:rw,size=256m,mode=1777 \
  --mount "type=bind,src=$PWD,dst=/work" -w /work \
  -e HOME=/tmp -e TORCH_HOME=/tmp/torch \
  thesis-ocr:vietocr-cpu \
  --output "output/vietocr-$(date +%Y%m%dT%H%M%S)" \
  --labels reference-regions-20261105.json
```

`prepare_vietocr.py --output data/vietocr-model` chuẩn bị model có mạng trước khi chạy offline. `compare_vietocr.py` nhận `--baseline`, `--sample`, `--model`, `--cache`, `--limit` khi cần đổi input. Cùng lệnh test ở trên, thay image bằng `thesis-ocr:vietocr-cpu` để chạy đủ 21 test. Model và toàn bộ artifact local vẫn được giữ; chưa tích hợp production.

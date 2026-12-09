# Quy trình preprocessing thử nghiệm

> Historical research/design note, preserved during the 2026-12-08 documentation consolidation. Its dated observations and proposals are not current runtime defaults. Use the [documentation index](../../README.md) for implementation guides.

## 1. Mục đích và phạm vi

Chuẩn bị văn bản cho embedding và BERTopic từ bản export JSONL của bốn nguồn Threads, TikTok, YouTube và News. Thực hiện trong [notebook](../../experiments/bertopic/bertopic.ipynb), chưa tích hợp service processor, Spark, backend hoặc MongoDB.

Không dùng LLM/OCR, không tự nhận diện và xóa quảng bá, không viết lại nội dung, không xóa stop words trước embedding và không lọc theo lượt xem hay tương tác. Không giới hạn đầu vào vào tám chủ đề mong đợi. Giữ nguyên file raw, timestamps, metrics và tham chiếu ảnh.

## 2. Tạo mẫu để kiểm tra nhanh

Bản đầy đủ nằm tại `experiments/bertopic/data/kafka-dataset-20261104T133331Z/raw-posts.jsonl`, gồm 66.817 observation. Notebook mặc định dùng `data/samples/raw-posts.sample-2000.jsonl`: lấy ngẫu nhiên tối đa 500 record mỗi nguồn bằng reservoir sampling, seed 42, sau đó giữ thứ tự xuất hiện trong file gốc. Không lấy các dòng đầu vì có thể chỉ chứa một nguồn.

Sample giữ nguyên object raw. File manifest ghi cách lấy mẫu, seed, số lượng từng nguồn và SHA-256 của input/output. Không ghi đè sample đã tồn tại; chọn đường dẫn mới khi cần tạo lại. Notebook kiểm tra checksum sample trước khi dùng. Để kiểm tra nhanh chỉ đọc sample đã có; checksum input đầy đủ được ghi lúc tạo mẫu, không tính lại ở mỗi lần chạy.

Đây là mẫu observation cân bằng nguồn để kiểm tra kỹ thuật, không phản ánh tỷ trọng tự nhiên và không bảo đảm đủ tám chủ đề. Observation mới nhất được chọn trong sample, không nhất thiết là mới nhất trong toàn bộ dataset. Không dùng sample ngẫu nhiên này để đánh giá diễn biến trend theo thời gian.

## 3. Các bước xử lý

1. Đọc JSONL và giải mã event. JSON lỗi được báo kèm dòng; lỗi dữ liệu không bị bỏ qua âm thầm. Notebook vẫn hỗ trợ JSON/CSV và data phẳng để thử nghiệm bên ngoài.
2. Với event có `schema_version`, kiểm tra phiên bản 2, danh tính, content, kiểu title/text/tags và timestamps có múi giờ. Đây là kiểm tra cốt lõi phục vụ thí nghiệm, chưa thay thế validator đầy đủ của contract. Bản raw không bị sửa.
3. Loại event phát lại theo `event_id`. Gom observation theo `(source, external_id)`; chọn bản có `collected_at` mới nhất, dùng thứ tự input để phá hòa. Giữ các observation không phát lại trong `observations`. Với file ngoài thiếu ID, dùng hash text chuẩn hóa làm danh tính tạm.
4. Chuẩn hóa Unicode NFC, ký tự điều khiển không hiển thị thuộc nhóm Cc và khoảng trắng; giữ đoạn văn, dấu tiếng Việt, emoji, số, phủ định, URL và nội dung quảng bá. Không loại các ký tự nối emoji.
5. Ghép title và text, không lặp hai field giống nhau sau chuẩn hóa. Bổ sung tags đã thu thập nếu hashtag tương ứng chưa có trong text. Khi đặt `TEXT_FIELDS`, chỉ dùng những field được chỉ định.
6. Chỉ chuyển HTML thành text khi người chạy đã xác nhận và khai báo field trong `HTML_TEXT_FIELDS`; mặc định danh sách này rỗng. Khi được khai báo, giải mã entity, giữ ranh giới đoạn và bỏ script/style. Không tự suy đoán HTML theo nguồn hoặc ký tự `<`.
7. Không đưa text rỗng vào embedding; vẫn giữ raw trong file đầu vào. Giữ mọi text không rỗng ở cấu hình mặc định `MIN_TEXT_CHARS=1`. Ngưỡng 24 ký tự chỉ phục vụ báo cáo bài ngắn, không thêm flag và không tự loại bài. Nếu chủ động tăng `MIN_TEXT_CHARS`, đó là một thí nghiệm lọc riêng và số loại được báo rõ.
8. Giữ riêng các item khác ID dù text giống nhau. Thống kê text giống hệt giữa các document trong từng nguồn; không gộp ngữ nghĩa. `DEDUPLICATE_TEXT=False` mặc định.

Đây là quy trình dùng chung dựa trên contract thống nhất; chưa cần bốn pipeline riêng. Có thể bổ sung xử lý theo loại nội dung khi xuất hiện yêu cầu đã được kiểm chứng. Không suy ra thêm nội dung quote/repost mà scraper chưa thu được.

## 4. Kết quả và kiểm tra

Mỗi lượt chạy lưu dưới `experiments/bertopic/output/<run-id>/`:

- `input_documents.jsonl`: document, danh tính, metadata, `raw_record` được chọn và `observations`. Không ghi các field dẫn xuất trở lại event raw.
- `preprocessing.json`: phiên bản xử lý, số input/event phát lại/observation lặp/bài rỗng/bài bị lọc/document, số bài ngắn và độ dài theo ký tự. Thống kê nghi trùng text chỉ để quan sát.
- `preprocess_examples.jsonl`: tối đa năm ví dụ trước–sau mỗi nguồn, ưu tiên trường hợp thay đổi. Ví dụ này không phải bản diff đầy đủ mọi record.

Khi chạy đến cell embedding, báo cáo bổ sung số document vượt giới hạn token của model. Model vẫn cắt input theo giới hạn hiện có; notebook chưa chia đoạn hoặc OCR. Không coi bài ngắn là thiếu ý nghĩa và không coi bài dài là đã được model đọc hết.

Cache embedding phụ thuộc nội dung/thứ tự document và cấu hình model. Text thay đổi sẽ đổi cache key; giữ cache và kết quả cũ để đối chiếu. `MIN_CLUSTER_SIZE=20` mặc định dành cho sample; kết quả không so trực tiếp với lần chạy toàn bộ dùng 500.

Kiểm tra gồm unit test các helper thực tế trong notebook, chạy sample, đọc số đếm và mẫu trước–sau. Số topic hoặc outlier giảm không tự chứng minh chất lượng tốt hơn. Lựa chọn observation hiện mang tính hồi cứu; chưa có mốc cutoff để đánh giá lịch sử, chưa có quyết định về lưu trữ item bị loại trong hệ thống thật.

## 5. Chạy lại

Trong thư mục `experiments/bertopic`, mở `bertopic.ipynb` và chạy các cell theo thứ tự. Mặc định sample được tạo khi chưa tồn tại. Đổi `DATA_PATH = FULL_DATA_PATH` để dùng toàn bộ dữ liệu; tự chọn lại cấu hình clustering phù hợp trước khi chạy.

Chỉ kiểm tra preprocessing thì dừng sau phần 3 của notebook, nơi đã lưu input, báo cáo và ví dụ. Phần tiếp theo mới nạp model, embedding và clustering. Dataset/sample/output được bỏ qua bởi Git; cần giữ riêng cùng manifest để tái lập.

## 6. Kết quả kiểm tra ngày 05/11/2026

31 unit test pass trong Docker. Notebook chạy toàn bộ trên sample trong 155 giây, container thoát mã 0. Từ 2.000 record tạo 1.996 document: một observation lặp cùng item và ba item rỗng; giữ đủ 18 document ngắn dưới 24 ký tự. Kiểm tra checksum xác nhận file gốc không thay đổi; raw và lịch sử observation trong output khớp sample.

Run `output/20261105T093926411684Z-1a9b34ee` có báo cáo và 20 ví dụ trước–sau. Bản notebook có output nằm tại `output/executed-20261105T093854Z/bertopic.executed.ipynb`. MiniLM có giới hạn 128 token, 534 document vượt giới hạn này. Gom cụm thử tạo 30 topic và 349 outlier với kích thước cụm tối thiểu 20; đây chỉ là kiểm tra luồng thực thi, chưa đánh giá độ đúng hoặc cải thiện so với baseline.

# Tóm tắt phương pháp phát hiện và phân tích trend

## 1. Mục tiêu

Hệ thống phát hiện các topic đang tăng rõ rệt về mức độ thảo luận trong tập nguồn công khai được giám sát trên Threads, TikTok, YouTube và RSS. Kết quả chỉ phản ánh phạm vi data hệ thống thu thập được, không đại diện cho toàn bộ Internet hoặc toàn bộ người dùng của từng nền tảng.

Một nhóm nội dung giống nhau về ngữ nghĩa mới chỉ là một topic. Topic chỉ được xác nhận là trend khi có bằng chứng cho thấy mức độ quan tâm đang tăng hoặc lan rộng qua nhiều nguồn độc lập trong các cửa sổ thời gian có thể so sánh. Vì vậy, một bài có tương tác cao, một cụm lớn tại một thời điểm hoặc nhiều bài từ cùng một tài khoản đều chưa đủ để kết luận có trend.

## 2. Data đầu vào

Mỗi scraper chuẩn hóa data nguồn về cùng một cấu trúc trước khi gửi vào Kafka. Các trường chính gồm:

- định danh nội dung và nguồn;
- nội dung chữ, tiêu đề, hashtag hoặc thẻ nội dung nếu có;
- thời điểm đăng và thời điểm thu thập;
- định danh tác giả, channel hoặc tòa soạn;
- các chỉ số tương tác quan sát được;
- cách item được phát hiện từ nguồn seed hoặc tìm kiếm mở rộng.

Mỗi item được nhận diện bằng cặp `source` và `external_id`. Khi thu thập lại cùng một item, hệ thống giữ các snapshot chỉ số theo thời gian thay vì tạo item mới hoặc ghi đè lịch sử. `published_at` được dùng để xếp bài vào cửa sổ thời gian; `metrics.observed_at` được dùng để đo thay đổi tương tác.

Giá trị không thu thập được phải giữ là `null`, không tự đổi thành `0`. Quy tắc này giúp hệ thống phân biệt giữa hoạt động thực sự bằng không và data chưa quan sát được do thiếu quyền, thiếu quota hoặc lỗi nguồn.

## 3. Quy trình phát hiện trend

```mermaid
flowchart LR
    A[Thu thập post từ nguồn seed] --> B[Chuẩn hóa và loại trùng]
    B --> C[Biểu diễn ngữ nghĩa và gom cụm]
    C --> D[Xác định topic]
    D --> E[Tìm kiếm mở rộng theo topic]
    E --> F[So khớp post liên quan]
    F --> G[Đếm nguồn độc lập]
    G --> H[Đánh giá topic theo thời gian]
    H --> I[Theo dõi vòng đời trend]
```

Quy trình gồm các bước chính:

1. Thu thập post từ danh sách tài khoản, channel và nguồn tin ban đầu.
2. Chuẩn hóa data, loại bản ghi trùng và làm sạch nội dung.
3. Biểu diễn nội dung theo ngữ nghĩa và gom cụm để tìm các topic đang được đề cập.
4. Tìm kiếm mở rộng theo topic, sau đó giữ lại các kết quả thực sự liên quan.
5. Đếm số tác giả, channel hoặc tòa soạn độc lập; đồng thời phân biệt nguồn seed với nguồn được phát hiện thêm.
6. Tạo observation theo từng cửa sổ thời gian để đo số post mới, mức tăng so với lịch sử và độ lan rộng.
7. Tạo hoặc cập nhật trend, sau đó tiếp tục theo dõi cho đến khi trend kết thúc.

Topic được đánh giá thành `INSUFFICIENT_DATA`, `LOW_POTENTIAL`, `STABLE_TOPIC` hoặc `POTENTIAL_TOPIC`. Topic có tiềm năng mới tạo một trend ở trạng thái `CANDIDATE`. Khi có đủ bằng chứng tăng trưởng, trend chuyển sang `RISING`, sau đó có thể đi qua `PEAKED`, `FALLING`, `ENDED` và `ARCHIVED`. Candidate không phát triển sẽ chuyển sang `DISMISSED`.

Nếu data hoặc độ phủ chưa đủ, hệ thống giữ kết quả là chưa xác định và chờ lần quan sát sau. Thiếu data không được diễn giải thành không có hoạt động hoặc thành tín hiệu suy giảm.

## 4. Cách đánh giá và phân tích trend

Mỗi lần quan sát sử dụng ba nhóm tín hiệu chính:

- mức bùng lên: số post mới của topic so với mức hoạt động thường thấy trong các cửa sổ lịch sử;
- đà tăng: thay đổi số post mới so với cửa sổ ngay trước;
- độ lan rộng: mức phân tán bài viết qua nhiều nguồn độc lập và tỷ lệ nguồn nằm ngoài danh sách seed.

Công thức TrendScore thử nghiệm là:

$$
\operatorname{TrendScore}_t=100\left(w_BB_t+w_VV_t+w_SS_t\right)
$$

Trong đó `B_t` biểu diễn mức bùng lên so với nền, `V_t` biểu diễn đà tăng và `S_t` biểu diễn độ lan rộng qua các channel. TrendScore dùng để hỗ trợ xếp hạng và giải thích diễn biến tại từng thời điểm; điểm không phải xác suất topic là trend và không được dùng làm căn cứ duy nhất để chuyển trạng thái.

Ngoài điểm số, hệ thống lưu evidence gồm số post mới, số nguồn độc lập, phạm vi nền tảng, tỷ lệ nguồn ngoài seed, biến động tương tác và độ phủ thu thập. Chuỗi observation giúp phân biệt topic đang tăng với topic phổ biến ổn định, nhận biết giai đoạn đạt đỉnh hoặc suy giảm, và phát hiện một đợt bùng lên mới của topic cũ.

## 5. Đánh giá tính khả thi

Phương pháp có tính khả thi ở mức triển khai thử nghiệm vì sử dụng data có thể thu thập và chuẩn hóa từ các nguồn mục tiêu, đồng thời tách rõ hai bài toán: gom cụm để nhận diện topic và phân tích theo thời gian để xác nhận trend. Việc lưu lịch sử item, snapshot chỉ số và observation cho phép kiểm tra lại nguyên nhân của từng kết quả thay vì chỉ đưa ra một nhãn cuối cùng.

Các thành phần có thể triển khai theo từng giai đoạn: thu thập và chuẩn hóa data, gom cụm topic, tìm kiếm mở rộng, theo dõi theo cửa sổ thời gian, sau đó mới hiệu chỉnh TrendScore và các ngưỡng trạng thái. Hệ thống vẫn có thể đánh giá bằng số post và số nguồn độc lập khi một nền tảng không cung cấp đầy đủ chỉ số tương tác.

Tuy nhiên, công thức, trọng số, độ dài cửa sổ, mức nền và ngưỡng chuyển trạng thái hiện mới là thiết kế thử nghiệm. Các tham số này phải được kiểm chứng trên data thực tế và so sánh với đánh giá thủ công trước khi được xem là kết quả cuối cùng. Rủi ro chính nằm ở độ phủ không đồng đều giữa các nguồn, giới hạn API hoặc quota, thay đổi cấu trúc trang và khả năng ghép cùng một topic qua nhiều batch.

Tóm lại, hệ thống có thể xây dựng và kiểm thử theo hướng tăng dần. Tính khả thi không phụ thuộc vào việc thu thập toàn bộ Internet, mà phụ thuộc vào khả năng duy trì một tập nguồn đủ ổn định, lưu đúng lịch sử quan sát và hiệu chỉnh các quy tắc trên data thực tế.

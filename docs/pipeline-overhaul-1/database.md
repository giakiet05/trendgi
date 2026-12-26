# Database

> 23/12/2026. **Đã chốt**, đã code trên nhánh `refactor/pipeline-overhaul-1` (24/12/2026). Mục 16 của [checklist](checklist.md).

**Tóm tắt.** Giữ MongoDB. Không gộp các bảng bài viết. Bỏ hai bảng nội dung và số liệu riêng của trend, không chép "bài thuộc topic nào" theo từng run nữa, và chi tiết của run thật tự xóa sau 7 ngày. Từ 44 còn 43 bảng, trong đó 12 bảng chính.

## 1. Đang chạy thế nào

![Dung lượng và quan hệ hiện tại](images/database-current.png)

Database local 6,2 GB (23/12/2026). `run_documents`, `topic_assignments` và `run_cluster_maps` chiếm 82%, vì chép lại dữ liệu theo từng run và không tự dọn. Máy local có 1.368 run, phần lớn là chạy thử, nên nặng hơn prod ở phần này.

Hai điểm nghẽn khác: `trends` có 49 trường vì vừa giữ số liệu vừa giữ nội dung; "bài thuộc topic nào" nằm ở cả `topic_assignments` lẫn `content_items`.

## 2. Hướng mới (đã chốt)

![ERD mới, chỉ gồm trường lõi](images/database-erd-proposed.png)

![Hành trình một bài qua các bảng](images/data-journey-proposed.png)

| Bảng | Thay đổi |
|---|---|
| `content_items` | Bỏ `topic_membership` |
| `item_documents` | Vẫn giữ mỗi phiên bản luật làm sạch một dòng; bỏ kết quả tách từ và các trường ghi lại quá trình làm sạch |
| `topic_assignments` | Mỗi bài một dòng trong mỗi `namespace`, thay vì một dòng mỗi run |
| `run_documents` | Thêm `topic_id` để vẫn xem được kết quả nối topic của từng run; tự xóa sau 7 ngày |
| `run_clusters`, `run_cluster_maps` | Tự xóa sau 7 ngày, trừ run được ghim |
| `topics` | Thêm `subject`, `matter`, bài neo; bỏ khóa tên, từ khóa cụm, nhãn sự kiện/chủ đề chung và vài trường tạm |
| `topic_analyses` | Nhận diễn biến, cảm xúc, rủi ro; bỏ các nhãn không còn hỏi LLM và các con số % |
| `topic_observations` | Nhận lịch sử của trend qua `trend_id`, trạng thái và hướng tăng/giảm |
| `trends` | Còn khoảng 20 trường số liệu và trạng thái |
| `trend_observations`, `trend_analyses` | **Bỏ** |
| `topic_checks` | **Mới** (24/12/2026): mỗi lần [bước review](review-topics.md) hỏi LLM là một dòng |

Các bảng khác giữ nguyên.

## 3. Luật bắt buộc

- **Topic đang có trend mở thì run nào cũng phải có một dòng `topic_observations`,** kể cả khi không có bài mới. Thiếu dòng thì biểu đồ hổng và đếm sai số run liền dưới 20 bài.
- **Chỉ tự xóa chi tiết của run thật.** Run chạy thử giữ tới khi người dùng xóa đợt đó, vì các công cụ phát lại đọc `run_documents` và `run_clusters`.
- **Khi so cụm với topic, chỉ tính bài của topic còn trong cửa sổ 7 ngày.** `topic_assignments` mới giữ mọi bài từ trước tới nay; tính hết thì topic càng già càng khó đạt mức 25%.
- **Gỡ hoặc gộp topic không xóa dòng nào.** Topic mang `removed` (lý do, topic nhận, lần kiểm tra); bài, trend và diễn biến được chuyển đi mang mã lần kiểm tra để khôi phục đúng chỗ cũ.
- **Chạy lại một run phải ra đúng kết quả cũ.** Bản gắn topic trước run phải khôi phục được trước khi ghi lại.

## 4. Mất gì

- Sau 7 ngày không mở lại được danh sách bài và cụm của một run thật.
- Không còn biết một bài từng thuộc topic nào trước đó, ngoài 7 ngày gần nhất.
- Trend không còn tên, tóm tắt hay các đợt sóng riêng; giao diện đọc từ topic.

## 5. Vì sao giữ MongoDB

- Dữ liệu gốc từ 5 nguồn có cấu trúc khác nhau.
- Pipeline chủ yếu ghi hàng loạt và đọc theo ID; server chỉ có 7 chỗ nối bảng.
- Có sẵn sharding để chia dữ liệu ra nhiều máy. Hiện chạy một máy, **chưa thử sharding**.

Postgres hợp hơn về khóa ngoại và truy vấn nối bảng, nhưng đổi phải viết lại 73 file với khoảng 450 lệnh đọc ghi và chuyển dữ liệu prod. Không vấn đề nào đang gặp mà chỉ Postgres giải quyết được. Nếu vẫn muốn đổi thì tách thành đợt riêng, sau khi pipeline mới chạy ổn.

Bảng tăng mãi, quá nặng hoặc được tìm riêng thì để collection riêng; dữ liệu ít, có giới hạn, hay đọc cùng nhau thì lồng vào.

## 6. Khi code

- Server, trang admin và trang public đang đọc tên, diễn biến, đợt sóng và điểm của trend; phải sửa cùng lúc.
- `title_override` của trend là dữ liệu người dùng nhập, phải đối chiếu với `name_override` của topic trước khi bỏ.
- Sao lưu trước khi chuyển dữ liệu prod.

## 7. Chưa chốt

- Topic và trend cũ: lưu trữ chỉ để xem, hay chuyển đổi.
- Điểm trend (`score`): tính lại theo công thức mới, hay bỏ và xếp theo số bài 24 giờ.

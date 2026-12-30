# Làm sạch và ghép văn bản

> Thiết kế ngày 23/12/2026. **Đang chạy trên `dev`.** Bước trong pipeline: `BUILD_DOCUMENTS`.

**Tóm tắt.** Bước này gộp tiêu đề, nội dung và hashtag của mỗi bài thành một văn bản sạch để máy so nghĩa. Giữ nguyên luật làm sạch và cách ghép; đổi ba chỗ để không làm và không lưu thứ không dùng. Không gọi LLM.

## 1. Trước đại tu

![Luồng làm sạch trước đại tu](images/build-documents-current.png)

## 2. Điểm nghẽn

Đo trên bộ 66k sau khi áp luật 7 ngày của [bước lưu bài](store-observations.md), còn 24.045 bài:

| Lý do bị loại | Số bài |
|---|---|
| Bài trả lời trên Threads | 1.050 |
| Dưới 6 từ | 639 |
| Bot (Meta AI trên Threads) | 499 |
| Dưới 24 ký tự | 314 |
| Rỗng | 44 |
| **Tổng, một bài có thể dính nhiều lý do** | **2.078 (8,6%)** |

- **Bài bị loại vẫn được lưu văn bản,** dù không bước nào phân tích.
- **Tách từ tốn nhất.** Tính bằng một luồng: khoảng 35 giây (ước từ 1.500 bài mẫu), còn làm sạch và ghép 5 giây. Chưa tính thời gian đọc ghi database.
- **Nội dung không đổi vẫn làm lại.** Trên prod mỗi bài được cào trung bình 4,6 lần.

## 3. Hướng mới (đã chốt)

![Luồng làm sạch mới](images/build-documents-proposed.png)

1. **Bỏ sớm hơn.** Bot và bài trả lời Threads bỏ từ bước lưu bài. Bài rỗng hoặc quá ngắn thì không lưu văn bản.
2. **Bỏ hẳn tách từ.** Cụm không còn từ khóa đếm sẵn. Khi tắt LLM, tên tạm của topic lấy tiêu đề của bài gần tâm cụm nhất.
3. **Nội dung không đổi thì bỏ qua,** không ghi lại.

**Tách từ là gì?** Máy tách tiếng Việt theo khoảng trắng thì "người dân" thành "người" và "dân". Tách từ nối lại thành `người_dân`, `xếp_hàng` để đếm từ khóa cho đúng. Nó chỉ phục vụ việc **đếm từ** (TF-IDF); việc **so nghĩa** bằng vector dùng văn bản thường, không cần tách từ. Gom cụm và nối topic mới không dùng TF-IDF nữa.

## 4. Lệch so với đề cương

Đề cương ghi có lọc bài "không đạt ngưỡng tương tác". Hiện không có và **không thêm**: bài vừa đăng luôn ít tương tác nên lọc sẽ làm phát hiện trend chậm đi, còn báo không có số tương tác. Khóa luận ghi đây là điều chỉnh.

## 5. Các điểm phải lo khi code

> Danh sách lúc thiết kế, giữ làm hồ sơ.

- Bài từng đủ dài, lần cào sau bị sửa thành quá ngắn, thì phải xóa văn bản cũ.
- "Không đổi" phải tính cả hashtag quen tay của kênh và phiên bản luật làm sạch, không chỉ bài gốc.
- Hashtag quen tay đang tính từ mọi bài đã lưu của kênh. Bỏ bài quá 7 ngày thì kênh ít bài có thể chưa đủ 5 bài để nhận ra.
- Gỡ hết chỗ đang đọc từ khóa: gom cụm, nối topic, chọn bài, bản đồ cụm, và prompt phân tích topic (đang gửi kèm từ khóa của cụm). Prompt không có từ khóa chưa chạy thử lần nào.
- Bài không có tiêu đề (Threads, TikTok) thì tên tạm lấy câu đầu của nội dung.

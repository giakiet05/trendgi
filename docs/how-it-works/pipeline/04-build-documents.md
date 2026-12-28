# 4. Làm sạch và ghép văn bản (`BUILD_DOCUMENTS`)

**Tóm tắt.** Mỗi bài thành một đoạn văn bản sạch gồm tiêu đề, nội dung và hashtag. Phần lặp lại ở mọi bài của kênh được bỏ, vì nó làm các bài khác chuyện trông giống nhau.

## 1. Vào và ra

| | |
|---|---|
| **Nhận** | Các bài vừa lưu ở [bước 2](02-store-observations.md) |
| **Trả** | Mỗi bài dùng được có một văn bản sạch |
| **Ghi vào** | `item_documents` |
| **LLM** | Không |

## 2. Ví dụ thật

Một video YouTube về U-17 World Cup, từ 507 ký tự còn 243:

| Trước | Sau |
|---|---|
| U17 Italy đấu Tây Ban Nha: Chung kết World Cup lịch sử, đội thắng lần đầu lên ngôi | Giữ |
| Nguồn ảnh: https://dantri.com.vn/the-thao/… | **Bỏ** |
| U17 Italy và U17 Tây Ban Nha gặp nhau trong trận chung kết U17 World Cup 2026. Cả hai đều chưa từng vô địch giải đấu… | Giữ |
| Nguồn: https://dantri.com.vn/the-thao/… | **Bỏ** |
| Hashtag: giaitri, tintuc, vanhoa | **Bỏ** |

## 3. Cách chạy

![Làm sạch và ghép văn bản](images/04-build-documents.png)

- **Ô 1.** Kênh nào cũng có hashtag dán vào mọi bài, ví dụ tên kênh. Giữ lại thì các bài của cùng kênh tụ thành cụm dù nói chuyện khác nhau.
- **Ô 2.** Bài cào nhiều lần thì lấy nội dung ở lần mới nhất.
- **Ô 4.** Mỗi bài được cào nhiều lần nhưng nội dung ít khi đổi, nên phần lớn chỉ cần giữ bản cũ.

## 4. Các con số

Đều là hằng số trong code, đổi thì phải xử lý lại bài cũ.

| Số | Ý nghĩa |
|---|---|
| 24 ký tự, 6 từ | Ngắn hơn thì không đủ nghĩa để so |
| 1.450 ký tự | Độ dài tối đa đưa vào model vector |
| 50%, 5 bài | Khi nào một hashtag là quen tay |

## 5. Vì sao làm vậy

- **Bài quá ngắn gây nhiễu.** "Hay quá" giống với mọi chuyện. Trên bộ 66k, tính cả bot và bài trả lời thì bị loại 2.078 trên 24.045 bài (8,6%).
- **Không tách từ tiếng Việt.** Model vector đọc thẳng văn bản thường. Tách từ chỉ cần khi đếm từ khóa, mà pipeline không đếm.
- **Không lọc theo lượt tương tác,** dù đề cương có nhắc. Bài vừa đăng luôn ít tương tác, lọc thì phát hiện trend chậm đi. Báo thì không có số này.

## 6. Giới hạn

- Có bài vẫn sót địa chỉ tòa soạn hoặc đường kẻ trang trí, vì luật chỉ bắt được mẫu quen.
- Lời nói trong video và chữ trong ảnh không được dùng khi scraper không lấy.

## 7. Hội đồng có thể hỏi

**Sao không tách từ, bỏ từ dừng như xử lý tiếng Việt thông thường?** Các bước đó dành cho cách đếm từ. Model e5 học trên câu đầy đủ, cắt bớt từ thì mất nghĩa.

**Bỏ hashtag có mất thông tin không?** Chỉ bỏ hashtag chung và hashtag kênh nào cũng dán. Hashtag nói về sự kiện vẫn giữ.

## Code

- [build_documents.py](../../../apps/processor/src/trend_processor/steps/build_documents.py)
- [cleaning.py](../../../apps/processor/src/trend_processor/preprocessing/cleaning.py): luật làm sạch
- [compose.py](../../../apps/processor/src/trend_processor/preprocessing/compose.py): cách ghép

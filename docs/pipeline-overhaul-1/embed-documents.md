# Đổi văn bản thành vector

> Thiết kế ngày 23/12/2026. **Đang chạy trên `dev`.** Bước trong pipeline: `EMBED_DOCUMENTS`.

**Tóm tắt.** Mỗi bài thành một vector 1.024 số, bài gần nghĩa thì vector gần nhau. Giữ model e5-large trên GPU của Modal. Thay đổi duy nhất: gửi **4 lượt cùng lúc** thay vì lần lượt. Không gọi LLM. Mặc định chạy một máy; dữ liệu quá sức một máy thì chia bằng Spark.

## 1. Trước đại tu

![Luồng trước đại tu](images/embed-documents-current.png)

Mỗi lượt gửi 1.024 bài, chờ nhận kết quả và lưu xong mới gửi lượt kế. Văn bản và model không đổi thì dùng lại vector cũ.

## 2. Điểm nghẽn

Luôn chỉ có một GPU làm việc. Số đo từ các run đã lưu ở database local:

| Trường hợp | Bài phải làm mới | Thời gian |
|---|---:|---:|
| Làm lại cả cửa sổ | 20.234 | 307 giây |
| Run thường (trung vị 25 run) | 500–2.000 | 13 giây, trong cả run 57 giây |

Run thường không chậm. Chỉ chậm khi chạy lần đầu, đổi model hoặc dồn nhiều bài.

## 3. Hướng mới (đã chốt)

![Luồng mới](images/embed-documents-proposed.png)

- Gửi tối đa 4 lượt cùng lúc, Modal tự bật thêm GPU. Lượt nào xong thì lưu ngay rồi gửi lượt kế vào chỗ trống.
- Số 4 là mức chọn tạm, để trong cấu hình.
- Ước tính làm lại 20.000 bài còn khoảng 1,5–2 phút. Run thường gần như không đổi vì chỉ có 1–2 lượt.

## 4. Khi dữ liệu quá sức một máy

Dùng Spark để chia việc đọc, gửi và ghi: mỗi máy Spark đọc phần bài của mình, gửi lên GPU rồi tự lưu vector. GPU vẫn lo phần tính.

Không chạy model trên CPU của cụm Spark: 66k bài mất khoảng 15 giờ trên CPU laptop (ADR-0012), tức 1,2 bài/giây, so với khoảng 65 bài/giây trên một GPU. Ở quy mô hiện tại một máy vẫn đủ. Nhánh này chưa có code; xem [hướng chung](clustering.md#khi-dữ-liệu-quá-sức-một-máy).

## 5. Vì sao giữ e5-large

Đứng đầu nhóm model dưới 1 tỉ tham số về gom cụm trên VN-MTEB: 52,96 so với 45,90 của bge-m3 ([khảo sát](../research/encoder-survey.md)). Hai giới hạn phải nói rõ:

- VN-MTEB dịch máy từ tiếng Anh, không có văn mạng xã hội; chưa so model trên dữ liệu của mình.
- Đề cương ghi "mô hình nhúng tiếng Việt", còn e5-large là model đa ngữ.

## 6. Các điểm phải lo khi code

> Danh sách lúc thiết kế, giữ làm hồ sơ.

- Một lượt lỗi thì các lượt đã xong vẫn phải được lưu; chạy lại chỉ làm phần còn thiếu.
- Hủy run thì không gửi thêm lượt mới.
- Đo lại với 1, 2, 4 lượt: thời gian và tiền GPU. Vector phải giống khi chạy lần lượt.

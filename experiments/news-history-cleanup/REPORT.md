# Dọn bản ghi News lặp, chạy thử trên bản sao

> 29/12/2026, plan v0.9.31 mục E. Chạy trên bản sao riêng của data prod tới 15/12. Chưa chạy trên prod.

**Kết luận: đạt.** Xóa 343.145 bản ghi News lặp, và cả 65.678 bài News dựng lại đều cho văn bản giống hệt trước khi xóa.

## Cách thử

1. `fingerprint.py` dựng lại văn bản của mọi bài News rồi lưu mã băm.
2. Chạy lệnh `clean-news-history` để đếm thử, sau đó chạy với `--delete`.
3. Tắt ngang lệnh xóa sau khoảng 25 giây, rồi chạy lại từ đầu.
4. Chạy lại `fingerprint.py` và so hai lần.

## Kết quả

| | Trước | Sau |
|---|---:|---:|
| Bản ghi News | 485.067 | 141.922 |
| Bản ghi cả `item_observations` | 683.508 | 340.363 |
| Dữ liệu chưa nén | 1.916 MB | 973 MB |
| Bài News | 65.678 | 65.678 |

| Kiểm tra | Số bài bị khác |
|---|---:|
| Văn bản dựng lại | 0 |
| Thông tin bài: ngày đăng, lần đầu và lần cuối thấy | 0 |
| Nguồn RSS tìm ra bài | 0 |
| Các phiên bản nội dung đã lưu | 0 |
| Văn bản trỏ tới bản ghi đã bị xóa | 0 |
| `observation_count` sai | 0 |

Bốn nguồn còn lại giữ nguyên số bản ghi. Số xóa được khớp đúng với số đếm thử, kể cả khi bị tắt ngang giữa chừng.

## Dung lượng ổ đĩa

Xóa xong ổ đĩa **không giảm**: file dữ liệu còn phình từ 564 lên 863 MB, vì Mongo chỉ đánh dấu chỗ trống để dùng lại. Chạy thêm `compact` thì còn 358 MB, index từ 279 còn 128 MB, mất 3 giây trên máy cá nhân. Vậy trên bản sao này dữ liệu giảm khoảng 0,2 GB so với ban đầu, ít hơn mức 0,3 GB ước tính trước đó.

## Giới hạn

- Prod có nhiều bản ghi hơn bản sao, phải đếm thử lại trước khi xóa.
- `compact` chưa thử trên replica set như prod. Prod phải kiểm tra riêng, và lúc không có pipeline chạy.

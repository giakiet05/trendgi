# Chọn bài để phân tích

> Thiết kế ngày 23/12/2026. **Đang chạy trên `dev`.** Bước trong pipeline: `SELECT_DOCUMENTS`.

**Tóm tắt.** Bước này lấy các bài đăng trong 7 ngày và chốt danh sách cho cả run. Bỏ giới hạn mỗi nguồn tối đa 35%. Không gọi LLM.

## 1. Trước đại tu

![Luồng chọn bài trước đại tu](images/select-documents-current.png)

Chốt danh sách để mọi bước sau và mọi lần chạy lại đều dùng đúng một tập bài.

## 2. Điểm nghẽn

Bài bị cắt vì giới hạn 35% cũng không được đếm vào topic và trend. Số bị cắt lại phụ thuộc vào nguồn khác. Tính với số bài của bộ 66k:

| Tình huống | Bài báo được giữ |
|---|---:|
| Mọi nguồn bình thường | 68% |
| Threads sập 3 ngày | 56% |
| Threads không còn bài nào trong 7 ngày | 34% |

Một nguồn sập thì số đếm của nguồn khác cũng tụt, làm trend trông như đang giảm.

## 3. Hướng mới (đã chốt)

![Luồng chọn bài mới](images/select-documents-proposed.png)

**Bỏ giới hạn 35%.** Lịch cào báo đã giãn ra nên báo không còn nhiều như trước, và báo cũng chỉ là một nguồn. Chuyện một nguồn áp đảo do [bước mở trend](detect-trends.md#vì-sao-3-nguồn) lo: cần ít nhất 3 nguồn có bài.

Đo thử trên HDBSCAN khi báo chiếm 60%: bỏ giới hạn không làm mất cụm mạng xã hội (34 so với 36), nhưng tổng số cụm tăng từ 66 lên 117 ([REPORT](../../experiments/hdbscan-fair-comparison/REPORT.md)).

## 4. Các điểm phải lo khi code

> Danh sách lúc thiết kế, giữ làm hồ sơ.

- Nhiều cụm hơn thì tốn thêm lời gọi LLM ở bước nối topic.
- Prod có khoảng 49.000 bài trong 7 ngày (23/12/2026), gấp 2,5 lần cửa sổ lớn nhất đã thử với HDBSCAN. Phải đo lại thời gian chạy và ngưỡng 100 bài mỗi cụm.
- ADR-0045 đang ghi quyết định bật giới hạn này; khi viết ADR mới phải thay nó.
- Cờ đánh dấu bài rác ở bước này thừa, vì [bước làm sạch](build-documents.md) không còn lưu bài rác. Dữ liệu cũ vẫn có cờ, nên chỉ gỡ sau khi dữ liệu cũ ra khỏi cửa sổ 7 ngày.

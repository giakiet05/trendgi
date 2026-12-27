# Xếp hạng trend có tính tương tác

> 25/12/2026: đã chốt thử đưa tương tác vào xếp hạng.
>
> **27/12/2026: đã code và đo, không đạt.** Trượt tiêu chí 2 ở mục 6, nên trang public vẫn xếp theo số bài 24 giờ. Chỉ giữ mục 5.1 và 5.2 (sửa `latest_metrics`). Kết quả: [báo cáo](../../experiments/trend-ranking/REPORT.md). Phần dưới là plan gốc.
>
> **Cùng ngày, đã thay bằng cách khác:** điểm ba phần gồm bài 24 giờ, tương tác và tổng bài. Xem [ADR-0058](../adr/0058-three-part-trend-ranking.md).

**Tóm tắt.** Thứ hạng trend tính từ ba phần đúng như đề cương: tương tác, độ mới, độ phủ. Tương tác **chỉ dùng để xếp hạng**, không dùng để mở, theo dõi hay đóng trend, nên pipeline đã khóa giữ nguyên. Không gọi LLM.

Mục này định thay quyết định số 4 trong [goal.md](goal.md) ("Bỏ điểm trend, xếp hạng theo số bài trong 24 giờ").

## 1. Đang chạy thế nào

Trang public xếp topic theo thứ tự: có trend đang mở, số bài 24 giờ, tổng tương tác, lần cuối có bài. Tổng tương tác chỉ được xét khi hai topic **bằng nhau** số bài, nên gần như không có tác dụng.

`DETECT_TRENDS` đã tính tổng tương tác của topic (thích, bình luận, chia sẻ, đăng lại, trích dẫn, lưu; không tính lượt xem) nhưng chỉ để hiển thị.

## 2. Dữ liệu có gì

Đo trên data local, bài đăng từ 1/12/2026:

| Nguồn | Số bài | Có tương tác | Mức giữa | 10% cao nhất, từ | Cao nhất |
|---|---:|---:|---:|---:|---:|
| Facebook | 23.698 | 100% | 90 | 2.584 | 188.988 |
| TikTok | 15.509 | 100% | 198 | 13.638 | 3.066.800 |
| YouTube | 16.480 | 100% | 13 | 247 | 319.943 |
| Threads | 7.928 | 96% | 2 | 275 | 32.226 |
| Báo chí | 28.382 | 0% | không có | không có | không có |

- **Không cộng thẳng được.** Một video TikTok viral sẽ đè hết các nguồn khác.
- **Tương tác tăng theo tuổi bài.** Bài được đọc lại sau hơn 3 giờ tăng thêm khoảng 30–50% ở mức giữa trên Facebook, TikTok và YouTube.
- **Threads thật sự ít.** 45% bài bị trống lượt thích, nhưng chủ yếu là bài vắng: 57% ở bài 0 bình luận, 0% ở bài từ 100 bình luận. Đọc sót có xảy ra ở khoảng 1% số bài.

## 3. Vì sao không dùng để mở trend

- Báo chí chiếm 31% số bài mà không có tương tác, trend chủ yếu trên báo sẽ bị thiệt.
- Bài mới luôn ít tương tác, trong khi cần bắt trend sớm.
- Đổi luật mở trend là phải chạy lại và chấm lại cả chuỗi.

## 4. Cách tính (đề xuất)

### Điểm của một bài

So bài với các bài **cùng nguồn, cùng nhóm tuổi** trong cửa sổ 7 ngày của run. Điểm là tỷ lệ bài thấp hơn nó, từ 0 đến 1; các bài bằng nhau nhận cùng một điểm ở giữa. Ví dụ bài Facebook hơn 90% bài Facebook cùng tuổi được 0,9.

- Tuổi tính tại **lúc đọc số**, không phải lúc chạy run. Bốn nhóm: dưới 6 giờ, 6–24 giờ, 1–3 ngày, trên 3 ngày.
- Nhóm có dưới 30 bài thì so với mọi bài của nguồn đó.
- Báo chí và bài không đọc được số nào: không có điểm, **không tính là 0**.

### Ba phần của trend

| Phần | Lấy từ đâu | Trọng số |
|---|---|---:|
| Độ mới | Số bài trong 24 giờ | 50% |
| Tương tác | Trung bình điểm các bài trong 24 giờ có điểm | 25% |
| Độ phủ | Số nguồn và số kênh trong 24 giờ, mỗi thứ một nửa | 25% |

Mỗi phần đổi thành vị trí so với các topic đang được xếp hạng (0 đến 1), rồi mới nhân trọng số và cộng lại. Nhờ vậy ba phần cùng thang đo.

Topic có dưới 5 bài có điểm tương tác thì bỏ phần này, chia lại trọng số cho hai phần còn: độ mới 2/3, độ phủ 1/3.

Topic có trend đang mở vẫn đứng trước, topic được ghim vẫn lên đầu. Bằng điểm thì xét số bài 24 giờ, rồi ID topic.

## 5. Sửa ở đâu

1. **Processor, `latest_metrics`:** chỉ lấy số đọc **trước hoặc đúng mốc thời gian của run**. Hiện nó lấy số mới nhất, nên chạy lại run cũ sẽ thấy số của tương lai.
2. **Processor, `latest_metrics`:** từng loại số (thích, bình luận...) lấy lần đọc gần nhất có giá trị. Threads chưa từng có lượt thích nhưng đọc được số khác thì coi là 0.
3. **Processor, `DETECT_TRENDS`:** tính điểm từng bài và điểm tương tác của topic, lưu vào `topic_observations` của run. Phải lưu theo run thì mới tính được hạng của run trước.
4. **Server:** đọc thêm kênh, nguồn và điểm tương tác; gộp ba phần ở một hàm dùng chung cho hạng hiện tại **và** hạng trước. Nếu mỗi hạng tính một kiểu thì mũi tên lên, xuống hạng sẽ sai.
5. **Trang public:** thêm một câu giải thích cách xếp hạng.
6. **Dữ liệu cũ** chưa có điểm tương tác thì tính như topic thiếu tương tác, không lỗi.

## 6. Kiểm gì

**Unit test:** bài bằng điểm nhau; nhóm dưới 30 bài; topic toàn báo; topic dưới 5 bài có điểm; số đọc sau mốc của run không được dùng; Threads trống lượt thích; hạng trước và hạng hiện tại dùng cùng công thức.

**Thử trên `overhaul3-prod`** (28 run, 46 trend), không tốn tiền LLM: in bảng xếp hạng cũ và mới cạnh nhau ở vài run, ghi báo cáo vào `experiments/` và một dòng `LOG.md`.

**Đạt khi:**

- Danh sách trend mở và đóng giống hệt trước khi sửa.
- Bỏ bài nhiều tương tác nhất của một topic thì topic đó không đổi quá 2 hạng.
- Trend chủ yếu trên báo không bị dồn xuống cuối chỉ vì thiếu tương tác.
- Kiệt đọc 10 hạng đầu của vài run và thấy hợp lý hơn hoặc ngang bảng cũ.

Không đạt thì giữ cách xếp cũ và ghi lại kết quả, không chỉnh trọng số tới khi vừa ý.

## 7. Chưa chắc

- **Trọng số 50/25/25** là lựa chọn ban đầu, chưa có dữ liệu chứng minh.
- **Trung bình có thể làm chìm bài viral** nằm giữa nhiều bài vắng. Đổi lại, một bài không kéo được cả trend.
- **Threads kém phân biệt** vì nửa số bài chỉ có 0–2 tương tác.
- **Bài lẫn trong topic** cũng góp điểm tương tác cho topic đó.

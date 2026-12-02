# Merge guard theo trend (plan v0.9 mục 3.5)

**Câu hỏi:** trend đang mở mà topic của nó có 0 bài ở run sau. Lỗi do đâu, và sửa ở MATCH có giữ được bài cho trend mà không làm hỏng gom cụm không?

## Truy vết trên `bt-66k-v08-notx-r2`

Đếm lại xem mỗi bài thuộc topic nào **đúng như lúc run chạy**: thành viên của mỗi topic lấy ở lần xuất hiện gần nhất trước T, bài thuộc topic giữ nó gần nhất (`item_owners`).

| Run (UTC) | Cụm | Ai sở hữu bài trong cụm | Kết quả |
|---|---|---|---|
| 02/11 17:00 | 149 bài | 70 bài mới; 50 của `ebcb8d5e` ("máy bay, thiệt mạng, rơi", có từ 25/10, vắng 1,5 ngày); 28 của Learjet `2be73d69` | Learjet chiếm 0,19, dưới `topic_match_min_overlap` 0,2, lại thua tuyệt đối (28 < 50). Cụm nối vào topic máy bay rơi cũ; trend Learjet (mở 02/11 05:00) mồ côi. |
| 03/11 23:00 | 608 bài | 425 của `006bd33a` (topic giao thông); 173 của `ebcb8d5e`, lúc này đang mang trend "Learjet 2" | Merge guard cần ≥ 30 bài **và** ≥ 0,3 cụm; 173/608 = 0,28 nên trượt. Topic giao thông nuốt cả câu chuyện. |

Plan ghi "MATCH tạo topic mới `ebcb8d5e`" là sai: đó là topic máy bay rơi chung đã có sẵn. Hướng "xét thêm topic vắng trong 24 giờ" cũng không cần: MATCH vốn xét mọi topic thấy trong `max_item_age_hours` (720 giờ).

## Thay đổi thử

**Luật trend của merge guard** (`topic_guard_trend_min_items`, mặc định 0 = tắt):
- Topic có trend mở trước run, nếu sở hữu ít nhất N bài của một cụm mà topic khác lấy, thì nhận lại các bài đó, bất kể chiếm bao nhiêu phần cụm.
- Luật cũ (≥ `topic_guard_min_items` và ≥ `topic_guard_min_share`) giữ nguyên.

**So sánh với option A:** chỉ hạ `topic_guard_min_share` từ 0,3 xuống 0,2.

## Cách đo

`replay_guard.py` replay MATCH_TOPICS ở mức từng bài, dùng chính các hàm của pipeline (`match_by_shared_items`, rồi `guard_merged_clusters`) trên cụm đã lưu của series. Không ghi Mongo, không gọi LLM, mỗi cấu hình mất vài giây.

- **Trend mở:** lấy từ `trend_observations` của series. Topic được tính là đang có trend trước run i nếu trend của nó mở ở run i-1.
- **Độ tin của replay:** baseline replay khớp **99,21%** assignment đã lưu.
- **Giới hạn:** trend lấy từ series gốc, nên chính xác với baseline và gần đúng với biến thể (biến thể giữ bài thì trend có thể sống lâu hơn). Không đo được phát hiện trend và dương tính giả. Muốn đo hai thứ đó phải chạy series 66k đầy đủ (khoảng 2,6M token input, cần duyệt).

```bash
PYTHONPATH=<src>:<ground-truth> python replay_guard.py --series bt-66k-v08-notx-r2 --labels <trend-labels-20261127> --output out.json
```

## Kết quả ([json](results/bt-66k-v08-notx-r2.json))

**Lượt trend mồ côi** = cặp (trend mở, run) mà topic của trend có 0 bài ở run đó.

| Cấu hình | Lượt trend mồ côi / 122 | % kỳ vọng đạt (42) | ARI |
|---|---|---|---|
| baseline (30 bài / 0,3) | 10 | 71,43% | 0,8339 |
| A: share 0,2 | 10 | 71,43% | 0,8357 |
| **C: trend 10 bài** | **2** | 71,43% | 0,8359 |
| C: trend 20 bài | 6 | 71,43% | 0,8357 |
| C: trend 30 bài | 8 | 71,43% | 0,8356 |

Coverage / purity / số mảnh của những nhãn có thay đổi:

| Nhãn | baseline | A 0,2 | C 10 | C 20 |
|---|---|---|---|---|
| a2_prison_escape | 0,342 / 0,532 / 3 | 0,339 / 0,512 / 3 | 0,346 / 0,480 / 3 | 0,342 / 0,517 / 3 |
| laos_na_visit | 0,795 / 0,135 / 2 | 0,776 / 0,160 / 2 | 0,756 / 0,149 / 2 | 0,776 / 0,151 / 2 |
| ecco | 0,940 / 0,137 / 1 | 0,940 / 0,120 / 1 | 0,940 / 0,118 / 1 | 0,940 / 0,120 / 1 |
| quan_nha_haha | 0,218 / 0,328 / 2 | 0,206 / 0,626 / 2 | không đổi | không đổi |

**Đọc kết quả:**
- **A không cứu được trend nào.** Số lượt mồ côi vẫn 10, vì các ca mồ côi là cụm đã bị topic khác lấy chứ không phải cụm lớn chia đôi.
- **C với ngưỡng 10 bài** giảm lượt mồ côi từ 10 xuống 2. Số tiêu chí đạt không đổi, ARI tăng nhẹ. Đổi lại, purity của `a2` giảm 0,05 và coverage của `laos` giảm 0,04, nhưng không tiêu chí nào chuyển từ đạt sang trượt.
- **2 lượt còn lại:**
  - Learjet 02/11 11:00: 28/31 bài thành outlier, không cụm nào giữ, nên guard không có gì để trả lại.
  - Một run của `ebcb8d5e`.
  - Hai ca này cần cách khác, ví dụ trend chỉ sang topic đã nhận phần lớn bài của nó (`absorbed_into`).

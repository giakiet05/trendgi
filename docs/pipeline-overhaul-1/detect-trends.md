# Mở trend

> Thiết kế ngày 23/12/2026, bổ sung tới 27/12/2026. **Đang chạy trên `dev`.** Bước mới `DETECT_TRENDS`, tách ra từ `EVALUATE_TRENDS`. Phần theo dõi và kết thúc trend thuộc [`UPDATE_TRENDS`](update-trends.md).

**Tóm tắt.** Topic đang nóng thì mở trend, không đòi phải tăng đột biến. "Nóng" là trong 24 giờ gần nhất có ít nhất **40 bài, từ 10 kênh và 3 nguồn khác nhau**. Chỉ khi tắt LLM mới xét thêm topic có đang tăng không.

## 1. Bước này làm gì

`EVALUATE_TRENDS` trước đây làm hai việc. Tách ra để mỗi bước trả lời một câu hỏi:

| Bước | Câu hỏi | Xét topic nào |
|---|---|---|
| `DETECT_TRENDS` | Topic này có đang thành trend không? | Chưa có trend mở |
| `UPDATE_TRENDS` | Trend này đang tăng, giảm hay kết thúc? | Đã có trend mở từ trước run này |

## 2. Trước đại tu

![Luồng mở trend trước đại tu](images/trend-opening-current.png)

Đếm bài trong 6 giờ gần nhất, so với cùng khung giờ của 3 ngày trước. Tăng đủ mạnh thì mở. Không đủ thì còn một cửa phụ cho topic có nhãn sự kiện, ít nhất 40 bài và 10 kênh trong 24 giờ.

Điểm tăng = (số bài hiện tại − mức bình thường) / √(mức bình thường + 1), phải đạt ít nhất 6.

## 3. Điểm nghẽn

Thấy từ code; chưa đo chỗ nào chặn nhiều nhất.

- **Đang nóng mà vẫn đòi nóng hơn.** Ba ngày trước đã nhiều bài thì mức bình thường cũng cao. Bốn ngày liền có 10, 20, 30 rồi 40 bài mỗi khung chỉ được 4,4 điểm, không mở.
- **Topic ra đời muộn.** Cần 100 bài mới thành topic, lúc đó thường đã qua đoạn tăng từ 0.
- **Khung 6 giờ quá ngắn.** Topic có 40 bài mỗi ngày trung bình chỉ có 10 bài mỗi khung, vừa đúng mức tối thiểu.
- **Các nguồn thu thập lệch giờ.** Nguồn cào sớm bị thiếu bài trong khung hiện tại, nên trông như không tăng.
- **Phụ thuộc nhãn LLM.** Cửa phụ chỉ mở cho nhãn sự kiện, mà bước 10 mới đã bỏ nhãn này.
- **Topic từng có trend có thể bị khóa.** Trend cũ kết thúc quá 7 ngày thì không mở lại được, và code cũng không mở trend mới cho tới khi trend cũ bị lưu trữ.

## 4. Hướng mới (đã chốt)

![Luồng mở trend mới](images/trend-opening-proposed.png)

1. Chỉ xét topic có bài trong run này, chưa có trend đang mở, không bị người dùng ẩn hay chặn.
2. Đếm bài, kênh và nguồn có bài trong 24 giờ gần nhất, theo **giờ đăng bài**, tính lùi từ mốc thời gian của run. Không đủ một trong ba mức thì không mở.
3. LLM ở bước 9 đã xác nhận topic là một chuyện cụ thể, **và** topic đạt ở lần [soát](review-topics.md#phần-a-gỡ-topic-sai) gần nhất (hơn một nửa số bài đúng chuyện) thì **mở luôn**. Chưa đạt thì run sau xét lại. Topic người dùng đã sửa tay không bị soát nên không cần điều kiện này.
4. Topic **vừa sinh trong run này** mà giống một topic cũ thì chưa mở, đợi `REVIEW_TOPICS` của run sau so hai topic. "Giống" dùng đúng hai ngưỡng chọn cặp để so. Trùng thì bị gộp nên không bao giờ thành trend trùng; khác chuyện thì mở trễ một run. Thêm ngày 27/12/2026, lý do ở [báo cáo backtest](../../experiments/v0924-backtest/REPORT.md#sửa-sau-backtest).
5. Chưa được xác nhận (LLM tắt) thì tỉ trọng 24 giờ phải gấp ít nhất 1,5 lần trung bình 3 ngày trước đó. Điều này chặn chủ đề chung ngày nào cũng nhiều bài.

Bước này không gọi LLM.

**Trend vừa mở mang nhãn gì:** thường là mới nổi. Nếu số bài 24 giờ đang giảm từ 10% so với 24 giờ trước thì ghi đang giảm ngay, vì đợt nóng có thể đã qua trước khi topic được tìm ra. Luật nhãn ở [`UPDATE_TRENDS`](update-trends.md#3-hướng-mới-đã-chốt).

Khi có [nguồn cào bị sập](update-trends.md#khi-nguồn-cào-bị-sập), mỗi nguồn sập giảm ngưỡng 40 đi 5 bài, thấp nhất còn 30. Mức 10 kênh và 3 nguồn giữ nguyên.

| Tình huống (đã được LLM xác nhận, đủ kênh) | Kết quả |
|---|---|
| Chuyện mới, 60 bài trong 24 giờ | Mở |
| Nóng dần nhiều ngày, hôm nay 45 bài | Mở |
| 300 bài trong 7 ngày, hôm nay còn 12 bài | Không mở |
| Trend cũ đã kết thúc, hôm nay nóng lại 50 bài | Mở trend mới, không mở lại trend cũ |
| 50 bài đều trên Threads | Không mở, chờ có thêm 2 nguồn |
| 60 bài nhưng chỉ khoảng 40% đúng chuyện | Không mở, chờ tới khi đạt lần soát |
| Topic mới 60 bài, giống một topic đang có | Không mở ở run này, chờ so cặp ở run sau |

### Vì sao 40 bài

Topic tối thiểu 100 bài trong 7 ngày, tức trung bình 14 bài mỗi ngày. 40 bài là gần gấp 3 mức đó, nên có topic chưa chắc có trend.

Đo trên bộ 66k ([REPORT](../../experiments/hdbscan-fair-comparison/REPORT.md)), mỗi run:

| Ngưỡng/24 giờ | Cụm đạt | Tỉ lệ cụm đạt | Sự kiện lớn có lúc đạt |
|---:|---:|---:|---:|
| **40** | 11–15 | 51–61% | 12/12 |
| 60 | 6–10 | 28–40% | 10/12 |
| 80 | 4–6 | 16–26% | 6/12 |
| 100 | 3–5 | 12–19% | 5/12 |

Cụm trong bảng chưa qua bộ lọc LLM nên còn lẫn chủ đề chung và quảng cáo. Cột sự kiện chỉ xét số bài có nhãn, chưa xét số kênh.

### Vì sao 3 nguồn

Báo, TikTok, YouTube, Threads, Facebook ngang nhau, mỗi nền tảng là một nguồn. Trend phải là chuyện lan qua nhiều nơi, nên cần ít nhất 3 nguồn có bài trong 24 giờ.

Đo trên bộ 66k, chỉ có 4 nguồn vì chưa có Facebook ([REPORT](../../experiments/hdbscan-fair-comparison/REPORT.md)):

| Luật | Cụm nóng được mở, trên 84 | Sự kiện mở đúng lúc, trên 12 | Sự kiện mở trễ |
|---|---:|---:|---|
| **3 nguồn, mỗi nguồn từ 1 bài** | 83 | 10 | Hiến tạng 12 giờ, BIGBANG 24 giờ |
| 3 nguồn, mỗi nguồn từ 2 bài | 77 | 10 | Hiến tạng 42 giờ, BIGBANG 54 giờ |
| 3 nguồn, mỗi nguồn từ 3 bài | 69 | 7 | 5 sự kiện, từ 12 tới 60 giờ |
| 2 nguồn, mỗi nguồn từ 5 bài | 69 | 11 | Hiến tạng 30 giờ |

Chọn dòng đầu: đơn giản và ít làm trễ nhất trong các luật 3 nguồn. Nó gần như không lọc cụm chung chung; việc đó dựa vào bước 9.

## 5. Phương án đã loại

| Phương án | Vì sao loại |
|---|---|
| So 6 giờ với cùng khung giờ 3 ngày trước, như trước đại tu | Các điểm nghẽn ở mục 3 |
| Mọi topic đều phải đang tăng | Bỏ lỡ chuyện nóng dần hoặc nóng đều |
| Topic từng có trend phải tăng mới được mở lại | Trend chỉ kết thúc khi đã nguội, nên nóng lại là đủ |
| Ngưỡng 60 bài | Mất 2/12 sự kiện lớn |
| Ít nhất 3 bài mạng xã hội | Coi báo khác các nguồn còn lại, trong khi báo cũng chỉ là một nguồn |

## 6. Đánh đổi và rủi ro

- **Dễ mở hơn thì có thể nhiều trend vặt hơn.** Chất lượng dựa vào bộ lọc ở bước 9.
- **40 là số tuyệt đối.** Bộ 66k có khoảng 1.300–1.500 bài mỗi ngày; lượng thu thập đổi nhiều thì phải chỉnh. Ngưỡng để trong cấu hình.
- **Mức 10 kênh và 1,5 lần** mượn từ các luật hiện có, chưa đo riêng cho luồng này.
- **Chuyện chỉ nổ trên một hai nền tảng sẽ mở muộn hoặc không mở.** Nhiều nguồn cùng sập hoặc cào được quá ít bài thì càng khó đủ 3 nguồn.

## 7. Ràng buộc cho `UPDATE_TRENDS`

Mức kết thúc phải thấp hơn hẳn mức mở: đã chốt dưới 20 bài trong 24 giờ ở 8 run liền. Nếu không, topic quanh mức 40 bài sẽ liên tục đóng rồi mở trend mới.

## 8. Ảnh hưởng tới phần khác

- Thêm một bước vào danh sách bước ở processor, server và dashboard.
- Bỏ các tham số so khung 6 giờ, điểm tăng, một nguồn chiếm đa số và chủ đề chung.
- Server đang trả điểm tăng (`z`) cho danh sách và chi tiết trend; phải sửa cùng lúc với dashboard và trang public nếu có dùng.

## 9. Xếp hạng trend

> Thêm ngày 27/12/2026, sau thiết kế ban đầu. Quyết định ở [ADR-0058](../adr/0058-three-part-trend-ranking.md).

Lúc đầu trend chỉ xếp theo số bài 24 giờ. Chuyện lớn chỉ cần một ngày ít bài hơn là tụt hạng, còn tương tác gần như không có tác dụng. Giờ mỗi trend đang mở có một điểm từ 0 tới 100:

| Phần | Tỉ trọng |
|---|---:|
| Số bài trong 24 giờ | 50% |
| Lượt tương tác | 25% |
| Tổng số bài trong 7 ngày | 25% |

- **Cách tính mỗi phần:** `ln(1 + x) / ln(1 + giá trị lớn nhất trong các trend đang mở)`. Dùng logarit để một bài quá nhiều tương tác không kéo cả bảng.
- **Topic không có số tương tác** thì chấm trên hai phần còn lại, không coi là 0.
- **Bằng điểm** thì xét số bài 24 giờ. Topic được ghim đứng đầu nhưng giữ nguyên số hạng.
- **Lên hay xuống hạng:** bước này lưu số tương tác của từng run, để hạng của run trước tính bằng cùng công thức.
- **Ai tính:** server, lúc hiển thị. Điểm không ảnh hưởng tới mở, đóng hay nhãn của trend.

Điểm chỉ so được giữa các trend cùng một lúc, không so được giữa hai ngày. Bỏ bài nhiều tương tác nhất thì 3/700 trường hợp nhảy quá 2 hạng; [công thức thử đầu tiên](trend-ranking.md) là 46/700 nên bị loại. Chưa có người chấm thứ hạng nào hợp lý hơn ([số đo](../../experiments/trend-ranking/REPORT.md)).

## 10. Tiêu chí đặt ra trước khi code

> Giữ làm hồ sơ. Kết quả ở [goal-report.md](goal-report.md) và [backtest v0.9.24](../../experiments/v0924-backtest/REPORT.md).

Phát lại chuỗi 66k với gom cụm và matching mới, rồi đếm số trend mở, trend mở nhầm và các sự kiện lớn bị bỏ lỡ.

**Đạt khi:**

- Cả 12 sự kiện lớn đều mở được trend.
- Topic không đóng rồi mở lại trend chỉ vì số bài dao động quanh ngưỡng.
- Tắt LLM vẫn chạy được, chủ đề chung không tràn vào danh sách trend.

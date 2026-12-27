# Goal 2: sửa đại tu sau lượt review 24/12

> 24/12/2026, **Kiệt đã duyệt**. Sửa tiếp trên nhánh `refactor/pipeline-overhaul-1`, chưa merge. Kết quả đợt trước: [goal-report.md](goal-report.md).

## 1. Vì sao làm

- **Bỏ sót:** chuỗi 59 run chỉ đạt 65,2% kỳ vọng, 7/12 sự kiện lớn có trend. Halloween, biểu tình Pháp, iPhone Duo bị loại oan.
- **Topic gom lẫn vẫn lên trend:** "Harry Kane" lẫn tin bóng đá; "đánh con khi lái xe" lẫn gậy bóng chày, đập kính ô tô.
- **Topic trùng:** Thân Nhơn, BIGBANG, U-17 mỗi chuyện có từ hai topic.
- **Trang public khó đọc:** tóm tắt dài và lặp với diễn biến, trend mới không có trạng thái riêng.

## 2. Đã chốt

1. Lab, test, backtest dùng `Gemma 4 31B`. Prod vẫn dùng `gpt-6-luna`.
2. Thêm bước `REVIEW_TOPICS` giữa `MATCH_TOPICS` và `ANALYZE_TOPICS`.
3. Chuyện rộng có **tên riêng và thời gian**, như "Halloween 2026", được làm topic. "Tin bóng đá" thì không.
4. "Mới nổi" là trạng thái thật của trend.
5. Tóm tắt 3 câu, bỏ điểm chính, diễn biến chi tiết hơn.
6. Giữ hai biểu đồ riêng.

**Để sau:** nhãn "vụ việc đơn lẻ", chỉnh luật mở trend, thử `gpt-6-luna` với prompt mới, các mục kiến trúc 13–15 và 17–26, đưa lên prod.

## 3. Làm gì, theo thứ tự

### 3.1. Tài liệu

- `checklist.md`: thêm `REVIEW_TOPICS`, trỏ tới file mới `review-topics.md` viết theo khuôn các bước khác, dùng [flowchart đã vẽ](images/review-topics-proposed.png).
- Sửa `topic-matching.md`, `topic-analysis.md`, `update-trends.md`, `database.md`, `llm-calls.md` và các flowchart liên quan theo mục 2.

### 3.2. Thử prompt bằng Gemma, trước khi code

| Câu hỏi | Thử trên | Đạt khi |
|---|---|---|
| Cụm thuộc topic cũ nào | 58 cụm có nhãn nháp | Nhận đúng ít nhất 10/11, nối nhầm không quá 3/114 |
| Cụm có đáng làm topic mới | 310 cụm đã chấm hôm 24/12 | Nhận ít nhất 53/62 cụm chuyện thật, giữ nhầm không quá 12/248, tức không kém prompt hiện tại; Halloween ít nhất 7/8 |
| Topic còn đúng chuyện gốc | Kane, đánh con, và các topic đúng: Pháp, iPhone, hiến tạng, Halloween | Hai topic đầu ra "dưới nửa"; không topic đúng nào bị gỡ |
| Hai topic có trùng | Thân Nhơn, Zelensky G20, pickleball, U-17, Bi Max, BIGBANG; cộng ít nhất 20 cặp gần nghĩa nhưng khác chuyện | Gộp đúng ít nhất 5/6, gộp nhầm 0 |

- Cùng lúc đo ba ngưỡng: mức lệch so với bài neo, độ giống để xét gộp (thử quanh 0,9), tỉ lệ bài chung (thử quanh 30%).
- Sửa prompt tối đa 2 vòng mỗi câu. Kiểm lại trên cụm của chuỗi prod mà lúc sửa prompt không nhìn tới.
- "Topic còn đúng chuyện gốc" hoặc "hai topic có trùng" không đạt: vẫn code, nhưng phần đó **để tắt** và ghi rõ trong báo cáo.

### 3.3. Processor

| Bước | Sửa |
|---|---|
| `MATCH_TOPICS` | Hỏi "thuộc topic cũ nào" trước, chắc từ 70% thì nối luôn. Chỉ cụm chưa thuộc topic nào mới hỏi "có đáng làm topic mới" |
| `REVIEW_TOPICS` | **Phần gỡ:** topic dưới 4 run có cụm chính bị bỏ qua 1 lần, topic từ 4 run bị 4 run liền, hoặc bài lệch xa bài neo thì hỏi LLM. Dưới nửa đúng chuyện thì lưu trữ và đóng trend; không chắc thì giữ, ngừng nhận bài lẻ, run sau hỏi lại |
| | **Phần gộp:** cặp gần nghĩa hoặc chung nhiều bài thì hỏi LLM. Trùng thì gộp vào topic cũ hơn; khác thì nhớ để không hỏi lại |
| `ANALYZE_TOPICS` | Tóm tắt 3 câu, khoảng 70 từ, giữ con số quan trọng. Bỏ `key_points`. Diễn biến 2–5 ý mỗi ngày, mỗi ý một chi tiết có trong bài, không đủ thì viết ít hơn. Lần viết đầu có ít nhất một mốc |
| `UPDATE_TRENDS` | `EMERGING` trong 4 run đầu, sau đó tính tăng hoặc giảm như cũ. Luật mở và luật đóng không đổi |

Luật chung cho `REVIEW_TOPICS`:

- Không xóa dữ liệu, luôn ghi lý do. Bài chuyển khi gộp có dấu topic gốc để hoàn tác được.
- Không tự động đụng vào topic người dùng đã sửa tay.
- Topic bị gỡ vì sai không nhận cụm hay bài lẻ nữa. Topic lưu trữ vì hết bài vẫn được nối lại như cũ.
- LLM tắt thì bỏ qua cả bước. Chạy lại bước phải ra đúng kết quả cũ.

### 3.4. Server và trang admin

- Bước mới hiện ở trang run, bản đồ cụm và cấu hình: số topic bị nghi, bị gỡ, được gộp; các ngưỡng sửa được trên form.
- Trang topic hiện lý do gỡ hoặc gộp, có nút **hoàn tác**. Topic đã hoàn tác thì máy không tự gỡ hay gộp lại.
- API, bộ lọc, thông báo, xuất file và bản dịch hiểu trạng thái `EMERGING` và không còn `key_points`.

### 3.5. Trang public

- Biểu đồ đường tên "Vòng đời xu hướng", có màu riêng cho Mới nổi, đoạn chưa thành trend không tô. Biểu đồ cột "Bài viết theo ngày và nền tảng". Hai trục bắt đầu cùng ngày.
- Bỏ mục điểm chính. Không có mốc nào thì ẩn mục diễn biến, không chép tóm tắt vào.
- Link của topic đã gộp tự dẫn về topic còn lại. Topic bị gỡ không hiện ở danh sách; link cũ báo đã gỡ.
- Cập nhật trang Phương pháp.

### 3.6. Lab và tài liệu cuối

- `packages/modal-apps/llm.py` nhận tên model, chạy được Gemma.
- Cập nhật ADR-0056, `docs/00-pipeline.md`, `docs/05-database.md`, trang tài liệu người dùng.

## 4. Kiểm gì

- **Processor:** sát ngưỡng (run thứ 4 và thứ 5, 69% và 70%), LLM tắt, chạy lại bước, hủy giữa chừng, gộp khi cả hai topic đang có trend, hoàn tác.
- **Server, admin, public:** toàn bộ test, lint, build; e2e cho gỡ, gộp, hoàn tác, link cũ, trạng thái Mới nổi.
- **Cả stack bằng Docker:** mở từng trang bị sửa, chụp màn hình, không lỗi console hay API.
- Cuối cùng chạy lại toàn bộ test trên commit cuối.

## 5. Đo gì

| Chuỗi | Mục đích |
|---|---|
| `overhaul2-a-gemma`, 8 run cuối | Bắt lỗi sớm, sửa xong mới chạy chuỗi dài |
| `overhaul2-c-gemma`, 59 run | **Kết quả chính** |
| `overhaul2-e-prod`, data prod, cùng các run như chuỗi cũ | Xem với 5 nguồn, không chấm điểm. Hết tiền thì bỏ chuỗi này trước |

| Chỉ số của chuỗi 59 run | Đợt trước | Mục tiêu |
|---|---:|---:|
| Kỳ vọng đạt | 65,2% | ít nhất 75,4% |
| Sự kiện lớn có trend | 7/12 | ít nhất 10/12 |
| Trend báo sai | 0/10 | không quá 5 |
| Vi phạm chủ đề phải tránh | 0 | 0 |
| ARI | 0,478 | ít nhất 0,75 |

Bộ chấm không bắt được ca Harry Kane, nên phải **đọc tay mọi trend** của hai chuỗi, tối đa 50 trend mỗi chuỗi: đúng chuyện, gom lẫn hay trùng. Đếm thêm số topic gỡ đúng, gỡ oan, gộp đúng, gộp nhầm.

Đợt này đổi cả model lẫn luật, nên không được ghi phần tăng điểm là nhờ riêng `REVIEW_TOPICS`. Không đạt mục tiêu thì báo thật và phân tích, không sửa nhãn, bộ chấm hay ngưỡng để đẹp số.

## 6. Chi phí và thời gian

| Khoản Modal | Ước tính, USD |
|---|---:|
| Thử prompt | 1–1,5 |
| 8 run | 0,7–1 |
| 59 run | 4,5–6 |
| Data prod | 1–1,5 |
| **Tổng** | **7,2–10** |

- **Trần 10 USD.** Tháng 12 đã dùng 14,02 trong 30 USD miễn phí, prod cần thêm khoảng 2 USD tới cuối tháng. Trước mỗi đợt, tiền đã dùng cộng dự kiến vượt trần thì không chạy.
- **OpenAI: 0 USD.** Vì vậy sau đợt này vẫn chưa biết `gpt-6-luna` trên prod chạy tốt cỡ nào với prompt mới.
- Tắt app LLM khi viết code và khi xong.
- Thời gian khoảng 5–8 giờ, phần lớn là chờ chuỗi chạy và build. Đây là ước đoán.

## 7. Luật an toàn

- Chỉ commit local trên nhánh này, một dòng, không ghi công AI. **Không push, PR, merge, tag.**
- Chỉ chạy trên máy local. Không đụng homeserver, prod, `trend-embed`, `trend-ocr`. Không đọc `.env`.
- Chỉ ghi vào `trend_overhaul`. Giữ nguyên các chuỗi cũ để so. Không xóa database, volume, nhánh, worktree.
- Không cài thư viện mới. Ổ đĩa còn dưới 10 GB thì ngừng build image.
- Một lỗi sửa 2 lần không được thì quay về bản chạy tốt, đổi hướng một lần, vẫn không được thì ghi lại và làm phần khác.

## 8. Xong khi

1. Mọi mục ở phần 3 đã làm, hoặc ghi rõ vì sao chưa.
2. Toàn bộ test ở phần 4 xanh trên commit cuối.
3. Chuỗi 59 run chạy hết, có bảng so với đợt trước và nhận xét từng trend.
4. Các chuỗi mới mở xem được trên trang admin.
5. Có báo cáo `goal-2-report.md`, `experiments/pipeline-overhaul/REPORT.md` và `experiments/LOG.md` được cập nhật, gồm cả kết quả so Gemma với Qwen hôm 24/12 và phần đính chính Harry Kane.

Không dừng hỏi giữa chừng. Chỗ chưa chốt thì chọn cách đơn giản nhất hợp với thiết kế và ghi vào báo cáo.

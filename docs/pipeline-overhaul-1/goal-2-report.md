# Kết quả đợt sửa thứ hai

24/12/2026, nhánh `refactor/pipeline-overhaul-1`, chỉ có commit local. Đề bài: [goal-2.md](goal-2.md). Đợt trước: [goal-report.md](goal-report.md).

## Kết luận

- **Chuỗi 59 run đạt cả năm mục tiêu**: 75,7% kỳ vọng, 11/12 sự kiện lớn có trend.
- **Halloween vẫn bị bỏ sót**, cả 35 cụm. Đã có cách sửa thử tốt nhưng chưa đưa vào mã, chờ Kiệt quyết.
- **Một số topic còn lẫn**: Binance, trốn trại A2 và Phó Đức Nam chỉ có khoảng một nửa số bài đúng chuyện.
- **Đây là số của Gemma 4 31B, không phải của prod.** Prod vẫn dùng `gpt-6-luna`, chưa thử với prompt mới.

| Chỉ số | Đợt trước | Mục tiêu | Đợt này |
|---|---:|---:|---:|
| Kỳ vọng đạt | 43/66 = 65,2% | ≥ 75,4% | **53/70 = 75,7%** |
| Sự kiện lớn có trend | 7/12 | ≥ 10/12 | **11/12** |
| Trend báo sai | 0/10 | ≤ 5 | **3/15** |
| Vi phạm chủ đề phải tránh | 0 | 0 | **0** |
| ARI, mọi bài | 0,478 | ≥ 0,75 | **0,813** |
| ARI, bài được giữ | 0,548 | – | 0,895 |

- Kỳ vọng chỉ hơn mục tiêu 0,3 điểm, tức là một tiêu chí. Mẫu số khác nhau vì chỉ tính mục đo được.
- Đợt này đổi cả model lẫn luật, nên không quy phần tăng cho riêng `REVIEW_TOPICS`.
- Mốc cũ tốt nhất, v0.9.14 Valley Carve với `gpt-6-luna`, vẫn cao hơn về kỳ vọng: 82,6%.

Xem trên trang admin: chọn chuỗi `overhaul2-c-gemma`.

## Đọc từng trend

Cột cuối là tỉ lệ bài có từ khóa của chuyện ở run cuối topic còn cụm. Đếm từ khóa chỉ là ước lượng.

| Trend | Mở ở run | Đỉnh 24 giờ | Nhận xét | Bài đúng chuyện |
|---|---:|---:|---|---:|
| Bạo loạn tại Pháp | 1 | 101 | Đúng | 83% |
| Concert BIGBANG tại Hà Nội | 5 | 724 | Đúng, cuối chuỗi lẫn các concert khác | 70% |
| Đề xuất cho phép trẻ em hiến tạng | 7 | 591 | Đúng, bắt được tin Bộ Y tế bỏ đề xuất | 97% |
| iPhone Duo ra mắt tại Việt Nam | 8 | 181 | Đúng | 74% |
| California Fitness đóng cửa hàng loạt | 20 | 82 | Đúng | 90% |
| Show truyền hình thực tế Quán Nhà Haha | 33 | 85 | Đúng, mở trễ 7 ngày | 100% |
| Chung kết Olympia 2026 | 41 | 684 | Đúng | 95% |
| Vụ tấn công sàn Binance | 41 | 80 | Chuyện thật, lẫn tin Bitcoin; bị gỡ | 36% |
| Vụ án Phó Đức Nam | 42 | 127 | Đúng, lẫn tin pháp luật khác | 53% |
| Sàn Binance bị tấn công mạng | 43 | 72 | Mở lại chuyện vừa bị gỡ, vẫn lẫn | 48% |
| Kỷ niệm 10 năm Liên Quân | 55 | 54 | Chuyện thật ngoài bộ nhãn, bị tính sai | 82% |
| Bầu cử giữa kỳ Hoa Kỳ | 55 | 84 | Đúng | 88% |
| Đàm phán Nga – Ukraine | 58 | 87 | Chuyện thật ngoài bộ nhãn, bị tính sai; lẫn tin vũ khí | 65% |
| Xung đột Hoa Kỳ – Iran | 58 | 86 | Chuyện thật ngoài bộ nhãn, bị tính sai | 85% |
| Phạm nhân trốn trại A2 | 59 | 73 | Đúng, mở trễ 14 ngày, lẫn tin công an | 44% |

- Cả 15 trend đều xuất phát từ chuyện thật. Không còn ca kiểu Harry Kane.
- **Phó Đức Nam và Shark Bình là một vụ**: theo các bài đăng, hai người bị xét xử cùng phiên ngày 26/10. Bộ nhãn cũng gộp chung.
- Chỉ có một cặp trùng, là hai topic Binance, và chúng không cùng tồn tại.

## Vì sao còn sót

Các cụm có ít nhất một nửa số bài thuộc sự kiện, dạng "bị bỏ qua / tổng số":

| Sự kiện | Đợt trước | Đợt này |
|---|---:|---:|
| **Halloween** | 36/36 | **35/35** |
| iPhone Duo | 34/51 | 0/52 |
| Biểu tình Pháp | 19/59 | 0/59 |
| Quán Nhà Haha | 16/16 | 1/22 |
| Hiến tạng | 10/53 | 0/53 |
| Olympia | 9/31 | 3/28 |
| Bầu cử Mỹ | 5/5 | 0/5 |

Số cụm hai chuỗi hơi khác nhau vì gom cụm chạy lại. Gemma coi Halloween là nhiều chuyện cùng chủ đề, vì mỗi bài kể một buổi tiệc hay một người khác nhau.

**Cách sửa đã thử, chưa đưa vào mã:** thêm một đáp án cho chuyện có tên riêng, có bắt đầu và kết thúc, tuần bình thường không có. Trên 310 cụm nhãn nháp nó nhận 8/8 Halloween và 56/62 cụm chuyện thật, nhưng nhận nhầm 15/248 trong khi mốc cho phép là 12. Chi tiết: [REPORT-goal-2.md](../../experiments/pipeline-overhaul/prompts/REPORT-goal-2.md#halloween).

## Bước review làm được gì

| Kết quả | Số lần |
|---|---:|
| Giữ topic | 54 |
| Chưa chắc, tạm ngừng nhận bài lẻ | 19 |
| Gỡ | 1 |
| Xét cặp trùng, thấy khác chuyện | 2 |
| Gộp | 0 |

- **Ca gỡ duy nhất là Binance**, khoảng 30–34% bài đúng chuyện. Kiệt xem và đồng ý: xét theo dữ liệu thì gỡ đúng.
- **Điểm yếu lộ ra: bước tạo topic dễ hơn bước gỡ.** Ngay run sau, một cụm khác lại tạo topic Binance thứ hai, cũng lẫn nhiều. Một chuyện vì vậy có thể bị gỡ rồi mở lại dưới ID mới.
- **Gộp và link cũ của topic đã gộp chưa gặp ca thật nào**, nên mới chỉ được kiểm bằng test.

## Đã làm

| Mục | Kết quả |
|---|---|
| Tài liệu thiết kế, ADR-0056, tài liệu người dùng | Xong |
| Prompt | Xong; riêng câu "đáng làm topic mới" giữ prompt cũ |
| `REVIEW_TOPICS`, tóm tắt 3 câu, `EMERGING` 4 run đầu | Xong |
| Server, trang admin, trang public | Xong |
| Đặt tên | Bỏ chữ "Vụ" ở đầu, viết như người ta kể: "Binance bị hack". **Sửa giữa chừng nên chuỗi này còn tên cũ** |
| Các ngưỡng chỉnh trên giao diện | Có đủ cỡ cụm, 40 bài, 10 kênh, 3 nguồn, đóng trend, nối, gỡ, gộp. Khung 24 giờ và mốc một phần ba cố định, Kiệt đồng ý giữ |

## Test trên code cuối

| Phần | Kết quả |
|---|---|
| Processor | 257 unit, 37 tích hợp, ruff sạch |
| Server | 34 gói, 832 ca, không ca nào bỏ qua, có MongoDB và Redis thật; lint sạch |
| Trang admin | 289 unit; 44 e2e qua, 3 bỏ qua vì cần scraper hoặc stack thật; typecheck, lint, build sạch |
| Trang public | 19 test, build sạch |
| Trang tài liệu | 13 test, 119 trang, build sạch |
| Bộ chấm | 94 test, file chấm không bị sửa |

Đã mở trên stack Docker với chuỗi thật:

- Mọi trang topic public trả 200. Topic Binance bị gỡ trả 404 và báo đã gỡ. Tên cũ trong link tự dẫn về tên đúng.
- Trang admin hiện topic bị gỡ kèm lý do và nút khôi phục. Không có lỗi console hay API.

## Chi phí

**Modal 9,86 USD trên trần 10** (Gemma 9,01, `trend-embed` 0,86), OpenAI 0. App `trend-llm-gemma` đã tắt.

## Khác kế hoạch

- **Bỏ chuỗi data prod `overhaul2-e-prod`** vì hết tiền, đúng thứ tự ưu tiên đã chốt.
- **Bỏ chuỗi 8 run.** Lần đầu nó chạy nhầm image server cũ nên thiếu `REVIEW_TOPICS`; tao hủy ở run 2, build lại rồi chạy thẳng chuỗi 59 run.
- **Thời gian mỗi run không so được với đợt trước**: trung bình 141 giây, nhưng Gemma chậm hơn và tao chạy thử prompt trên cùng GPU trong lúc đó. Run lâu nhất 512 giây.
- **Bỏ dấu hiệu "bài lệch xa bài neo"** vì không tách được topic sai với topic đúng; thay bằng hỏi định kỳ mỗi 8 run.
- **Hai topic sát ranh giới bị gỡ khi thử prompt** (áp thấp khoảng 35% bài đúng, Nha Trang khoảng 37%). Vẫn bật vì khôi phục được.
- **Khôi phục một topic đã gộp nhiều tầng** chưa trả hết bài về đúng topic gốc.
- Nhãn là nhãn nháp, Kiệt chưa duyệt.

# Review topic

> 24/12/2026. Luồng **đã chốt**, đang làm theo [goal-2.md](goal-2.md). Bước mới `REVIEW_TOPICS`, nằm sau [`MATCH_TOPICS`](topic-matching.md) và trước [`ANALYZE_TOPICS`](topic-analysis.md).

**Tóm tắt.** Bước này trả lời hai câu cho mỗi run: topic nào không còn đúng chuyện gốc, và hai topic nào thật ra là một. Code tìm chỗ đáng nghi, LLM quyết, không chắc thì giữ nguyên.

## 1. Vì sao cần

Bước 9 chấm từng cụm một lần. Sai ở lần đó thì không có gì sửa lại:

- **Topic gom lẫn vẫn sống.** Topic "Harry Kane đoạt Quả bóng Vàng" chỉ có 94/657 bài nhắc tới Kane hoặc giải. Từ run thứ hai không cụm nào được nối vào nữa, nhưng nó vẫn hút tin bóng đá theo đường bài lẻ và giữ trend tới hết chuỗi. Topic "Đánh con khi lái xe" có 153 bài lúc tạo, chỉ khoảng 20 bài đúng chuyện.
- **Topic trùng.** Thân Nhơn, BIGBANG, U-17 mỗi chuyện có từ hai topic. Hai topic trùng còn làm bài lẻ không vào được bên nào, vì luật đòi hơn topic đứng nhì 0,05.

## 2. Luồng

![Luồng review topic](images/review-topics-proposed.png)

Phần A chạy trước để không gộp nhầm vào một topic đang sai.

### Phần A: gỡ topic sai

**Dấu hiệu đáng nghi**, dính một là đủ:

| Dấu hiệu | Chi tiết |
|---|---|
| Cụm chính bị bỏ qua | Cụm chứa nhiều bài nhất của topic không được dùng vì không phải một chuyện. Topic dưới 4 run: 1 lần. Topic từ 4 run: 4 run liền |
| Lệch gốc | Bài hiện tại khác xa các bài neo lúc topic ra đời |
| Đang theo dõi | Lần trước LLM không chắc |

Topic mới bị hỏi sớm hơn vì nó mới được công nhận một lần, thêm một lần bị bỏ qua là tỉ số 1–1. Dấu hiệu chỉ dẫn tới việc **hỏi**, không tự gỡ: biểu tình Pháp và iPhone Duo là chuyện thật mà cụm vẫn bị bỏ qua nhiều lần.

**Câu hỏi:** trong 30 bài mẫu, bao nhiêu bài đúng chuyện gốc?

| Trả lời, chắc từ 70% | Xử lý |
|---|---|
| Dưới nửa | Lưu trữ topic, đóng trend, không nhận cụm hay bài lẻ nữa |
| Quá nửa hoặc gần hết | Giữ như thường |
| Không chắc | Giữ nhưng ngừng nhận bài lẻ, run sau hỏi lại |

### Phần B: gộp topic trùng

**Tìm cặp** theo hai cách: độ giống của hai vector trung bình sau khi trừ tâm, hoặc tỉ lệ bài từng nằm ở cả hai topic. Chỉ hỏi cặp chưa từng được LLM nói là khác chuyện.

Cùng chuyện thì gộp vào topic ra đời trước: chuyển bài và diễn biến sang, giữ trend mở sớm hơn, link cũ dẫn về topic còn lại.

## 3. Luật chung

- **Không xóa dữ liệu.** Luôn ghi lý do. Admin hoàn tác được; topic đã hoàn tác thì máy không tự động đụng lại.
- **Không đụng topic người dùng đã sửa tay.**
- **Tắt LLM thì bỏ qua cả bước.** LLM lỗi thì giữ nguyên, run sau xét lại.
- **Topic bị gỡ vì sai khác topic lưu trữ vì hết bài.** Loại sau vẫn được nối lại khi chuyện quay lại.

## 4. Giới hạn

- Không cứu được chuyện bị bỏ sót ở bước 9.
- Topic sai ở run đầu vẫn có thể hiện khoảng 6 giờ, tới run sau.
- LLM chấm sai mà rất tự tin thì bước này cũng sai theo.

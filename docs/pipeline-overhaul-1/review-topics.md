# Review topic

> 24/12/2026. **Đã chốt**, đã code trên nhánh `refactor/pipeline-overhaul-1`. Bước `REVIEW_TOPICS`, nằm sau [`MATCH_TOPICS`](topic-matching.md) và trước [`ANALYZE_TOPICS`](topic-analysis.md). Kết quả đo: [goal-2-report.md](goal-2-report.md).

**Tóm tắt.** Bước này trả lời hai câu: topic nào không còn đúng chuyện gốc, và hai topic nào thật ra là một. Code chọn topic và cặp cần hỏi, LLM quyết, không chắc thì chưa làm gì.

## 1. Vì sao cần

Bước 9 chấm từng cụm một lần. Sai ở lần đó thì không có gì sửa lại:

- **Topic gom lẫn vẫn sống.** Topic "Harry Kane đoạt Quả bóng Vàng" chỉ có 94/657 bài nhắc tới Kane hoặc giải. Từ run thứ hai không cụm nào được nối vào nữa, nhưng nó vẫn hút tin bóng đá theo đường bài lẻ và giữ trend tới hết chuỗi. Topic "Đánh con khi lái xe" có 153 bài lúc tạo, chỉ khoảng 20 bài đúng chuyện.
- **Topic trùng.** Thân Nhơn, BIGBANG, U-17 mỗi chuyện có từ hai topic. Hai topic trùng còn làm bài lẻ không vào được bên nào, vì luật đòi hơn topic đứng nhì 0,05.

## 2. Luồng

![Luồng review topic](images/review-topics-proposed.png)

Phần A chạy trước để không gộp nhầm vào một topic đang sai.

### Phần A: gỡ topic sai

**Khi nào hỏi**, đúng một dòng là đủ:

| Lý do hỏi | Chi tiết |
|---|---|
| Cụm chính bị bỏ qua | Cụm chứa nhiều bài nhất của topic không được dùng vì không phải một chuyện. Topic dưới 4 run: hỏi ngay. Topic từ 4 run: hỏi khi bị bỏ qua 4 run liền |
| Tới kỳ | Run thứ hai của topic, rồi cứ 8 run (2 ngày) một lần |
| Lần trước chưa xong | LLM chưa chắc hoặc bị lỗi |

Topic mới bị hỏi sớm hơn vì nó mới được công nhận một lần, thêm một lần bị bỏ qua là tỉ số 1–1. Lý do hỏi **không tự gỡ** được topic: biểu tình Pháp và iPhone Duo là chuyện thật mà cụm vẫn bị bỏ qua nhiều lần.

**Câu hỏi:** trong 30 bài mẫu, bao nhiêu bài nói đúng chuyện gốc?

| Trả lời, chắc từ 70% | Xử lý |
|---|---|
| Dưới một phần ba | Gỡ topic: đóng trend, không nhận cụm hay bài lẻ nữa |
| Hơn một nửa | Giữ như thường |
| Từ một phần ba tới một nửa, hoặc không chắc | Giữ nhưng tạm ngừng nhận bài lẻ, run sau hỏi lại |

Mốc là một phần ba chứ không phải một nửa, vì chuyện thật có thể nằm trong cụm rộng: vụ Binance bị tấn công lẫn với nhiều bài bình luận Bitcoin hằng ngày. Gỡ ở mức một nửa thì mất luôn chuyện đó.

### Phần B: gộp topic trùng

**Tìm cặp:** hai vector trung bình giống nhau từ 0,85 sau khi trừ tâm, **hoặc** từng chung ít nhất 30% số bài của topic nhỏ hơn. Cần cả hai cách, vì hai nửa của cùng một concert chỉ giống nhau 0,63 nhưng đã đổi qua lại một phần ba số bài. Bỏ qua cặp LLM đã nói là khác chuyện.

**Câu hỏi:** hai topic là cùng một chuyện, một cái là phần của cái kia, hay khác chuyện? Chỉ gộp khi chắc từ 70% là **cùng một chuyện**. "Một phần của nhau" không gộp: đề xuất môn thi mới là chuyện riêng, không phải cả kỳ Đại hội.

**Gộp vào topic ra đời trước.** Mỗi topic tối đa một lần gộp trong một run.

| Thứ được chuyển | Cách chuyển |
|---|---|
| Bài | Toàn bộ sang topic còn lại |
| Trend | Cả hai cùng có trend mở thì trend mở sớm hơn sống, trend kia đóng với lý do `TOPIC_MERGED` |
| Diễn biến | Chỉ những ngày topic còn lại chưa có gì, để không kể một việc hai lần |
| Link public cũ | Tự chuyển hướng sang topic còn lại |

## 3. Luật chung

- **Không xóa dữ liệu.** Mỗi lần hỏi ghi một dòng trong `topic_checks`: vì sao hỏi, LLM trả lời gì, đã làm gì. Trang topic trên admin hiện đủ lịch sử này.
- **Khôi phục được trên admin.** Bài và trend quay về topic cũ, và bước này không đụng tới topic đó nữa. Trend đã đóng thì không tự mở lại. Nếu topic còn lại cũng đã bị gộp tiếp vào topic khác thì phải khôi phục nó trước.
- **Không đụng topic người dùng đã sửa tay:** đã ẩn, đổi tên, đổi lĩnh vực, khôi phục, hoặc có trend bị người dùng bỏ.
- **Tắt LLM thì bỏ qua cả bước.** LLM lỗi thì giữ nguyên, run sau hỏi lại.
- **Topic bị gỡ khác topic lưu trữ vì hết bài.** Loại sau vẫn được nối lại khi chuyện quay lại.

Mọi con số ở trên chỉnh được trong nhóm "Kiểm tra chủ đề" của trang cấu hình, gồm hai công tắc tắt riêng phần A và phần B.

## 4. Phương án đã loại

| Phương án | Vì sao loại |
|---|---|
| Đo độ lệch giữa bài hiện tại và bài neo để biết topic lạc chuyện | Số đo không tách được topic sai với topic đúng. Thay bằng hỏi định kỳ |
| Gỡ khi dưới một nửa số bài đúng chuyện | Gỡ oan iPhone Duo, Binance, Olympia, Đại hội |
| Hỏi "cùng một chuyện không?" với hai đáp án | Gộp nhầm chuyện con vào chuyện lớn 3/69 cặp. Thêm đáp án "một phần" còn 0/69 |

## 5. Giới hạn

- Không cứu được chuyện bị bỏ sót ở bước 9.
- Topic sai ở run đầu vẫn hiện khoảng 6 giờ, tới run sau.
- LLM chấm sai mà rất tự tin thì bước này cũng sai theo.
- Topic có khoảng 35% bài đúng chuyện nằm sát ranh giới, LLM có thể gỡ.
- Khôi phục một chuỗi gộp nhiều tầng có thể trả thiếu bài của lần gộp đầu.

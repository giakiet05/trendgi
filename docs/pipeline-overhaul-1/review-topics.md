# Review topic

> Thêm ngày 24/12/2026, sau thiết kế ban đầu. **Đang chạy, bản v0.9.30.** Phần B đổi luật ở v0.9.29 ([ADR-0060](../adr/0060-one-event-one-topic.md)). Bước `REVIEW_TOPICS`, nằm sau [`MATCH_TOPICS`](topic-matching.md) và trước [`ANALYZE_TOPICS`](topic-analysis.md). Phần A đổi lại cùng ngày trong [đợt sửa thứ ba](goal-3.md). Kết quả đo: [goal-3-report.md](goal-3-report.md).

**Tóm tắt.** Bước này trả lời hai câu: topic nào không còn đúng chuyện gốc, và hai topic nào thật ra là một. Mọi topic được hỏi ở mọi run, kể cả run tạo ra nó. Code chọn cặp cần so, LLM quyết, không chắc thì chưa làm gì.

## 1. Vì sao cần

Bước 9 chấm từng cụm một lần. Sai ở lần đó thì không có gì sửa lại:

- **Topic gom lẫn vẫn sống.** Topic "Harry Kane đoạt Quả bóng Vàng" chỉ có 94/657 bài nhắc tới Kane hoặc giải. Từ run thứ hai không cụm nào được nối vào nữa, nhưng nó vẫn hút tin bóng đá theo đường bài lẻ và giữ trend tới hết chuỗi. Topic "Đánh con khi lái xe" có 153 bài lúc tạo, chỉ khoảng 20 bài đúng chuyện.
- **Topic trùng.** Thân Nhơn, BIGBANG, U-17 mỗi chuyện có từ hai topic. Hai topic trùng còn làm bài lẻ không vào được bên nào, vì luật đòi hơn topic đứng nhì 0,05.

## 2. Luồng

![Luồng review topic](images/review-topics-proposed.png)

Phần A chạy trước để không gộp nhầm vào một topic đang sai.

### Phần A: gỡ topic sai

**Khi nào hỏi:** mọi topic, mọi run. Topic đang có thì hỏi ở bước này. Topic vừa tạo thì hỏi ngay sau khi bước 10 viết xong danh tính gốc, vì trước đó chưa có gì để so. Topic dưới 10 bài trong run thì bỏ qua.

**Câu hỏi:** hỏi riêng từng bài trong 30 bài mẫu, bài này có nói đúng chuyện gốc không. Code đếm số bài đúng. Trước v0.9.24 LLM phải tự đếm cả 30 bài và hay đếm sai ([REPORT](../../experiments/topic-questions/REPORT.md)).

| Số bài đúng chuyện | Topic chưa từng đạt | Topic đã từng đạt |
|---|---|---|
| Hơn một nửa | Đạt | Đạt |
| Từ một phần ba tới một nửa | Theo dõi | Theo dõi |
| Dưới một phần ba | **Gỡ ngay** | Lần đầu thì theo dõi, **run liền sau vẫn vậy thì gỡ** |

- **Đạt** thì topic được [mở trend](detect-trends.md).
- **Theo dõi** thì chưa mở được trend mới. Trend đang mở vẫn chạy tiếp.
- **Gỡ** thì đóng trend, topic rời mọi danh sách.
- Lần hỏi bị lỗi thì không tính là đạt hay trượt.

Topic đã từng đạt được thêm một run, vì một câu trả lời lạ không nên xóa một chuyện đang đúng. Lần hỏi thứ hai đọc 30 bài khác, nếu không thì chỉ là hỏi lại đúng câu cũ.

Mốc là một phần ba chứ không phải một nửa, vì chuyện thật có thể nằm trong cụm rộng: vụ Binance bị tấn công lẫn với nhiều bài bình luận Bitcoin hằng ngày. Gỡ ở mức một nửa thì mất luôn chuyện đó.

**Nhớ topic vừa gỡ.** Trong 7 ngày sau khi gỡ, một cụm sắp thành topic mới mà chung ít nhất 30% số bài với topic đó (tính trên bên ít bài hơn) thì được LLM so với nó trước:

| Cụm có cùng chuyện với topic đã gỡ không? | Xử lý |
|---|---|
| Cùng chuyện, và hơn một nửa số bài đúng chuyện | Khôi phục topic cũ, giữ ID và tên |
| Cùng chuyện, nhưng chưa đạt | Topic vẫn bị gỡ, không tạo topic mới |
| Khác chuyện | Tạo topic mới như thường |

Không có phần này thì "Binance bị hack" bị gỡ rồi tạo lại ba lần, ra bốn trend cùng tên.

### Phần B: gộp topic trùng

**Tìm cặp:** hai vector trung bình giống nhau từ 0,70 sau khi trừ tâm, **hoặc** từng chung ít nhất 30% số bài của topic nhỏ hơn. Cần cả hai cách, vì hai nửa của cùng một concert chỉ giống nhau 0,63 nhưng đã đổi qua lại một phần ba số bài. Topic đang "theo dõi" cũng được so. Bỏ qua cặp LLM đã nói là khác chuyện.

**Câu hỏi** có bốn đáp án: cùng một chuyện, topic 1 nằm trong topic 2, topic 2 nằm trong topic 1, khác chuyện. "Nằm trong" chỉ dùng khi topic lớn là **sự kiện có tên và có thời hạn**, như một mùa giải hay một dịp lễ của một năm. Một người, một xung đột hay một lĩnh vực thì không chứa chuyện khác.

| Trả lời | Xử lý |
|---|---|
| Ba đáp án đầu cộng lại từ 70% | Gộp, không cần chung nhiều bài |
| Khác chuyện từ 70% | Để riêng, không hỏi lại. Đổi câu hỏi thì được hỏi lại một lần |
| Không bên nào tới 70% | Để riêng, run sau hỏi lại |

**Giữ topic rộng hơn,** dù nó sinh sau. Không rõ bên nào rộng hơn thì giữ topic ra đời trước.

**Một topic nhận được nhiều topic trong một run.** Topic vừa bị gộp thì thôi, topic vừa nhận thêm thì chưa bị gộp tiếp. Nhờ vậy không có chuỗi gộp dây chuyền trong một run.

**Topic mới trùng tên** được gộp sớm hơn, ngay trong run nó sinh ra: [gộp trùng tên](topic-analysis.md#gộp-topic-trùng-tên).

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
| Hỏi ở run thứ hai rồi mỗi 8 run | Topic Harry Kane sống 9 run và mở trend trước khi bị gỡ |
| Nâng mức chắc từ 70% lên cao hơn để chặn Harry Kane | Ca đó do LLM chấm nhầm ở bước 9; hỏi lại ngay ở run tạo thì bắt được mà không đụng ngưỡng |
| Đo độ lệch giữa bài hiện tại và bài neo để biết topic lạc chuyện | Số đo không tách được topic sai với topic đúng. Thay bằng hỏi mọi run |
| Gỡ khi dưới một nửa số bài đúng chuyện | Gỡ oan iPhone Duo, Binance, Olympia, Đại hội |
| Hỏi "cùng một chuyện không?" với hai đáp án | Gộp nhầm chuyện con vào chuyện lớn 3/69 cặp. Thêm đáp án "một phần" còn 0/69 |
| Là một phần thì chỉ gộp khi chung từ nửa số bài (trước v0.9.29) | Môn thi và cả đại hội thường ít bài chung, nên cứ để riêng mãi. Bỏ ở v0.9.29 |
| Luôn giữ topic ra đời trước | Topic con sinh trước thì tên hẹp hơn nội dung: "Bóng chuyền tại Đại hội" nuốt cả Đại hội |

## 5. Giới hạn

- Không cứu được chuyện bị bỏ sót ở bước 9.
- Topic thật mà cụm còn lẫn ở run đầu thì mở trend trễ, tới khi hơn một nửa số bài đúng chuyện.
- LLM chấm sai mà rất tự tin thì bước này cũng sai theo.
- Topic có khoảng 35% bài đúng chuyện nằm sát ranh giới, LLM có thể gỡ. Cụm sạch lên trong 7 ngày thì topic tự quay lại.
- Khôi phục một chuỗi gộp nhiều tầng có thể trả thiếu bài của lần gộp đầu.

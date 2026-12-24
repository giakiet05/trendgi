# Chọn model lab và thử prompt cho đợt sửa thứ hai

24/12/2026. Bối cảnh: [REPORT.md](../REPORT.md), đề bài: [goal-2.md](../../../docs/pipeline-overhaul-1/goal-2.md).

## Kết luận

- **Gemma 4 31B thay Qwen ở lab.** Trên cùng 310 cụm, nó giữ 53/62 cụm chuyện thật, `gpt-6-luna` 36/62, Qwen 31/62.
- **Prod vẫn dùng `gpt-6-luna`**, nên số đo bằng Gemma không phải số của prod.
- **Hai câu hỏi mới của bước review đạt sau hai vòng sửa.** Câu "đáng làm topic mới" giữ prompt cũ vì bản mới giữ nhầm nhiều hơn.

## So ba model, câu "một chuyện"

310 cụm của 8 run cuối, ngưỡng 0,7. 62 cụm là chuyện thật theo nhãn nháp.

| | `gpt-6-luna` | Qwen3.6-35B | Gemma 4 31B |
|---|---:|---:|---:|
| Cụm chuyện thật được giữ | 36/62 | 31/62 | **53/62** |
| Halloween (xem [đính chính](#halloween)) | 2/8 | 0/8 | 7/8 |
| iPhone Duo | 0/8 | 0/8 | 7/8 |
| Biểu tình Pháp | 1/8 | 0/8 | 5/8 |
| Cụm khác bị giữ | 10/248 | 10/248 | 12/248 |

- Gemma chậm: khoảng 1,1 câu mỗi giây trên một GPU, nạp model mất khoảng 264 giây.
- Điểm của Gemma gần như chỉ có 0 hoặc 1, nên chỉnh ngưỡng ít tác dụng.

## Đính chính ca Harry Kane

Đợt trước tao đọc topic "Harry Kane đoạt Quả bóng Vàng" theo tên và tóm tắt rồi tính là trend đúng. **Kết luận đó sai.** Đếm trên bài thì chỉ 94/657 bài nhắc tới Kane hoặc giải; phần còn lại là tin bóng đá khác.

- Lỗi tạo topic là của Qwen: nó chấm cụm đầu tiên là một chuyện. Gemma loại cả 26 cụm loại này.
- Lỗi để topic sống tới cuối chuỗi là của thiết kế: không bước nào kiểm tra lại topic. Vì vậy có thêm `REVIEW_TOPICS`.
- Bộ chấm không bắt được ca này, nên "0 trend sai" của chuỗi C là lạc quan hơn thực tế.

## Prompt

| Câu hỏi | Cần đạt | Kết quả với Gemma | Quyết định |
|---|---|---|---|
| Cụm thuộc topic cũ nào | ≥ 10/11, nhầm ≤ 3/114 | 11/11 cụm được giữ, nhầm 1/114 | Giữ prompt, đổi thứ tự xét |
| Cụm đáng làm topic mới, prompt cũ | ≥ 53/62, nhầm ≤ 12/248, Halloween ≥ 7/8 | 53/62, 12/248, 7/8 | **Dùng** |
| Cụm đáng làm topic mới, prompt viết lại | như trên | 59/62 nhưng nhầm 20/248 | Bỏ |
| Topic còn đúng chuyện gốc | Kane và "đánh con" bị gỡ, topic đúng không bị gỡ | Kane bị gỡ cả 7 run thử, "đánh con" cả 2 run | Bật |
| Hai topic có trùng, vòng 1 | gộp nhầm 0 | 13/13, nhầm 3/69 | Sửa tiếp |
| Hai topic có trùng, vòng 2, thêm đáp án "một phần" | gộp nhầm 0 | 12/13, nhầm 0/69 | Bật |
| Viết tóm tắt và diễn biến | 3 câu, có mốc, không chép nhau | 19/19 lần đầu và 19/19 lần cập nhật, 63–87 từ, 2–5 mốc | Dùng |

**Kiểm trên topic không nhìn tới lúc sửa prompt:** Gemma muốn gỡ 8 topic của chuỗi prod. Đọc tay: 6 topic gỡ đúng, 2 topic ở sát ranh giới (áp thấp tháng 12 còn khoảng 35% bài đúng, hỗn chiến Nha Trang khoảng 37%). Không topic sạch nào bị gỡ. Theo đúng chữ của điều kiện thì hai ca này có thể coi là gỡ oan; tao vẫn bật vì phần lớn bài của chúng đã lạc chuyện, và gỡ rồi khôi phục được.

**Ba ngưỡng đã đo:**

| Ngưỡng | Kết quả |
|---|---|
| Độ lệch so với bài neo | Không tách được topic sai với topic đúng nên bỏ, thay bằng hỏi định kỳ mỗi 8 run |
| Độ giống để xét gộp | Chọn 0,85 sau khi trừ tâm; cặp được LLM hỏi lại nên lấy rộng cũng không tự gộp |
| Tỉ lệ bài chung | 30% số bài của topic nhỏ hơn; bắt được hai nửa BIGBANG chỉ giống nhau 0,63 |

## Halloween

**Đính chính: số 7/8 ở trên gây hiểu nhầm.** Bảy cụm đó được chấm khi trong câu hỏi đã có sẵn topic Halloween để so. Cụm duy nhất chưa có topic nào thì trượt. Chấm lại không kèm topic, câu hiện tại nhận 0/6, và chuỗi `overhaul2-c-gemma` bỏ qua cả 35 cụm Halloween.

Thử hai cách chỉ thêm một đáp án, giữ nguyên phần còn lại:

- **Dịp lễ:** lễ hội trong năm có tên riêng.
- **Luật chung:** chuyện có tên riêng, có bắt đầu và kết thúc, tuần bình thường không có. Đáp án "cùng lĩnh vực" nói rõ thêm rằng giá vàng, tiền số, chứng khoán, thời tiết, bóng đá là chuyện tuần nào cũng có.

| 216 cụm có nhãn nháp, ngưỡng 0,7 | Hiện tại | Viết lại cả câu | Dịp lễ | Luật chung |
|---|---:|---:|---:|---:|
| Halloween | 0/6 | 6/6 | 6/6 | 6/6 |
| Cụm chuyện thật được nhận | 32/45 | 41/45 | 38/45 | 39/45 |
| Cụm khác bị nhận | 9/171 | 15/171 | 9/171 | 11/171 |

- 216 cụm là phần đã chấm kịp cả bốn cách trước khi dừng để giữ trần chi phí.
- Trên đủ 310 cụm: luật chung nhận 56/62, 8/8 Halloween, nhầm 15/248; viết lại cả câu nhận 59/62, nhầm 20/248. Cả hai vượt mốc nhầm 12.
- Một phần "nhầm" là chuyện thật ngoài bộ nhãn, như Liên Quân 10 tuổi và phạm nhân trốn trại A2.
- Đếm từ khóa không thay được luật này: "bitcoin" có trong tới 98% bài của một cụm, "halloween" 74–91%.
- **Đã đưa luật chung vào mã** (`cluster-judge-v2`) và giữ lại sau chuỗi `overhaul2-d-occasion`, xem [kết quả](../../../docs/pipeline-overhaul-1/goal-2-report.md#bổ-sung-luật-dịp-có-tên). Bộ thử chưa có Tết, bão hay giải đấu lớn nên chưa biết luật chung đúng tới đâu với các loại đó.

Nguyên văn đáp án của luật chung:

> `NAMED_OCCASION`: Most posts are about one happening that has its own name and a limited time: a holiday, festival, season of a show, tournament, exam, storm, release or online challenge of this year. The posts may come from many separate people and places. It must be something that starts and ends, and that an ordinary week does not have.
>
> `ONE_FIELD`: Posts share a field or theme but are about many separate events, cases or people. This includes subjects people post about every week, such as gold or coin prices, stocks, weather, football, health, traffic or crime news, even when most posts use the same word.

## Giới hạn

Nhãn là nhãn nháp, Kiệt chưa duyệt. Các cặp trùng và topic sai có ít nên tỉ lệ dao động lớn khi thêm vài ca.

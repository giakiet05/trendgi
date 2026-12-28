# 9. Nối cụm vào topic (`MATCH_TOPICS`)

**Tóm tắt.** Mỗi run gom cụm lại từ đầu, nên cụm không biết mình là ai. Bước này trả lời: cụm này là topic cũ nào, là topic mới, hay nên bỏ? LLM đọc nội dung để quyết định, code chỉ chuẩn bị dữ liệu và áp ngưỡng.

## 1. Vào và ra

| | |
|---|---|
| **Nhận** | Các cụm của run, các topic đã có |
| **Trả** | Mỗi cụm một kết luận: nối, tạo mới hoặc bỏ. Mỗi bài thuộc nhiều nhất một topic |
| **Ghi vào** | `topics`, `topic_assignments`, `run_clusters` (lý do của từng cụm) |
| **LLM** | 1 lời gọi Decisions cho mỗi cụm |

## 2. Ví dụ thật

Run 06:00 ngày 15/12/2026 trong backtest v0.9.24, có 52.777 bài. Bước này xét 177 cụm: nối 52, tạo mới 6, bỏ 119. Có 14.265 bài (27%) vào được topic.

| Cụm | Chung bài với topic cũ | LLM chấm | Kết quả |
|---|---|---|---|
| U-17 World Cup, 345 bài | 265 bài | Cùng chuyện 0,96 | Nối. Topic giữ một ID suốt 28 run |
| Fed họp lãi suất, 238 bài | **0 bài** | Cùng chuyện 0,94 | Vẫn nối, vì nội dung là một chuyện |
| Bóng đá châu Âu, 1.314 bài | Chứa cả 148 bài của topic "Manchester United thua Crystal Palace" | Một chuyện 0,01 | Bỏ. Topic nhỏ không bị cụm lớn nuốt |
| Một đợt bán hàng, 211 bài | 1 bài | Một chuyện 0,80, quảng cáo 0,97 | Bỏ |
| TikToker Đan Thy qua đời, 114 bài | 94 bài | Cùng chuyện **0,65** | Hụt ngưỡng 0,70 nên **tạo topic trùng**, chờ bước sau gộp |

## 3. Cách chạy

![Nối cụm vào topic](images/09-match-topics.png)

- **Ô 2.** Gần nghĩa chỉ dùng để đề cử, không dùng để quyết định. Hai chuyện bóng đá khác nhau cũng rất gần nghĩa.
- **Ô 3.** Decisions API chỉ chấm xác suất cho câu hỏi có sẵn, nên LLM không bịa ra topic được. Mỗi câu phải từ 0,70 mới tính là "có".
- **Ô 4 hỏi trước ô 5.** Chuyện đã biết thì nối luôn, không để mất cụm chỉ vì lần này trông hơi rộng.
- **Ô 5.** "Dịp có tên" là thứ có tên riêng, có bắt đầu và kết thúc. "Halloween 2026" được, "tin bóng đá" không.
- **Ô 7.** Chỉ xét topic bị gỡ có chung từ 30% số bài. Không có ô này thì topic sai vừa gỡ xong, run sau lại sinh ra.

### Gom lần 2

Chuyện nhỏ hay chìm trong cụm tạp rồi bị bỏ cùng cụm đó, nên phần còn lại được gom thêm một lần.

![Gom lần 2](images/09-regroup.png)

Ví dụ cùng run: chuyện người đàn ông Đà Nẵng cứu người trước mũi tàu hỏa nằm trong một cụm tạp 420 bài và bị bỏ. Lần 2 tách ra được cụm 97 bài, LLM chấm cùng chuyện 0,94 và nối lại đúng topic. Lần 2 gom ra 275 cụm nhưng chỉ hỏi LLM 54 cụm đáng hỏi.

### Khi không có LLM

| Tình huống | Cách làm |
|---|---|
| Một lời gọi lỗi | Chỉ nối khi 70% bài của cụm từng thuộc topic **và** cụm giữ 25% bài của topic. Không đạt thì để run sau, không tạo topic mới |
| Tắt hẳn LLM | Cùng luật trên, nhưng không đạt thì tạo topic mới. Không gom lần 2, không lọc được chủ đề chung và quảng cáo |

## 4. Các con số

Đều chỉnh được trên trang cấu hình, trừ mốc 7 ngày.

| Số | Ý nghĩa |
|---|---|
| 30% | Tỉ lệ bài tiếng Việt tối thiểu của cụm |
| 3 topic, 30 bài | LLM được đọc trong mỗi lời gọi |
| 0,70 | Xác suất tối thiểu để tính là "có" |
| 70% và 25% | Luật nối bằng bài trùng, khi không có LLM |
| 40 bài | Cụm nhỏ nhất ở lần gom 2 |
| 7 ngày | Thời gian nhớ topic đã gỡ |

## 5. Vì sao làm vậy

- **Đếm bài trùng không đủ.** Nó không biết các bài đó có đúng chuyện hay không, nên một topic có thể trôi sang chuyện khác mà vẫn giữ ID.
- **Chỉ dùng độ gần nghĩa cũng không được.** Hai chuyện bóng đá khác nhau giống nhau hơn hai mảnh của U-17 ([số đo](../../../experiments/topic-same-story-pairs/REPORT.md)).
- **LLM chấm tốt trên bộ thử nhỏ:** đúng 47/48 câu "có phải một chuyện", nhận đúng 11/11 cụm cùng chuyện, nối nhầm 2/30. Nhãn do AI gán, đo với model và cụm trước đây ([số đo](../../../experiments/topic-matching-llm/REPORT.md)).
- **Danh tính topic khóa từ đầu.** Bước này không bao giờ sửa tên hay mô tả gốc của topic, nên mọi run đều so với cùng một mốc.

## 6. Giới hạn

- **Tạo topic trùng** khi LLM chấm hụt ngưỡng, như ca Đan Thy. `REVIEW_TOPICS` gộp lại ở run sau, và topic mới giống topic cũ phải đợi một run mới được mở trend.
- **Topic mất cụm thì run đó đếm 0 bài.** Trend không đóng ngay, vì phải nguội 8 run liền.
- **Chuyện quá ít bài** vẫn mất, vì lần 2 chỉ hỏi cụm đủ nóng hoặc thuộc topic cũ.

## 7. Hội đồng có thể hỏi

**Sao không để LLM gom cụm luôn?** Một run có hơn 50.000 bài. HDBSCAN gom rẻ và chạy lại ra cùng kết quả; LLM chỉ đọc 30 bài mỗi cụm.

**LLM trả lời sai thì sao?** Có `REVIEW_TOPICS` soát lại mọi topic ở mọi run: sai chuyện thì gỡ, trùng thì gộp. Topic chưa đạt lần soát thì không được mở trend.

**Bỏ 73% số bài có phí không?** Phần đó là chủ đề chung, quảng cáo và bài không thuộc cụm nào. Hệ thống tìm chuyện cụ thể, không phân loại mọi bài.

**Vì sao ngưỡng là 0,70?** Đây là mức chọn rồi kiểm trên bộ thử, không phải mức tối ưu đã chứng minh. Thấp hơn thì dễ nối nhầm, cao hơn thì sinh nhiều topic trùng.

## Code

- [match_topics.py](../../../apps/processor/src/trend_processor/steps/match_topics.py): thứ tự chạy của bước
- [matching.py](../../../apps/processor/src/trend_processor/processing/matching.py): luật quyết định
- [cluster_judge.py](../../../apps/processor/src/trend_processor/processing/cluster_judge.py): câu hỏi gửi LLM
- [regroup.py](../../../apps/processor/src/trend_processor/processing/regroup.py): gom lần 2

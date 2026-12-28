# 9. Nối cụm vào topic (`MATCH_TOPICS`)

**Tóm tắt.** Mỗi run gom cụm lại từ đầu, nên cụm không biết mình là ai. Bước này trả lời: cụm này là topic cũ nào, là topic mới, hay nên bỏ? LLM đọc nội dung để quyết định, code chỉ chuẩn bị dữ liệu và áp ngưỡng.

## 1. Vào và ra

| | |
|---|---|
| **Nhận** | Các cụm của run, các topic đã có |
| **Trả** | Mỗi cụm một kết luận: nối, tạo mới hoặc bỏ. Mỗi bài thuộc nhiều nhất một topic |
| **Ghi vào** | `topics`, `topic_assignments`, `run_clusters` (lý do của từng cụm) |
| **LLM** | 1 lời gọi Decisions cho mỗi cụm. Cụm sắp thành topic mới có thể thêm 1 lời gọi, để so với topic đã gỡ |

## 2. Ví dụ thật

Run 06:00 ngày 15/12/2026 trong backtest v0.9.24, có 52.777 bài. Bước này xét 177 cụm: nối 52, tạo mới 6, bỏ 119. Có 14.265 bài (27%) vào được topic.

| Cụm | Chung bài với topic cũ | LLM chấm | Kết quả |
|---|---|---|---|
| U-17 World Cup, 345 bài | 265 bài | Cùng chuyện 0,96 | Nối. Topic giữ một ID suốt 28 run |
| Fed họp lãi suất, 238 bài | **0 bài** | Cùng chuyện 0,94 | Vẫn nối, vì nội dung là một chuyện |
| Bóng đá châu Âu, 1.314 bài | Chứa cả 148 bài của topic "Manchester United thua Crystal Palace" | Một chuyện 0,01 | Bỏ. Topic nhỏ không bị cụm lớn nuốt |
| Một đợt bán hàng, 211 bài | 1 bài | Một chuyện 0,80, quảng cáo 0,97 | Bỏ |
| TikToker Đan Thy qua đời, 114 bài | 94 bài | Cùng chuyện **0,65** | Hụt ngưỡng 0,70 nên **tạo topic trùng**. Theo luật hiện tại thì về topic cũ, nhờ khóa mềm (ô 7) |

## 3. Cách chạy

Bước này có ba phần, chạy nối tiếp:

![Ba phần của bước nối](images/09-regroup.png)

- **Phần 1, xét cụm chính.** Mỗi cụm nhận một kết luận: nối, tạo mới hoặc bỏ.
- **Phần 2, gom lại bài sót.** Chuyện nhỏ hay chìm trong cụm tạp rồi bị bỏ cùng cụm đó, nên phần còn lại được gom thêm một lần. Cụm quảng cáo và cụm tiếng nước ngoài không được gom lại.
- **Phần 3, xét cụm vừa gom.** Cùng câu hỏi, cùng luật với phần 1.

**Vì sao gom lần hai nằm ở đây, không nằm ở bước 8?** Vì nó cần kết luận của phần 1. Phải biết cụm nào "không phải một chuyện" thì mới biết bài nào còn sót.

Ví dụ cùng run: chuyện người đàn ông Đà Nẵng cứu người trước mũi tàu hỏa nằm trong một cụm tạp 420 bài và bị bỏ. Lần 2 tách ra được cụm 97 bài, LLM chấm cùng chuyện 0,94 và nối lại đúng topic. Lần 2 gom ra 275 cụm nhưng chỉ hỏi LLM 54 cụm đáng hỏi.

### Xét một cụm

![Nối cụm vào topic](images/09-match-topics.png)

- **Ô 2.** Gần nghĩa chỉ dùng để đề cử, không dùng để quyết định. Hai chuyện bóng đá khác nhau cũng rất gần nghĩa.
- **Ô 3.** Decisions API chỉ chấm xác suất cho câu hỏi có sẵn, nên LLM không bịa ra topic được. Mỗi câu phải từ 0,70 mới tính là "có".
- **Ô 3, thế nào là cùng chuyện.** Thứ diễn ra **bên trong** một sự kiện có tên thì tính, như một trận trong mùa giải. Thứ chỉ chịu ảnh hưởng thì không, như giá vé dịp Tết. Nếu topic từng nhận topic khác gộp vào, LLM đọc thêm tên của tối đa 5 topic đó.
- **Ô 4 hỏi trước ô 5.** Chuyện đã biết thì nối luôn, không để mất cụm chỉ vì lần này trông hơi rộng.
- **Ô 5.** "Dịp có tên" là thứ có tên riêng, có bắt đầu và kết thúc. "Halloween 2026" được, "tin bóng đá" không.
- **Ô 7, khóa mềm.** Cụm sắp thành topic mới mà từ nửa số bài đang nằm ở một topic cũ thì chỉ cần 0,40 là về topic đó. Hai bằng chứng cùng lúc, bài chung và LLM, nên chấp nhận mức thấp hơn.
- **Ô 8.** Chỉ xét topic bị gỡ có chung từ 30% số bài. Không có ô này thì topic sai vừa gỡ xong, run sau lại sinh ra.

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
| 50% và 0,40 | Khóa mềm: phần bài chung, và mức LLM cho cùng chuyện |
| 70% và 25% | Luật nối bằng bài trùng, khi không có LLM |
| 40 bài | Cụm nhỏ nhất ở lần gom 2 |
| 7 ngày | Thời gian nhớ topic đã gỡ |

## 5. Vì sao làm vậy

- **Đếm bài trùng không đủ.** Nó không biết các bài đó có đúng chuyện hay không, nên một topic có thể trôi sang chuyện khác mà vẫn giữ ID.
- **Chỉ dùng độ gần nghĩa cũng không được.** Hai chuyện bóng đá khác nhau giống nhau hơn hai mảnh của U-17 ([số đo](../../../experiments/topic-same-story-pairs/REPORT.md)).
- **LLM chấm tốt trên bộ thử nhỏ:** đúng 47/48 câu "có phải một chuyện", nhận đúng 11/11 cụm cùng chuyện, nối nhầm 2/30. Nhãn do AI gán, đo với model và cụm trước đây ([số đo](../../../experiments/topic-matching-llm/REPORT.md)).
- **Phải có khóa mềm.** Trước đây một chuyện lớn cứ mỗi run lại đẻ thêm topic trùng, vì LLM chấm hụt 0,70 một chút. Thử trên 80 cụm từng đẻ topic trùng: có khóa mềm thì 64 cụm về đúng topic, không có thì 44. Trong 70 cụm chuyện mới, 1 cụm bị nối nhầm, và ca đó không do khóa mềm ([số đo](../../../experiments/one-event-matching/REPORT.md)).
- **Bước này không sửa danh tính topic.** Tên, đối tượng và mô tả chỉ do [bước 11](11-analyze-topics.md) viết, nên topic không trôi theo cụm.

## 6. Giới hạn

- **Vẫn có lúc tạo topic trùng.** Trùng tên thì bước 11 gộp ngay trong run. Tên không gợi ra nhau thì `REVIEW_TOPICS` gộp ở run sau.
- **Có lúc nối nhầm hai chuyện gần nhau.** Backtest v0.9.30 có 11 cặp chuyện khác nhau từng ở chung một topic, như El Nino và đợt không khí lạnh. Mức đặt ra là tối đa 10 ([số đo](../../../experiments/v0930-backtest/REPORT.md)).
- **Topic mất cụm thì run đó đếm 0 bài.** Trend không đóng ngay, vì phải nguội 8 run liền.
- **Chuyện quá ít bài** vẫn mất, vì lần 2 chỉ hỏi cụm đủ nóng hoặc thuộc topic cũ.

## 7. Hội đồng có thể hỏi

**Sao không để LLM gom cụm luôn?** Một run có hơn 50.000 bài. HDBSCAN gom rẻ và chạy lại ra cùng kết quả; LLM chỉ đọc 30 bài mỗi cụm.

**LLM trả lời sai thì sao?** Có `REVIEW_TOPICS` soát lại mọi topic ở mọi run: sai chuyện thì gỡ, trùng thì gộp. Topic chưa đạt lần soát thì không được mở trend.

**Bỏ 73% số bài có phí không?** Phần đó là chủ đề chung, quảng cáo và bài không thuộc cụm nào. Hệ thống tìm chuyện cụ thể, không phân loại mọi bài.

**Vì sao ngưỡng là 0,70?** Đây là mức chọn rồi kiểm trên bộ thử, không phải mức tối ưu đã chứng minh. Thấp hơn thì dễ nối nhầm, cao hơn thì sinh nhiều topic trùng.

**Khóa mềm chỉ cần 0,40, có phải tự hạ chuẩn không?** Không áp cho mọi cụm. Chỉ áp khi từ nửa số bài của cụm đã nằm sẵn trong topic đó, và cụm đã được chấm là một chuyện, không phải quảng cáo.

## Code

- [match_topics.py](../../../apps/processor/src/trend_processor/steps/match_topics.py): thứ tự chạy của bước
- [matching.py](../../../apps/processor/src/trend_processor/processing/matching.py): luật quyết định
- [cluster_judge.py](../../../apps/processor/src/trend_processor/processing/cluster_judge.py): câu hỏi gửi LLM
- [regroup.py](../../../apps/processor/src/trend_processor/processing/regroup.py): gom lần 2, chọn cụm đáng hỏi

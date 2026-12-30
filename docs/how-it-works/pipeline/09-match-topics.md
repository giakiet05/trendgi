# 9. Nối cụm vào topic (`MATCH_TOPICS`)

> **Bước 9 quyết định mỗi cụm là topic cũ, topic mới hay nên bỏ, để một chuyện giữ nguyên danh tính từ run này sang run khác.**

**Tóm tắt.** Mỗi run gom cụm lại từ đầu, nên cụm không biết mình là ai. Bước này trả lời: cụm này là topic cũ nào, là topic mới, hay nên bỏ? LLM đọc nội dung để quyết định, code chỉ chuẩn bị dữ liệu và áp ngưỡng.

## 1. Input, output

| | |
|---|---|
| **Input** | Các cụm của run, các topic đã có |
| **Output** | Mỗi cụm một kết luận: nối, tạo mới hoặc bỏ. Mỗi bài thuộc nhiều nhất một topic |
| **Ghi vào** | `topics`, `topic_assignments`, `run_clusters` (lý do của từng cụm) |
| **LLM** | 1 lời gọi Decisions cho mỗi cụm. Cụm sắp thành topic mới có thể thêm 1 lời gọi, để so với topic đã gỡ |

### JSON mẫu

**Input**, cụm 39 và một trong 3 topic cũ được đem ra so:

```json
{
  "cluster": { "label": 39, "size": 345 },
  "candidate_topic": {
    "topic_id": "7b19fc0f…",
    "subject": "FIFA U-17 World Cup 2026",
    "matter": "Các trận đấu và kết quả ở giai đoạn loại trực tiếp của FIFA U-17 World Cup 2026, nơi U17 Việt Nam đã dừng bước"
  }
}
```

**Output 1**, kết luận ghi vào dòng `run_clusters` của cụm:

```json
{
  "label": 39,
  "decision": {
    "action": "JOINED",
    "topic_id": "7b19fc0f…",
    "reason": null,
    "one_story": 0.99,
    "advertising": 0.0,
    "compared": [
      { "topic_id": "7b19fc0f…", "shared": 265, "cluster_share": 0.7681, "topic_share": 0.9397, "similarity": 0.9995, "same": 0.96 },
      { "topic_id": "e0760e72…", "shared": 2, "cluster_share": 0.0058, "topic_share": 0.007, "similarity": 0.9846, "same": 0.0 }
    ]
  }
}
```

**Output 2**, mỗi bài trong cụm có một dòng `topic_assignments`:

```json
{ "document_id": "37093c8c…", "topic_id": "7b19fc0f…", "assigned_by": "CLUSTER" }
```

- `one_story`, `advertising` và `same` do LLM chấm. Các số còn lại do code tính.
- Topic thứ hai cũng gần nghĩa tới 0,9846 nhưng LLM chấm 0. Vì vậy độ gần nghĩa không được dùng để quyết định.

## 2. Ví dụ thật

Run 06:00 ngày 15/12/2026 trong backtest v0.9.24, có 52.777 bài. Bước này xét 177 cụm: nối 52, tạo mới 6, bỏ 119. Có 14.265 bài (27%) vào được topic.

| Cụm | Chung bài với topic cũ | LLM chấm | Kết quả |
|---|---|---|---|
| U-17 World Cup, 345 bài | 265 bài | Cùng chuyện 0,96 | Nối. Topic giữ một ID suốt 28 run |
| Fed họp lãi suất, 238 bài | **0 bài** | Cùng chuyện 0,94 | Vẫn nối, vì nội dung là một chuyện |
| Bóng đá châu Âu, 1.314 bài | Chứa cả 148 bài của topic "Manchester United thua Crystal Palace" | Một chuyện 0,01 | Bỏ. Topic nhỏ không bị cụm lớn nuốt |
| Một đợt bán hàng, 211 bài | 1 bài | Một chuyện 0,80, quảng cáo 0,97 | Bỏ |
| TikToker Đan Thy qua đời, 114 bài | 94 bài | Cùng chuyện **0,65** | Hụt ngưỡng 0,70 nên **tạo topic trùng**. Theo luật hiện tại thì về topic cũ, xem [đi thử qua sơ đồ](#đi-thử-qua-sơ-đồ-bằng-cụm-thật) |

## 3. Cách chạy

Bước này có ba phần, chạy nối tiếp:

![Ba phần của bước nối](images/09-regroup.png)

| Phần | Làm gì | Sơ đồ chi tiết |
|---|---|---|
| 1. Xét cụm chính | Mỗi cụm của bước 8 nhận một kết luận: nối, tạo mới hoặc bỏ | [Xét một cụm](#phần-1-và-phần-3-xét-một-cụm) |
| 2. Gom lại bài sót | Tìm chuyện nhỏ bị chìm trong cụm tạp | [Gom lại bài sót](#phần-2-gom-lại-bài-sót) |
| 3. Xét cụm vừa gom | Giống hệt phần 1, nhưng cho cụm của phần 2 | Chung sơ đồ với phần 1 |

### Phần 1 và phần 3: xét một cụm

Hai phần dùng chung một luật. Khác một chỗ: phần 3 còn so với topic vừa tạo ở phần 1, để một chuyện không bị tạo hai lần trong cùng run.

![Nối cụm vào topic](images/09-match-topics.png)

**Ô 1. Lọc tiếng nước ngoài.** Lấy ngẫu nhiên 100 bài của cụm, đếm bài có chữ cái riêng của tiếng Việt (ă, ơ, ế...). Dưới 30% thì bỏ, không tốn lời gọi LLM.

**Ô 2. Đề cử 3 topic cũ.** Có thể có hàng trăm topic, không hỏi LLM hết được, nên code chọn trước:

- **Chỗ thứ nhất:** topic có **nhiều bài chung nhất** với cụm. Bài chung là bài nằm trong cụm này và cũng nằm trong cụm của topic ở lần gần nhất topic có cụm. Chỉ tính bài còn trong 7 ngày.
- **Hai chỗ còn lại:** topic có vector trung bình **gần cụm nhất**. Nhờ vậy một chuyện quay lại với toàn bài mới vẫn được đề cử, như vụ Fed ở mục 2.
- Không topic nào có bài chung thì cả ba chỗ đều chọn theo độ gần nghĩa.

Đây chỉ là đề cử. Hai chuyện bóng đá khác nhau cũng rất gần nghĩa, nên độ gần không được quyền quyết định.

**Ô 3. Hỏi LLM.** Mỗi cụm một lời gọi. LLM được đọc:

| Về cụm | Về mỗi topic được đề cử |
|---|---|
| Tổng số bài | Đối tượng và mô tả gốc |
| 30 bài lấy ngẫu nhiên, mỗi bài tối đa 400 ký tự | 2 bài gốc lúc topic ra đời, mỗi bài tối đa 160 ký tự |
| | Tên tối đa 5 topic từng được gộp vào nó |

Rồi trả lời ba loại câu hỏi. LLM chỉ cho xác suất từng lựa chọn có sẵn, nên không bịa ra topic được:

| Câu hỏi | Các lựa chọn |
|---|---|
| Cụm này thuộc loại nào? | **Một chuyện**, **dịp có tên**, cùng lĩnh vực nhưng nhiều chuyện, lẫn lộn |
| Phần lớn bài có phải quảng cáo? | Quảng cáo, không phải quảng cáo |
| Cùng chuyện với topic số 1, 2, 3? | Có, không. Mỗi topic một câu |

- **Một chuyện:** một sự kiện, vụ việc cụ thể, kể cả diễn biến về sau.
- **Dịp có tên:** có tên riêng, có bắt đầu và kết thúc. "Halloween 2026" được, "tin bóng đá" không.
- **Cùng chuyện:** thứ diễn ra **bên trong** sự kiện thì tính, như một trận trong giải. Thứ chỉ chịu ảnh hưởng thì không, như giá vé dịp Tết. Chỉ chung người, nơi chốn hay lĩnh vực cũng không.
- **Quảng cáo:** xét ai đang nói. Báo đưa tin về một hãng thì không phải quảng cáo.

**Ô 4. Có phải topic cũ không?** Topic nào được LLM cho từ 0,70 thì nối. Nhiều topic cùng đạt thì lấy topic điểm cao nhất, bằng điểm thì lấy topic chung nhiều bài hơn. Câu này hỏi **trước** ô 5, để không mất một chuyện đã biết chỉ vì lần này cụm trông hơi rộng.

**Ô 5. Có đáng thành topic không?** Cộng xác suất "một chuyện" và "dịp có tên", tổng từ 0,70 là đạt. Phải cộng vì một giải đấu hợp cả hai, LLM có thể chia điểm cho hai bên.

**Ô 6. Quảng cáo** từ 0,70 thì bỏ.

**Ô 7. Khóa mềm.** Tới đây cụm sắp thành topic mới. Nếu từ nửa số bài của cụm đang nằm ở một topic cũ, và LLM cho cùng chuyện từ 0,40, thì về topic cũ đó. Hai bằng chứng cùng lúc nên chấp nhận mức thấp hơn.

**Ô 8. Nhớ topic đã gỡ.** Tìm trong các topic bị gỡ 7 ngày qua, topic nào chung với cụm từ 30% số bài của bên nhỏ hơn thì hỏi LLM thêm một lời gọi, cùng chuyện từ 0,70 thì đưa topic đó ra soát lại. Không có ô này thì topic sai vừa gỡ xong, run sau lại sinh ra.

### Đi thử qua sơ đồ bằng cụm thật

| Ô | U-17 World Cup, 345 bài | Bóng đá châu Âu, 1.314 bài | TikToker Đan Thy qua đời, 114 bài |
|---|---|---|---|
| 2. Topic chung nhiều bài nhất | U-17, chung 265 bài | "Manchester United thua Crystal Palace", chung 148 bài | Đan Thy, chung 94 bài |
| 4. Cùng chuyện | **0,96, đạt** | 0,01, không | 0,65, hụt |
| 5. Một chuyện hay dịp có tên | Không cần xét | **0,01, không** | Đạt |
| 6. Quảng cáo | Không cần xét | Không cần xét | Không |
| 7. Khóa mềm | Không cần xét | Không cần xét | **94/114 = 82% bài, và 0,65: đạt** |
| **Kết quả** | **Nối vào topic U-17** | **Bỏ, bài sang phần 2** | **Nối vào topic cũ** |

Cột thứ ba là kết quả theo luật hiện tại. Lúc chạy backtest chưa có ô 7 nên cụm đó đã tạo topic trùng.

### Phần 2: gom lại bài sót

![Gom lại bài sót](images/09-leftovers.png)

- **Ô 1.** Chuyện nhỏ hay chìm trong cụm tạp rồi bị bỏ cùng cụm đó, nên phải gom thêm một lần. Bài của cụm quảng cáo, cụm tiếng nước ngoài và cụm bị lỗi lời gọi LLM không được gom lại.
- **Ô 2.** Bỏ các chuyện lớn ra rồi thì chuyện nhỏ dễ tách hơn, vì không còn bị ép chung chỗ.
- **Ô 4.** Giữ lại để topic nhỏ không mất cụm khi nguội dần.
- **Ô 5.** Cùng mức với điều kiện mở trend ở [bước 12](12-detect-trends.md). Cụm không đạt thì dù LLM trả lời thế nào cũng chưa mở trend được, nên khỏi hỏi.

**Vì sao gom lần hai nằm ở đây, không nằm ở bước 8?** Vì nó cần kết luận của phần 1. Phải biết cụm nào "không phải một chuyện" thì mới biết bài nào còn sót.

Ví dụ cùng run: chuyện người đàn ông Đà Nẵng cứu người trước mũi tàu hỏa nằm trong một cụm tạp 420 bài và bị bỏ. Phần 2 tách ra được cụm 97 bài, LLM chấm cùng chuyện 0,94 và nối lại đúng topic. Phần 2 gom ra 275 cụm nhưng chỉ 54 cụm đáng hỏi LLM.

### Kết luận xong thì ghi gì

| | Nối vào topic cũ | Tạo topic mới |
|---|---|---|
| ID | Giữ nguyên | Sinh từ mã run và số của cụm, nên chạy lại ra đúng ID đó |
| Tên, đối tượng, mô tả | **Không đụng tới** | Tên tạm là tiêu đề bài gần tâm nhất. [Bước 11](11-analyze-topics.md) mới viết tên và danh tính thật |
| Số bài, nguồn, vector trung bình, bài tiêu biểu | Thay bằng số liệu của run này | Ghi lần đầu |

- **Nhiều cụm có thể về cùng một topic** trong một run, vì HDBSCAN đôi khi xẻ một chuyện làm nhiều mảnh. Khi đó số bài được cộng lại.
- **Mỗi bài thuộc nhiều nhất một topic.** Bài không được xếp ở run này vẫn giữ dòng `topic_assignments` cũ.
- **Cụm nào cũng lưu lý do** kèm các con số vào `run_clusters`, để sau này xem lại được vì sao nối hay bỏ.
- **Chạy lại bước này** thì hệ thống trả topic về trạng thái trước run rồi làm lại, không cộng dồn.

### Khi topic không còn cụm nào nối vào

| Không có cụm trong | Trạng thái |
|---|---|
| Dưới 24 giờ | Đang hoạt động (`ACTIVE`) |
| Từ 24 giờ | Tạm ngủ (`DORMANT`) |
| Thêm 7 ngày nữa | Lưu trữ (`ARCHIVED`) |

Nếu cụm giữ nhiều bài nhất của topic vừa bị bỏ hoặc hoãn, topic còn được ghi lại lý do và số run liền bị "không phải một chuyện". [Bước 10](10-review-topics.md) dùng số này để biết topic nào cần soát.

Trạng thái này để hiển thị, không ảnh hưởng tới nối topic hay mở trend. Topic không bị xóa: có cụm nối lại thì nó hoạt động trở lại, vẫn giữ ID cũ.

### Khi không có LLM

| Tình huống | Cách làm |
|---|---|
| Một lời gọi lỗi | Chỉ nối khi 70% bài của cụm từng thuộc topic **và** cụm giữ 25% bài của topic. Không đạt thì để run sau, không tạo topic mới |
| Tắt hẳn LLM | Cùng luật trên, nhưng không đạt thì tạo topic mới. Không có phần 2 và 3, không lọc được chủ đề chung và quảng cáo |

## 4. Các con số

Đều chỉnh được trên trang cấu hình, trừ mốc 7 ngày.

| Số | Ý nghĩa |
|---|---|
| 30% | Tỉ lệ bài tiếng Việt tối thiểu của cụm |
| 100 bài | Số bài lấy ra để xét tiếng Việt |
| 3 topic, 30 bài | LLM được đọc trong mỗi lời gọi |
| 0,70 | Xác suất tối thiểu để tính là "có" |
| 50% và 0,40 | Khóa mềm: phần bài chung, và mức LLM cho cùng chuyện |
| 70% và 25% | Luật nối bằng bài trùng, khi không có LLM |
| 40 bài | Cụm nhỏ nhất ở phần 2 |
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
- **Chuyện quá ít bài** vẫn mất, vì phần 2 chỉ chọn cụm đủ nóng hoặc thuộc topic cũ.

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
- [topic_status.py](../../../apps/processor/src/trend_processor/processing/topic_status.py): hoạt động, tạm ngủ, lưu trữ
- [regroup.py](../../../apps/processor/src/trend_processor/processing/regroup.py): phần 2, chọn cụm đáng hỏi

---

**Tiếp theo:** [Bước 10. Soát topic](10-review-topics.md)

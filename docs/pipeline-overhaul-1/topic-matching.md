# Topic matching

> 23/12/2026. Luồng chính **đã chốt**, đã code trên nhánh `refactor/pipeline-overhaul-1` (24/12/2026). Bước trong pipeline: `MATCH_TOPICS`, nằm sau gom cụm và trước `ANALYZE_TOPICS`.

**Tóm tắt.** Matching hiện chỉ đếm bài trùng, không đọc nội dung. Vì vậy một topic có thể đổi sang chuyện khác mà vẫn giữ ID. Hướng mới: hỏi LLM một lần cho mỗi cụm để bỏ cụm không phải một chuyện, bỏ quảng cáo, và quyết định cụm có thuộc topic cũ hay không. Tắt LLM thì vẫn chạy được bằng bài trùng, với luật chặt hơn hiện tại.

## 1. Bước này làm gì

Mỗi run gom cụm lại từ đầu trên bài của 7 ngày gần nhất. Cụm không có ID lâu dài, nên matching phải trả lời: cụm này là topic cũ nào, hay là topic mới?

| | |
|---|---|
| Nhận | Các cụm của run này, topic cũ và danh sách bài của chúng |
| Phải giữ | Một ID chỉ mang một chuyện. Cùng một chuyện thì cùng một ID |
| Phải chịu được | Cụm bị vỡ, bị lẫn nhiều chuyện, hoặc biến mất vài run |
| Không lo | Đặt tên, tóm tắt, topic có phải trend không |

## 2. Cơ chế hiện tại

![Cơ chế topic matching hiện tại](images/topic-matching-current.png)

Cam là LLM, xanh dương là code, vàng là điểm rẽ nhánh, xanh lá là kết quả.

- **Topic cũ được xét** là topic xuất hiện trong 30 ngày gần nhất và dùng cùng mô hình embedding.
- **Ô 3** ghép một-một: mỗi topic chỉ được một cụm giữ ID.
- **Ô 4** cho các mảnh còn lại nhập chung. Độ gần nghĩa phải từ 0,55 và độ giống từ khóa từ 0,30, so với cụm đã giữ ID.
- **Ô 5** chống trường hợp hai topic bị gom vào một cụm. Phần còn lại dưới 15 bài thì bỏ; nếu phần đó định thành topic mới thì phải đủ 100 bài.
- **Ô 6** là chỗ topic đổi nghĩa: mô tả của topic luôn bị thay bằng mô tả của cụm mới.
- **Ô 7** cần ít nhất 50% bài đã sang một topic khác và độ gần nghĩa từ 0,93. Topic vẫn có thể được nối lại ở run sau.

Các số trên là mặc định trong [compose.yaml](../../deploy/compose.yaml); cấu hình đang chạy sửa được trên trang quản trị. Code: [matching.py](../../apps/processor/src/trend_processor/processing/matching.py), [match_topics.py](../../apps/processor/src/trend_processor/steps/match_topics.py). Quyết định cũ: [ADR-0018](../adr/0018-topic-matching-by-shared-items.md), [0024](../adr/0024-topic-split-join-lifecycle-general-hysteresis.md), [0026](../adr/0026-topic-merge-guard.md), [0042](../adr/0042-two-scale-density-valley-graph-clustering.md), [0044](../adr/0044-split-anchors-absorbed-topics-and-same-run-drift-end.md).

**Điểm tốt nên giữ:** chạy lại cho cùng kết quả, không tốn LLM, và đa số topic ổn định. Đo 6 run prod liền nhau, 90–94% bài giữ đúng topic giữa hai run ([số đo](../../experiments/topic-run-stability/REPORT.md)).

## 3. Điểm nghẽn

### 3.1. Trùng bài không có nghĩa là cùng chuyện

Đây là gốc của vấn đề. Trùng bài chỉ cho biết cụm chứa lại những bài cũ, không cho biết các bài đó có đúng với topic hay không. Sai lầm xảy ra theo hai giai đoạn:

1. **Bị nuốt.** Cụm lớn chỉ cần 20% bài đến từ topic là có thể lấy ID. Topic nhỏ nhận luôn toàn bộ bài lạ.
2. **Sai được giữ lại.** Từ run sau, đống bài lẫn lộn đó đã là "bài của topic", nên tỉ lệ trùng rất cao và cái sai được nối tiếp mãi.

Ví dụ thật, topic "Mối quan hệ của Bích Phương và Tăng Duy Tân" (`9b573999`), giờ Việt Nam:

| Thời điểm | Số bài | Chuyện gì xảy ra |
|---|---:|---|
| 14/12, 05:00 | 404 | Topic tên "Hôn nhân" |
| 14/12, 11:00 | 1.208 | Tăng gấp ba trong một run. Bài cũ chiếm nhiều nhất 33% |
| 15/12, 05:00 | 1.805 | Mang tên Bích Phương, nhưng cụm là đời tư của nhiều nghệ sĩ |
| 17/12, 23:00 | 4.101 | Vẫn tên Bích Phương; LLM đề xuất tên "Showbiz" |

Vì vậy ở giai đoạn 2, **topic cũ không còn nhỏ hơn cụm**. Bảng dưới là các cặp trùng từ 70% mà vẫn khác chuyện, 5 trong 114 cặp khác chuyện đã chấm:

| Cụm mới | Topic cũ | Bài trùng |
|---|---|---:|
| HLV Kim Sang-sik | Bóng đá | 93% |
| Phim chiếu rạp nói chung | Avengers: Doomsday | 87% |
| Đời tư nhiều nghệ sĩ | Bích Phương và Tăng Duy Tân | 80% |
| Cưới hỏi của nhiều nghệ sĩ | Bích Phương và Tăng Duy Tân | 77% |
| Doanh nghiệp nói chung | Giải thưởng Công nghiệp, Thương mại, Dịch vụ 2026 | 73% |

Riêng ca Avengers một phần do dữ liệu: có quá ít bài về phim này nên nó nằm trong cụm phim chung.

### 3.2. Một ID đổi qua nhiều chuyện

Không có gì ghi lại topic ban đầu nói về chuyện gì. Hai ca thật trên prod:

- `e3d03972`: Festival OCOP (06/12) → Tăng trưởng kinh tế (08/12) → Tài chính (10/12) → Giải thưởng Công nghiệp, Thương mại, Dịch vụ (19/12).
- `ecb08eff`: "Hậu Hoàng qua đời" thành vụ đầu bếp Jacky Liang ở New York trong một run (19/12, 20:59 → 23:00).

Trend gắn vào ID đó cũng sai theo.

### 3.3. Mọi cụm đều thành topic

Chủ đề chung và cụm lẫn lộn vẫn có ID, rồi hút bài và ID của chuyện riêng. `ANALYZE_TOPICS` chấm nhãn ở bước sau, khi matching đã xong, nên không chặn được.

Quảng cáo cũng lọt theo đường này: một đợt bán hàng vừa là sự kiện vừa là quảng cáo, nên nhãn lật qua lại giữa các run. Bốn trend prod thuộc hai topic Shopee đã mở vào lúc nhãn là sự kiện.

### 3.4. Cùng chuyện nhưng không trùng bài thì bị bỏ sót

Cụm Jensen Huang tiếng nước ngoài và topic tiếng Việt cùng một chuyện nhưng trùng 0 bài. Topic Hậu Hoàng chỉ còn trùng 17% sau khi bị chuyện khác ghi đè.

### 3.5. Khó hiểu và khó chỉnh

Bước này có hơn 10 tham số và nhiều lớp vá lên nhau: ưu tiên bài tiêu biểu, nhập mảnh, trả bài, dọn topic. Mỗi lớp chữa một hậu quả của việc không đọc nội dung.

## 4. Hướng mới (đã chốt)

### Nguyên tắc

1. **Danh tính gốc của topic không đổi.** Chuyện khác thì tạo topic mới.
2. **Chuyện riêng có cụm riêng thì có topic riêng.** U17 World Cup không vào "Bóng đá". Cùng lĩnh vực không phải lý do để nối.
3. **Mảnh vỡ của cùng một chuyện vào chung một topic.**
4. **Topic mới chỉ sinh từ cụm là một chuyện.** Bỏ chủ đề chung và cụm lẫn lộn ngay tại bước này. Topic lỡ sinh sai do [bước review](review-topics.md) gỡ.
5. **Càng ít bước LLM càng tốt**, và phải chạy được khi tắt LLM.

### Luồng mới

![Luồng topic matching mới](images/topic-matching-proposed.png)

**Bước 0, bỏ cụm tiếng nước ngoài.** Code đếm số bài có chữ đặc trưng tiếng Việt trong tối đa 100 bài; dưới 30% thì bỏ cụm. Luật này có sẵn ở `ANALYZE_TOPICS`, chuyển lên đây để khỏi tốn LLM.

**Bước 1, code tìm topic cũ có thể khớp**, theo hai cách:

- **Bài trùng:** so toàn bộ bài, không lấy mẫu. Bài của topic là bài ở run gần nhất có nó.
- **Độ gần nghĩa:** so vector trung bình của cụm và của topic. Cách này tìm ra ca không trùng bài như Jensen Huang. Nó chỉ dùng để đề cử, vì hai chuyện khác nhau cùng lĩnh vực cũng rất gần nghĩa.

LLM nhận 3 topic: topic trùng bài nhiều nhất nếu có, còn lại là các topic gần nghĩa nhất.

### Nhánh A: bật LLM

Một lời gọi Decisions API cho mỗi cụm, đọc 30 bài ngẫu nhiên và 3 topic cũ. API này chỉ chấm xác suất cho các lựa chọn có sẵn, nên không bịa ra topic mới được, nhưng vẫn có thể chọn sai. Mọi ngưỡng là 70% và chỉnh được trong cấu hình.

| Câu hỏi | Vì sao cần |
|---|---|
| Có phải một chuyện không? | Quan trọng nhất. Chặn 4/5 ca trùng cao mà khác chuyện ở mục 3.1. Từ 24/12/2026, dịp có tên cũng được nhận: có tên riêng, có bắt đầu và kết thúc, tuần bình thường không có (Halloween, một giải đấu, một cơn bão) |
| Phần lớn bài có phải quảng cáo không? | Chặn các đợt bán hàng cũng là "một chuyện" |
| Cùng chuyện với topic cũ nào? | Nhận ra mảnh ít trùng bài |

**Bốc bài mẫu:** mỗi bài có một số thứ tự ngẫu nhiên cố định tính từ ID, lấy 30 bài có số nhỏ nhất. Cụm ít đổi thì LLM đọc gần như cùng 30 bài, nên câu trả lời không dao động chỉ vì bốc trúng bài khác. Đã thử 20 và 15 bài: tiết kiệm token nhưng bỏ sót 5/58 cụm chuyện thật, nên giữ 30 ([số đo](../../experiments/pipeline-overhaul/prompts/REPORT-goal-3.md)).

**Topic vừa bị gỡ:** cụm sắp thành topic mới được so thêm một lần với các topic bị gỡ trong 7 ngày gần nhất có chung bài. Xem [bước review](review-topics.md#phần-a-gỡ-topic-sai).

**Thứ tự xét** (đổi ngày 24/12/2026): câu "cùng chuyện với topic cũ nào" xét **trước**, rồi mới tới "một chuyện" và "quảng cáo". Cụm chắc từ 70% là cùng chuyện với topic cũ thì nối luôn, kể cả khi câu "một chuyện" thấp. Lý do: Halloween và biểu tình Pháp là chuyện thật, nhưng câu "một chuyện" dao động giữa các run nên cụm của chúng bị bỏ qua và topic mất bài. Topic nối theo đường này sai thì [bước review](review-topics.md) gỡ.

**Chuyện rộng có tên riêng và thời gian thì được làm topic,** ví dụ "Halloween 2026". "Tin bóng đá" thì không, vì không có tên riêng hay thời gian.

**Ranh giới quảng cáo:** bỏ khi phần lớn bài do bên bán, nhãn hàng hoặc đối tác đăng để mời mua. Giữ khi báo chí hoặc công chúng bàn về thương hiệu, như Shark Thủy hay một vụ tẩy chay.

**Khi bỏ qua một cụm:** lưu lý do, và đánh dấu topic cũ liên quan để không coi là đã kết thúc.

### Nhánh B: tắt LLM

Phải đạt cả hai điều kiện, vì mỗi điều kiện chặn một kiểu nối nhầm. Số trong bảng là ví dụ:

| Tình huống | B1: phần của cụm (≥ 70%) | B2: phần của topic cũ (≥ 25%) | Kết quả |
|---|---:|---:|---|
| 100 bài U17 tách khỏi topic "Bóng đá" 1.000 bài | 100% | **10%** | Topic mới |
| Cụm bóng đá 1.000 bài nuốt topic U17 100 bài | **10%** | 100% | Topic mới |
| Một chuyện tiếp diễn bình thường | 95% | 90% | Nối |

Nhánh này chặn được giai đoạn "bị nuốt" ở mục 3.1, nhưng **không** lọc được chủ đề chung, quảng cáo, hay topic đã lẫn từ trước.

**LLM lỗi giữa run khác với chủ động tắt.** Khi lỗi, cụm chỉ được nối nếu đạt B1 và B2; cụm còn lại bị bỏ qua để run sau xét, không tạo topic mới.

### Topic đã lưu trữ

Bỏ mốc 30 ngày: topic nào cũng được xét để nối lại. "Lưu trữ" chỉ còn nghĩa là ẩn khỏi danh sách. LLM vẫn chỉ nhận 3 topic gần nhất nên không tốn thêm lời gọi.

### Gom lại phần bị bỏ

> 25/12/2026: **mặc định bật** (`matching.regroup_leftovers`) sau khi chuỗi 59 run đạt đủ tiêu chí ([kết quả](goal-3-report.md#bật-gom-lại-phần-bị-bỏ)). Cần bật LLM.

Chuyện nhỏ hay chìm trong cụm tạp rồi bị bỏ cùng cụm đó. Khi các cụm chính đã xét xong, code gom thêm một lần phần còn lại.

![Gom lại phần bị bỏ](images/regroup-proposed.png)

- **Topic tốt không mất bài:** bài của nó không nằm trong phần gom lại. Cụm con cùng chuyện thì được nối thêm vào.
- **Ít tốn LLM:** chỉ hỏi cụm đủ nóng để mở trend, hoặc cụm giữ ít nhất 25% số bài của một topic cũ. Nhờ vế sau, topic nhỏ không mất cụm khi nguội đi.
- **Không tạo hai topic cho một chuyện:** cụm con được so với cả topic vừa tạo trong cùng run.
- **Số đo:** thêm 12 chuyện thật ở 4 run data prod ([REPORT](../../experiments/pipeline-overhaul/REPORT-leftovers.md)).

### Gắn bài lẻ

> Đã chốt 23/12/2026: chỉ dùng để đếm, độ giống từ 0,70 và hơn topic đứng nhì 0,05. Đo lại hai ngưỡng khi phát lại chuỗi run.

Topic cần cụm từ 100 bài trong 7 ngày mới được đếm. Chuyện nguội còn 10 bài mỗi ngày sẽ rơi về 0 dù vẫn có người đăng. Vì vậy sau khi mọi cụm đã xét xong, code gắn thêm từng bài lẻ, không gọi LLM.

![Gắn bài lẻ vào topic cũ](images/loose-posts-proposed.png)

Đo trên bài mới trong 24 giờ, topic lấy từ 7 ngày trước, giả sử không còn cụm nào ([REPORT](../../experiments/hdbscan-fair-comparison/REPORT.md)):

| Độ giống từ | Tìm lại được | Gắn sai (`flat` / `full`) |
|---:|---:|---:|
| 0,60 | 80–81% | 5,6% / 13,7% |
| **0,70** | **67–68%** | **3,1% / 8,3%** |
| 0,80 | 37–38% | 1,8% / 5,3% |

Bài lẻ được lưu với dấu riêng và **chỉ dùng để đếm**:

| Việc | Bài chính thức (trong cụm) | Bài lẻ |
|---|---|---|
| Đếm bài, kênh, vẽ biểu đồ, mở và kết thúc trend | Có | Có |
| Đếm bài trùng ở run sau | Có | Không |
| Vector trung bình, bài neo, bài đại diện | Có | Không |
| Bài đưa cho LLM đọc | Có | Không |
| Mức 70% để phân tích lại topic | Có | Không |

Dấu này tính lại mỗi run. Run sau bài lẻ vào một cụm thì thành bài chính thức của topic nhận cụm đó. Nhờ vậy một bài gắn nhầm không kéo thêm bài nhầm khác.

**Mỗi bài chỉ thuộc một topic trong một run.** Số bài không cộng dồn mà đếm lại từ đầu mỗi run, trên các bài trong cửa sổ 7 ngày. Bài lẻ của topic A mà run sau vào cụm của topic B thì tự rời A, không cần bước trừ riêng.

- **Biểu đồ** đếm theo ngày đăng, dùng lần gán mới nhất của từng bài. Vì vậy các ngày trong 7 ngày gần nhất có thể thay đổi nhẹ; ngày cũ hơn thì cố định.
- **Trend đã mở không bị xóa ngược.** Nếu bài lẻ rời đi làm topic A còn dưới 20 bài ở 8 run liền thì trend kết thúc theo luật thường.

Đổi lại, topic mất cụm quá 7 ngày sẽ không còn bài trùng để so. Bật LLM thì vẫn nối lại được nhờ độ gần nghĩa; tắt LLM thì thành topic mới.

Số bài của topic nguội sẽ thấp hơn thực tế khoảng một phần ba.

### Khác gì so với hiện tại

| | Hiện tại | Bật LLM | Tắt LLM |
|---|---|---|---|
| Quyết định nối | Trùng ≥ 20% cụm và ≥ 25% topic | LLM đọc nội dung | Trùng ≥ 70% cụm và ≥ 25% topic |
| Chủ đề chung, quảng cáo | Thành topic | Bị bỏ | Thành topic |
| Danh tính topic | Bị ghi đè mỗi run | Không đổi | Không đổi |
| Nhiều cụm vào một topic | Luật nhập mảnh riêng | Có, theo nội dung | Có, nếu mỗi cụm đạt B1 và B2 |

`ANALYZE_TOPICS` chỉ còn lo danh tính gốc, lĩnh vực, tên và tóm tắt. Bỏ câu hỏi sự kiện / chủ đề chung / nhiễu ở đó. Xem [topic-analysis.md](topic-analysis.md).

## 5. Bằng chứng

Đo trên 58 cụm prod lấy từ 4 run, thêm 29 cụm cho câu quảng cáo. Nhãn đúng/sai do agent gán, **chưa được duyệt**. Chi tiết: [REPORT](../../experiments/topic-matching-llm/REPORT.md).

| Câu hỏi | Kết quả |
|---|---|
| Cụm có phải một chuyện không? | LLM đúng 47/48. Code đúng 34–35/48, bằng việc luôn đoán "không" |
| Cụm được giữ có vào đúng topic cũ không? | LLM 11/11, nối nhầm 2/30. Đếm bài ở mức 70%: 8/11, nhầm 1/30 |
| Có loại được quảng cáo không? | Loại 15/15, giữ đúng 8/8. Ngưỡng 70% chọn sau khi xem kết quả |
| Giữ lại bao nhiêu? | 16/58 cụm, 26% số bài. Phần còn lại là chủ đề chung và cụm lẫn lộn |

Chi phí khoảng 3.700 token mỗi cụm, tức khoảng 0,03 USD cho một run 75 cụm. Giá 0,10 USD cho 1 triệu token chưa đối chiếu với trang giá chính thức.

## 6. Phương án đã loại

| Phương án | Vì sao loại |
|---|---|
| Chỉ dùng bài trùng | Không biết cụm có phải một chuyện; sai cũ được nối tiếp (mục 3.1) |
| Dùng độ gần nghĩa để quyết định | Hai chuyện bóng đá khác nhau giống nhau hơn hai mảnh của U17 ([số đo](../../experiments/topic-same-story-pairs/REPORT.md)) |
| Tách thành hai lời gọi: chấm cụm, rồi so topic | Câu so topic cho kết quả giống hệt, câu "một chuyện" 46/48 so với 47/48, tốn thêm 66% token |
| LLM đọc từng bài, code đếm | Ít nối nhầm hơn (0/114 so với 3/114), nhưng cùng nhận đúng 11/11 cụm một chuyện và tốn gấp gần 5 lần token |
| Nối khi trùng nhiều bài **hoặc** LLM đồng ý | Không thêm cặp đúng nào so với chỉ hỏi LLM |
| Giữ chủ đề chung làm topic | Ít giá trị, lại hút mất chuyện riêng |

## 7. Đánh đổi và rủi ro

- **Mất chủ đề chung.** Đã chấp nhận: hệ thống nhắm vào chuyện cụ thể.
- **Chuyện quá ít bài** có thể mất cùng cụm chung chứa nó, như Avengers. Đây là giới hạn dữ liệu.
- **LLM sai mà rất tự tin.** Cụm nhiều vụ cứu người được chấm "một chuyện" 0,98 vì có vụ ông Thân Nhơn nổi bật. Đây là một trong hai lần nối nhầm; lần kia vào topic chung "Bóng đá", loại sẽ không được tạo nữa khi bật LLM.
- **Tắt LLM thì dễ vỡ topic hơn.** Mảnh nhỏ hoặc ít trùng bài thành topic mới. U17 World Cup chỉ trùng 63% nên sẽ bị tách.

## 8. Chưa chốt

| Việc | Ghi chú |
|---|---|
| Tin đồn và xác nhận là một hay hai topic | Danh tính gốc đã chốt viết trung tính, nên nghiêng về một topic. Tên cũng khóa cứng, nên phải đúng cho cả hai trường hợp |
| Một cụm chứa hai chuyện lớn | Nhánh A sẽ bỏ cả cụm. Cần quyết định có giữ luật trả bài (ô 5 hiện tại) hay không |
| Bài của topic khi cụm biến mất một run | Hướng đã duyệt: bài ở lại topic cũ trừ khi một chuyện riêng khác nhận. Phải đo trước, vì khóa cứng từng bài đã từng hỏng |
| Topic chung và topic lẫn đang có sẵn | Cần cách chuyển đổi, và cách xử lý khi bật lại LLM sau một thời gian tắt |
| Mức 25% của B2 | Lấy từ luật hiện tại, chưa đo cùng mức 70% |

## 9. Trước khi code

Danh tính gốc đã chốt: đối tượng chính, sự việc chính và bài neo, viết một lần ở [bước 10](topic-analysis.md).

1. Kiệt duyệt nhãn của 58 cụm và 29 cụm quảng cáo.
2. Đo cách chọn 3 topic có tính bài trùng. Số đo hiện tại chỉ chọn theo độ gần nghĩa.
3. Phát lại cả chuỗi run qua luồng mới. Đến giờ mới chấm từng cụm rời, **chưa chạy nối tiếp nhiều run**.
4. Đo lại nếu bước gom cụm đổi thuật toán, vì mọi số ở đây lấy từ cụm của Valley Carve.

**Đạt khi:**

- Topic Hậu Hoàng giữ một ID qua chuỗi run và không bao giờ thành vụ đầu bếp.
- Không run nào ghi đè danh tính gốc của topic đã có.
- Không topic nào đổi qua nhiều chuyện như `e3d03972`.
- Tắt LLM vẫn chạy hết pipeline.
- Topic nguội vẫn có số bài hằng ngày, và bài lẻ gắn sai không quá 10%.
- Phát hiện trend trên bộ nhãn 66k không kém mốc hiện tại.

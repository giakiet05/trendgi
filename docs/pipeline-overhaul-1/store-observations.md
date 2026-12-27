# Lưu bài vào database

> 23/12/2026. **Đã chốt**, đã code trên nhánh `refactor/pipeline-overhaul-1` (24/12/2026). Bước trong pipeline: `STORE_OBSERVATIONS`, ngay sau [chốt đầu vào](seal-input.md).

**Tóm tắt.** Bước này chép bài từ Kafka vào database. Giữ nguyên cơ chế, thêm một luật: bài không có giờ đăng, đã quá 7 ngày lúc cào, của bot hoặc là bài trả lời Threads thì bỏ luôn, không lưu.

## 1. Đang chạy thế nào

![Luồng lưu bài hiện tại](images/store-observations-current.png)

- **Lưu từng lần cào nguyên bản.** Một bài cào 3 lần có 3 dòng, nên còn lịch sử tương tác và xử lý lại được khi đổi luật làm sạch.
- **Mỗi bài có thêm một dòng tóm tắt,** tính lại từ mọi lần cào. Vì vậy bài cào nhiều lần vẫn chỉ đếm là một bài.
- **Chạy lại an toàn.** Lần cào đã lưu thì bỏ qua.

## 2. Điểm nghẽn

Bản ghi hỏng đã bị loại sẵn. Bài đúng định dạng nhưng không dùng được thì vẫn lưu và vẫn đi qua các bước sau. Đếm trên dữ liệu thô của bộ 66k:

| Nguồn | Số bài | Không có giờ đăng | Đã quá 7 ngày ngay lần cào đầu |
|---|---|---|---|
| Báo | 28.003 | 300 | 18.005 (64%) |
| Threads | 21.521 | 0 | 14.766 (69%) |
| TikTok | 8.991 | 0 | 4.283 (48%) |
| YouTube | 7.470 | 0 | 4.586 (61%) |
| **Tổng** | **65.985** | **300** | **41.640 (63%)** |

Bộ này lấy đầu tháng 11/2026. Chưa đo tỉ lệ trên prod.

## 3. Hướng mới (đã chốt)

![Luồng lưu bài mới](images/store-observations-proposed.png)

- **Bỏ bài không có giờ đăng.** Không lấy giờ cào thay thế, vì bài cũ sẽ thành bài mới và tạo trend giả.
- **Bỏ bài có giờ cào trừ giờ đăng quá 7 ngày.** Số 7 ngày lấy từ cửa sổ phân tích trong cấu hình của run. So với giờ cào, không so với giờ hiện tại, để chạy lại vẫn ra cùng kết quả.
- **Bỏ cả bài lẫn bình luận,** chỉ đếm theo nguồn và lý do. Số bài thiếu giờ đăng tăng vọt là dấu hiệu scraper đọc hỏng giờ.
- **Bỏ bài của bot và bài trả lời trên Threads,** vì nhìn bài gốc là biết. Trên bộ 66k, xét trên bài gốc bắt đúng 1.050 bài trả lời như xét sau khi làm sạch.
- **Bài quá ngắn** vẫn để [bước làm sạch](build-documents.md) xét, vì phải ghép xong văn bản mới biết.

**Đổi lại:**

- Bài qua 7 ngày thì lượt thích và bình luận ngừng cập nhật.
- Muốn phân tích dài hơn 7 ngày thì dữ liệu cũ không còn trong database; Kafka mặc định chỉ giữ 14 ngày.

## 4. Spark ở bước này

Giữ Spark, đúng như đề cương: đọc Kafka, làm sạch và lọc bài. Việc này hợp để chia nhiều máy, vì mỗi bài xử lý độc lập.

Hiện thêm máy vẫn chưa giúp được nhiều:

- **Mỗi Kafka topic chỉ có 1 phân vùng,** nên mỗi nguồn chỉ một luồng Spark đọc được. Phải tăng số phân vùng.
- **Mọi máy cùng đọc ghi một MongoDB,** nên database sẽ nghẽn trước.
- **Mặc định Spark chạy trên một máy** (`local[*]`).

Chưa có số đo nào cho thấy Spark có lợi ở bước này:

- **Bài báo ISCI 2026** của nhóm dùng Spark để xử lý theo lô trên 5.305 bài, không đo tốc độ. Phần đo thông lượng, độ trễ, bộ nhớ và thời gian chạy Spark để ở hướng phát triển.
- **Lần đo ngày 07/12/2026** là cho Valley Carve, không phải bước này: 16.000 bài, một máy 23,6 giây, Spark hai máy 400,8 giây ([báo cáo](../plans/spark-report.md)).

Cách sửa bàn ở mục 17 và 19 của [checklist](checklist.md).

### Kế hoạch đo Spark

Chưa làm; làm sau khi review xong các bước. Số liệu dưới đây đo ngày 23/12/2026.

**Prod có đủ dữ liệu không?** Đủ để so Spark với Python thường, chưa đủ lớn để buộc phải dùng nhiều máy.

| | Số lượng | Dung lượng gốc |
|---|---|---|
| Bài khác nhau | 211.085 | 116 MB |
| Lần cào (thứ bước này xử lý) | 964.366 | 2,5 GB |
| Bài đăng trong 7 ngày gần nhất | 49.240 | chưa tính riêng |

**Tạo dữ liệu lớn:** nhân bản các lần cào trong bộ 66k, đổi ID, lên các mức 100 nghìn, 1 triệu và 3 triệu. Chỉ dùng để đo tốc độ, không đo chất lượng gom cụm; báo cáo phải ghi rõ là dữ liệu nhân bản. 3 triệu lần cào khoảng 8 GB chưa nén, ổ máy local còn 27 GB.

Bước này đọc tới đâu ghi tới đó, nên dữ liệu lớn thường làm chạy lâu hơn chứ không tràn RAM. Mốc "một máy không kham nổi" là **xử lý không kịp trong 6 giờ giữa hai run**.

**Đợt 1, trên máy local,** dùng Kafka và database tạm, không đụng prod, không gọi LLM:

| Đo gì | Trả lời câu hỏi |
|---|---|
| Python thường và Spark, ở từng mức dữ liệu | Từ mức nào Spark bắt đầu có lợi? |
| Spark với 1, 2, 4, 8 luồng | Thêm tài nguyên có nhanh lên không? |
| Kafka 1 phân vùng và 8 phân vùng | Phân vùng có đang chặn Spark không? |

**Đợt 2, máy local và homeserver,** chọn giờ pipeline nghỉ. Mục đích là chứng minh chạy phân tán được và kết quả không đổi; không kỳ vọng nhanh hơn.

| Máy | Luồng CPU | RAM còn trống | Kết nối với máy local | Dùng được không |
|---|---|---|---|---|
| Máy local | 16 | 7,8 GB | – | Máy chính |
| Homeserver | 4 | 3,0 GB | Trực tiếp, trễ 22–190 ms | Được, nhưng đang chạy prod |
| Oracle | 2, chip ARM | 4,0 GB | Trực tiếp, qua internet | Không nên, đang chạy pipeline prod |
| vxl | 2 | 1,3 GB | Trực tiếp | Quá yếu |
| Máy công ty (fpt) | 12 | 6,5 GB | Vòng qua Singapore | CPU mạnh nhưng mạng nghẽn |

Độ trễ tới homeserver cao bất thường, có thể do wifi; nên cắm dây trước khi đo. Chưa đo băng thông.

## 5. Còn phải lo khi code

- Bài đã lưu từ trước giữ nguyên; có dọn hay không thì bàn riêng.
- Luật sửa giờ đăng nằm ở tương lai đang viết lặp ở bước này và bước tạo văn bản, nên gộp làm một.
- Bộ đếm phải tách "bỏ vì quá cũ" khỏi "bản ghi hỏng", để không báo động nhầm.

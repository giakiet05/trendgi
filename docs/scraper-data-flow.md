# Luồng cào data, publish Kafka và cập nhật tiến độ

Đối chiếu source ngày 2026-11-10. Tài liệu mô tả code hiện tại; chu kỳ backend là giá trị mặc định, có thể được override bằng `SCRAPER_POLL_INTERVAL`.

## 1. Có item là gửi thẳng Kafka không?

Không phải mọi nguồn đều gửi ngay từng item. Threads, TikTok và YouTube publish dần theo batch nhỏ ngay trong run; News publish ngay khi từng RSS feed hoàn tất.

| Nguồn | Khi nào publish? |
| :--- | :--- |
| Threads | Buffer đủ 50 item hoặc hết một lượt quét card trên trang thì flush, dù chưa đủ 50. |
| TikTok | Buffer đủ 50 item hoặc kết thúc một lượt xử lý danh sách video phát hiện được; có callback flush trong lúc discovery, không đợi hết target/run. |
| YouTube | Buffer đủ 50 item hoặc xong một page/batch video đã hydrate từ API thì flush. |
| News | Mỗi feed hoàn tất được parse, lọc URL đã thấy trong run rồi publish ngay; không chờ hết publisher hoặc run. |

Ba nguồn social dùng `PollBatches`, mặc định `batch_size=50`; đây là trần buffer mỗi lần flush, không phải điều kiện bắt buộc phải chờ đủ 50 và không có timer tự flush định kỳ. Khi kết thúc hoặc cancel tại điểm an toàn, phần buffer còn lại được flush. Nếu pipeline đã gặp lỗi publish không chắc chắn, batch lỗi không tự gửi lại để tránh nhân đôi tác dụng.

News dùng một `set` canonical URL (`external_id`) chung cho toàn run, kể cả giữa các publisher. Feed hoàn tất trước được xử lý trước; bài trùng ở feed sau không publish lại và không bổ sung metadata vào event đã gửi. Vì vậy `discovery` và `source_specific.rss` chỉ giữ discovery đầu tiên, không bảo đảm theo thứ tự cấu hình. Run mới tạo `set` mới; cùng URL có thể xuất hiện lại như một observation mới.

News giữ content của các feed trong wave đang chạy, tối đa theo `worker_count`, thay vì giữ content toàn run. `set` URL vẫn tăng theo số bài duy nhất. Mỗi feed là một batch công việc, không áp dụng trần 50 của social. Pause/cancel dừng cấp wave mới và chờ worker hiện tại cùng publication hoàn tất; chỉ báo `PAUSED` sau khi không còn worker hoặc publication đang chạy. Resume giữ nguyên `set` và counters; cancel không gửi lại feed đã publish.

Một run vẫn có thể cào một target rất lâu nhưng đã publish nhiều batch trước đó. Ngược lại, vừa thấy item trên browser chưa có nghĩa item đó đã vào Kafka.

## 2. Một item đi qua những bước nào?

```text
Thu thập và tạo event
    -> transcript nếu được bật và nguồn hỗ trợ
    -> dedup trong poll, thêm vào buffer
    -> flush: tải/lưu ảnh nếu được bật
    -> validate, serialize và produce từng event vào raw-{source}
    -> chờ Kafka delivery acknowledgment
    -> cập nhật items_published và progress trong RAM của scraper
```

Transcript áp dụng cho TikTok/YouTube; ảnh áp dụng cho các nguồn social hỗ trợ archival. Đây là luồng khái quát của ba nguồn dùng `PollBatches`; News không chạy pipeline enrichment này.

Batch là cách gom công việc của ứng dụng. Mỗi event vẫn là một Kafka message riêng, không phải một message chứa mảng 50 item. Kafka producer có thể gom message ở tầng truyền tải, độc lập với batch của ứng dụng. Ảnh nằm trong object storage; event chỉ giữ reference và metadata.

`items_published` đếm message đã được Kafka xác nhận, không phải số item vừa parse, vừa cho vào buffer hoặc mới gọi `produce`. Nếu lỗi giữa chừng, counters giữ phần đã được xác nhận. Buffer chưa publish nằm trong RAM, nên process chết đột ngột có thể làm mất phần này; cancel có kiểm soát thì cố flush trước khi kết thúc.

Với News, counters được cập nhật sau từng feed và giữ phần Kafka đã xác nhận nếu batch sau lỗi. Lỗi publish làm run `FAILED/PUBLISH_FAILED`, không retry batch có kết quả không chắc chắn. Crash vẫn có thể mất feed đang tải/chưa được Kafka xác nhận; cách này giảm phạm vi data nằm trong RAM, không phải durable queue hoặc bảo đảm exactly-once qua restart. CLI có thể ghi thêm JSONL sau mỗi batch được xác nhận đầy đủ; file này chỉ là mirror chẩn đoán, không dùng để replay.

Source health là kết quả quan sát cuối poll, không phải kênh cập nhật tiến độ trực tiếp. Cancel không tự tạo health `DOWN`. Processor tiêu thụ Kafka và lưu content được chấp nhận là luồng riêng; batch nhỏ của scraper không phải chu kỳ xử lý của Processor.

## 3. Backend và web dùng polling hay SSE?

Hiện tại cả hai chặng đều dùng REST polling, không có SSE cho tiến độ scraper.

| Chặng | Cơ chế hiện tại |
| :--- | :--- |
| Dashboard → Backend | GET chi tiết/list run khoảng mỗi 2 giây khi trang visible và có run đang hoạt động; bao gồm trạng thái pause/chờ điều khiển. Dừng polling tự động khi run kết thúc hoặc trang bị ẩn/unmount. |
| Backend → Scraper | Tracker khởi động reconcile ngay, sau đó theo ticker mặc định 2 giây; GET `/internal/polls/{poll_id}` rồi cập nhật metadata/counters vào MongoDB. Lệnh control chưa được nhận sẽ được tracker giao lại qua private PUT. |
| GET chi tiết run | Ngoài tracker nền, backend còn reconcile run đang hoạt động ngay trong request chi tiết. Vì vậy số request private có thể nhiều hơn một lần mỗi 2 giây. |
| GET danh sách run | Đọc lịch sử đã persist trong MongoDB; không chủ động poll từng scraper trong request list. |
| Dashboard → source summaries | Poll mỗi 10 giây khi trang visible. |

Các nhịp trên không bảo đảm độ trễ cố định: còn thời gian cào, enrichment, flush, Kafka acknowledgment và I/O HTTP/DB. Scraper không push progress trực tiếp lên backend; Kafka `source-health` cũng không thay thế poll status.

```text
Dashboard -- GET REST định kỳ --> Backend -- GET poll status --> Scraper
Dashboard <-- run snapshot ----- Backend <-- progress snapshot -- Scraper
                                |
                                +-- persist metadata/counters --> MongoDB

Scraper -- từng raw event, publish theo batch công việc --> Kafka
```

Pause/resume/cancel là request điều khiển riêng, không phải SSE. `202` xác nhận đã nhận yêu cầu; trạng thái `PAUSED`/`CANCELLED` mới xác nhận scraper đã thực hiện. Chi tiết tại [scraper-run-control.md](scraper-run-control.md).

## 4. Source để đối chiếu

- Buffer, flush, enrichment ảnh và counters: `apps/scraper/shared/src/scraper_shared/batches.py`.
- Produce từng event và chờ delivery callback: `apps/scraper/shared/src/scraper_shared/kafka.py`.
- Điểm flush từng nguồn: `collector.py`, `service.py` trong các package scraper; News dùng callback `on_feed` của collector và `publish_feed` của service.
- Tracker, GET detail và list: `apps/server/internal/scraper/service/run_service.go`; chu kỳ mặc định: `apps/server/internal/config/scrapers.go`.
- Polling UI: `apps/dashboard/src/features/scrapers/runs.tsx` và `hooks.ts`.

## 5. Kiểm chứng News publish theo feed

Ngày 2026-11-10: 33 test News và 11 test shared contract/Kafka/logging pass trong Docker. Test gồm publication trước khi feed chậm hoàn tất, dedup trong feed/giữa feed/giữa publisher, reset dedup giữa run, partial acknowledgment, lỗi parse/validate/health/mirror và pause/cancel không publish lại. Một integration test riêng dùng broker Kafka tạm cô lập, fake HTTP và parser thật: consumer đọc được bài đầu khi feed thứ hai còn chờ; sau đó nhận thêm đúng một URL mới, trong khi URL trùng bị loại. Không crawl nguồn tin thật và không ghi data test vào Kafka production.

Đã build và deploy riêng `news-scraper` cùng ngày sau khi xác nhận không có run News hoạt động. Suite trên image mới pass 33 test; integration case được skip trong lượt offline và đã pass riêng với broker cô lập. Hash hai module collector/service trong container khớp source; `/readyz` kiểm tra Kafka thành công và backend truy cập được scraper. Image trước deployment được giữ tại `deploy-news-scraper:before-feed-streaming-20261110`. Không restart source khác hoặc job transcript TikTok đang chạy.

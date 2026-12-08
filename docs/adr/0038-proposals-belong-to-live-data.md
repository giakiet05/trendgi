# ADR-0038: Keyword proposal và review chỉ thuộc dữ liệu live

> Status: Accepted<br>
> Date: 2026-12-01<br>
> Sửa: [ADR-0034](0034-llm-assisted-keyword-review.md) (LLM chấm proposal), [ADR-0014](0014-keyword-proposals-from-topics.md) (hàng chờ proposal)<br>
> Liên quan: [ADR-0020](0020-system-mode-and-namespaced-backtests.md) (namespace của backtest), [ADR-0033](0033-keyword-and-proposal-expiry.md) (hạn dùng), v0.9.0-plan.md (local reference: `docs/plans/v0.9.0-plan.md`) mục 3.7

## Bối cảnh

- ANALYZE_TOPICS đề xuất keyword cho topic EVENT mạch lạc ở mọi run, cả run của backtest series. Proposal không lưu namespace nên proposal của backtest lọt vào hàng chờ duyệt live.
- Ngày 01/12, cả 579 proposal ở local đều do backtest tạo: 548 EXPIRED, 29 PENDING và 2 APPROVED. Hai proposal APPROVED (của `bt-66k-v08-episode`) đã sinh 7 keyword đang chạy trên scraper live.
- Duyệt proposal là hành động lên thế giới thật: keyword quyết định từ nay cào gì. Backtest chỉ phát lại dữ liệu đã cào, không cào lại quá khứ bằng keyword khác.
- Nhiều series chạy song song, nên trạng thái scraper không thể đi theo một series nào.
- So sánh cấu hình chỉ công bằng khi các series dùng cùng dữ liệu đầu vào. Backtest mà ghi ngược vào live thì làm lệch các backtest sau.

## Quyết định

Backtest không đổi trạng thái scraper hay keyword. Proposal và review chỉ có hiệu lực ở live.

| | Live (`namespace: null`) | Backtest (namespace của series) |
|---|---|---|
| Topic, trend | có | có, riêng từng series |
| Keyword proposal | hàng chờ duyệt | chỉ xem ("hệ thống sẽ đề xuất gì"), không duyệt được |
| LLM chấm proposal | có | không |
| Vòng quét hết hạn | có (ADR-0033) | không |
| Vòng đời keyword, scraper | theo topic live (ADR-0033) | không đụng |

1. **Processor:** proposal lưu `namespace` của run (`parameters.topic_namespace`): `null` cho run live, tên series cho backtest. Bước chấm của ADR-0034 vẫn chỉ chạy ở run live, và giờ chỉ đọc proposal có `namespace: null`.
2. **Server:**
   - `GET /keyword-proposals` mặc định chỉ trả proposal live. Muốn xem một series thì truyền `filter[namespace]=<series>`.
   - Approve hoặc Reject proposal có namespace trả `409 KEYWORD_PROPOSAL_NOT_LIVE` và không đổi gì. Reject cũng bị chặn vì quyết định của người chỉ có nghĩa với hàng chờ live.
   - Vòng quét hết hạn chỉ đọc proposal live. Proposal backtest giữ nguyên trạng thái lúc series tạo ra.
3. **Dashboard:** trang Proposals đi theo nguồn dữ liệu đang chọn (thanh "Data" ở dev mode). Live thì có nút duyệt. Series backtest thì hiện danh sách chỉ đọc kèm ghi chú, không có ô chọn nguồn hay nút Approve/Reject.
4. **Dữ liệu cũ:** lệnh `python -m trend_processor backfill-proposal-namespace --confirm-database <db> [--dry-run]` gắn `namespace` cho proposal chưa có trường này, dựa trên `created_by_run_id` trong `pipeline_runs`.
   - Lệnh chỉ thêm trường: không xoá, không đổi `status` hay `revision`, proposal đã có `namespace` thì bỏ qua. Chạy lại nhiều lần không đổi gì.
   - Muốn hoàn tác thì `$unset: {namespace: ""}`.
   - Proposal chưa backfill (thiếu trường) vẫn được coi là live, nên phải chạy lệnh trước khi bật bản này ở môi trường có proposal cũ.

## Hệ quả

- Admin không thể vô tình biến keyword của một thí nghiệm thành keyword cào thật.
- Backtest vẫn cho thấy hệ thống sẽ đề xuất gì, đủ để so cấu hình, nhưng không mô phỏng được vòng phản hồi keyword → cào → topic, vì phải mô phỏng cả việc cào. Vòng này chỉ đo trên live bằng `items_into_topic` và `empty_crawls` (ADR-0033). Giới hạn này ghi vào khoá luận.
- Quyết định này không gỡ những gì đã lọt trước đó. 7 keyword sinh từ 2 proposal backtest đã APPROVED ở local vẫn đang chạy, admin phải tự tắt nếu không muốn giữ.
- **Còn mở: một query chỉ có một proposal.** Index `query_unique` và `_id = uuid5(query)` vẫn tính chung mọi namespace, nên một query đã có proposal backtest (kể cả EXPIRED) sẽ không bao giờ được đề xuất ở live, và ngược lại. Muốn tách hẳn thì phải đổi khoá thành `(namespace, query)` và tạo lại index. Việc này chưa làm trong ADR này.

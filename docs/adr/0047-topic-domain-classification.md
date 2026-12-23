# ADR-0047: Phân loại lĩnh vực của topic

> Status: Accepted, sửa bởi [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-12-06<br>
> Liên quan: plan v0.9.1 mục 3.13 (local reference: `docs/plans/v0.9.1-plan.md`), [ADR-0046](0046-public-site-trendgi-and-trend-publication.md), [báo cáo lab](../../experiments/topic-domain/REPORT.md)

## Bối cảnh

Dashboard và site public Trend Gì cần lọc topic/trend theo lĩnh vực (Thời sự, Drama, Thể thao...). Topic hiện chỉ có `category` là `EVENT / GENERAL / NOISE`. Đó là loại sự việc, không phải lĩnh vực, nên không dùng lại được. Kiệt chốt ngày 06/12/2026: 7 lĩnh vực + Khác, kèm 4 quy tắc phân xử theo thứ tự. Plan yêu cầu gán bằng lượt gọi LLM đang có, không thêm lượt riêng. Site public (ADR-0046) đã đọc sẵn `domain` / `domain_override` ở top-level topic để đẩy topic Drama vào hàng chờ duyệt.

Có hai chỗ lưu được cân nhắc:

- **A**: processor ghi `analysis.domain` và `analysis.domain_probabilities` (cùng chỗ với `scope`); admin sửa tay ở `domain_override` top-level.
- **B**: processor ghi `domain` top-level.

## Quyết định

Chọn **A** (Kiệt duyệt 06/12/2026).

1. **Mã lĩnh vực:** `NEWS` (Thời sự), `DRAMA`, `ECONOMY` (Kinh tế – Tài chính), `TECH` (Công nghệ), `ENTERTAINMENT` (Giải trí), `SPORTS` (Thể thao), `LIFESTYLE` (Đời sống – Sức khỏe), `OTHER` (Khác). Processor, server, dashboard và `apps/web` dùng chung bộ mã này.
2. **Gán:** lượt Decisions của bước phân tích topic thêm câu hỏi lựa chọn `domain`. Mỗi lựa chọn có mô tả theo bảng lĩnh vực của plan. Phần instructions ghi 4 quy tắc phân xử theo đúng thứ tự (cơ quan chức năng → NEWS; đời tư/mâu thuẫn người nổi tiếng → DRAMA; tác phẩm/thành tích → ENTERTAINMENT/SPORTS; còn lại theo sự việc). Prompt lên `topic-analysis-v9`. Quy tắc đặt tên giữ nguyên như v8, nên tên lưu từ v8 vẫn được gửi làm `previous_name`.
3. **Lưu:** `topics.analysis.domain` (null khi model từ chối hoặc thiếu câu trả lời), `topics.analysis.domain_probabilities` và `judgement_status.domain`. Lịch sử `topic_analyses` cũng chép hai field này. Câu trả lời thô được lưu cho mọi scope, kể cả NOISE.
4. **Sửa tay:** `PATCH /api/v1/admin/analytics/topics/:id/domain` với body `{"domain": "<mã>" | null}`. API này chỉ ghi `domain_override: {value, updated_at}` và một manual action `set_domain` có before/after. Identity, membership, `analysis`, `category_override` và trend đều không đổi.
5. **Lĩnh vực hiệu lực** = `domain_override.value`, nếu không có thì `analysis.domain`. Kết quả là **null khi category hiệu lực là NOISE**. Topic không phải NOISE mà không có lĩnh vực (phân tích trước v9, chưa phân tích, hoặc bị từ chối) vào nhóm **Chưa xác định** (`UNCLASSIFIED` trong bộ lọc dashboard). Server publication và dashboard dùng cùng quy tắc này.
6. **Trend** không lưu lĩnh vực mà hiển thị và lọc theo lĩnh vực hiện tại của topic của nó.

## Hệ quả

- Không thêm lượt gọi LLM, chỉ thêm một câu hỏi vào lượt Decisions. Bump lên v9 đổi `identity_key`, nên run đầu tiên sau deploy phân tích lại mọi topic của run đó và không dùng được LLM cache cũ. Chi phí token tương đương một lần đổi prompt.
- Topic dormant/archived chưa được phân tích lại vẫn ở nhóm Chưa xác định và vẫn truy cập được, không cần migration.
- Admin đổi topic từ NOISE sang EVENT/GENERAL thì lĩnh vực LLM hiện ra ngay mà không phải phân tích lại. Đổi ngược sang NOISE thì lĩnh vực ẩn đi nhưng không bị xóa.
- Store publication đổi từ đọc `domain` top-level (field chưa từng được ghi) sang `analysis.domain`. Quy tắc "Drama luôn chờ duyệt" của ADR-0046 giữ nguyên và giờ có dữ liệu thật.
- Site public chỉ bật chip và trang lĩnh vực khi `DOMAINS_ENABLED=true`. Local compose bật sẵn; production bật sau khi đủ topic được phân tích lại bằng v9.

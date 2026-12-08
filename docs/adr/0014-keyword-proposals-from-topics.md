# ADR-0014: Đề xuất keyword từ topic, admin duyệt rồi mới crawl

> Status: Accepted<br>
> Date: 2026-11-15<br>
> Liên quan: [ADR-0011](0011-backend-orchestrated-pipeline.md), [ADR-0013](0013-processing-steps-by-checkpoint.md) (mục `ANALYZE_TOPICS`), v0.2.0-plan.md (local reference: `docs/plans/v0.2.0-plan.md`) (quyết định Q3)

## Bối cảnh

- Scraper chỉ tìm theo các keyword đang bật trong `scraper_keywords`, và các keyword này hiện đều do người nhập (`origin.type = USER`). Server đã có `KeywordOriginTopic` nhưng chưa có chỗ nào tạo ra nó.
- Sau ADR-0013, `ANALYZE_TOPICS` đã đọc bài mẫu của từng topic và biết topic nào là một sự kiện cụ thể, nhất quán. LLM có thể đề xuất luôn câu tìm kiếm để thu thêm bài về sự kiện đó.
- Q3 trong v0.2.0-plan đã chốt: mọi đề xuất phải được admin duyệt. Lý do là keyword tạo ra request thật tới nền tảng, tốn quota, và một keyword sai sẽ kéo rác vào các run sau.
- Processor và server dùng chung database `trend_detection`, nhưng mỗi collection chỉ nên có một bên ghi chính.

## Các phương án

- **A. Processor ghi thẳng vào `scraper_keywords`:**
  - Ít việc nhất.
  - Bỏ qua bước duyệt của Q3. Processor phải biết luật của server (nguồn nào nhận keyword, chuẩn hoá query, UUIDv7, unique `{source, query}`).
  - Hai bên cùng ghi một collection, khó biết ai đổi gì.
- **B. Processor ghi `keyword_proposals`, server quyết định (chọn):**
  - Processor chỉ thêm bản ghi `PENDING`. Server là bên duy nhất đổi trạng thái và tạo `ScraperKeyword`.
  - Thêm một collection và một trang admin.
- **C. Processor gọi API của server để tạo đề xuất:**
  - Server giữ toàn quyền ghi.
  - Thêm phụ thuộc mạng từ worker sang server; hiện tại chiều gọi chỉ có server → worker (ADR-0011). Step lỗi khi server tạm không lên.

## Quyết định

> In the context of turning coherent event topics into new scraper searches under the rule that every proposal needs admin approval, facing a shared database where the processor knows topics and the server owns keywords, we decided that the processor only inserts PENDING proposals into its own `keyword_proposals` collection and the server alone decides them and creates scraper keywords, to keep each collection with one writer and keep the scraper's keyword rules in one place, accepting one more collection and a manual review step, because uncontrolled keywords cost quota and pollute later runs.

### Processor: sinh đề xuất

- `TopicDescription` có thêm `search_queries`: 1–3 câu tìm kiếm tiếng Việt. Đổi `SCHEMA_VERSION` lên 2 và `PROMPT_VERSION` lên `topic-analysis-v2`, nên mọi topic được phân tích lại ở lần chạy kế tiếp.
- Query được chuẩn hoá giống server: chữ thường, gộp khoảng trắng, 1–200 ký tự. Bỏ query trùng, giữ tối đa 3.
- Sau khi lưu `topics.analysis`, chỉ topic thoả cả 3 điều kiện mới sinh đề xuất: `coherence = COHERENT`, `flagged = false`, `scope = EVENT`.
- Bỏ query đã có trong `scraper_keywords` (bất kỳ nguồn nào).
- Bản ghi: `{_id = uuid5(query), topic_id, query, status: PENDING, topic_name, coherence, created_by_run_id, created_at, revision: 0}`. Ghi bằng upsert `$setOnInsert`, nên retry không tạo trùng và không đè bản ghi đã có.
- Unique index trên `query`, bất kể trạng thái: query đã bị từ chối thì không bao giờ được đề xuất lại.
- Counter `keyword_proposals_created` của step.

### Server: quyết định

- Module mới `internal/proposal`, mount ở `/api/v1/keyword-proposals`:
  - `GET ?filter[status]=&page[number]=&page[size]=`: mới nhất trước.
  - `POST /{id}/approve {sources, expected_revision}`: mỗi nguồn tạo một `ScraperKeyword` đang bật, `origin = {TOPIC, topic_id}`. Nguồn đã có query đó thì liên kết keyword cũ (`created: false`), không báo lỗi. News không nhận keyword.
  - `POST /{id}/reject {expected_revision}`.
- Chuyển trạng thái `PENDING → APPROVED | REJECTED` qua hàm thuần `Transition`, giống `ControlTransition`. Hai trạng thái sau là cuối.
- Ghi quyết định bằng compare-and-set trên `{status: PENDING, revision}`. Revision cũ hoặc đề xuất đã được quyết định thì trả `409 KEYWORD_PROPOSAL_CONFLICT`. Gửi lại đúng quyết định vừa làm (`revision = expected + 1`) thì trả bản ghi hiện tại, nên mất response vẫn retry được.
- Keyword được tạo trước khi ghi quyết định. Lỗi giữa chừng thì lần thử sau tìm thấy keyword đã tạo và liên kết lại.

### Ai sở hữu collection nào

| Collection | Processor | Server |
|---|---|---|
| `keyword_proposals` | Tạo index, chỉ insert bản ghi `PENDING` | Đọc, đổi `status`, `revision`, `decided_at`, `keywords` |
| `scraper_keywords` | Chỉ đọc để bỏ query đã crawl | Ghi duy nhất (tạo index, tạo, sửa) |
| `topics` | Ghi duy nhất | Chỉ đọc (analytics) |

## Hệ quả

- **Tích cực:**
  - Topic sự kiện tự sinh ra câu tìm kiếm, nhưng không keyword nào được crawl khi chưa có người duyệt.
  - Luật keyword (nguồn hợp lệ, unique `{source, query}`, UUIDv7, provenance) vẫn chỉ nằm ở server. Keyword từ topic hiện link ngược về topic trên dashboard.
  - Query đã từ chối không quay lại, admin không phải từ chối cùng một câu nhiều lần.
- **Tiêu cực:**
  - Thêm một collection mà hai bên cùng đụng tới, dù mỗi bên chỉ ghi phần của mình. Đổi shape bản ghi phải sửa cả processor lẫn server.
  - Đổi `SCHEMA_VERSION` làm lần chạy kế tiếp gọi lại LLM cho mọi topic, tốn thêm một lượt chi phí.
  - Unique trên `query` toàn cục: một query bị từ chối cho topic này cũng không được đề xuất cho topic khác về sau.
  - Có khe hở nhỏ: hai admin cùng duyệt một lúc thì keyword có thể đã được tạo trước khi một bên nhận 409. Keyword vẫn đúng (unique index chặn trùng); chấp nhận được với một admin.
  - Chưa tự tắt keyword khi topic kết thúc; admin tắt tay ở tab Keywords.

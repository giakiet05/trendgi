# ADR-0013: Chia step của Processing theo mốc lưu kết quả

> Status: Accepted, sửa bởi [ADR-0039](0039-decisions-judge-responses-write.md) (2026-12-02): Decisions chấm, Responses chỉ viết chữ, sửa bởi [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-11-15<br>
> Sửa đổi: [ADR-0012](0012-processing-bertopic-without-bertrend.md) (bullet "Pipeline")<br>
> Liên quan: [ADR-0011](0011-backend-orchestrated-pipeline.md), processing-backlog.md (local reference: `docs/plans/processing-backlog.md`), v0.2.0-plan.md (local reference: `docs/plans/v0.2.0-plan.md`), [processor-structure.md](../03-architecture.md)

## Bối cảnh

ADR-0012 chia stage Processing thành 3 step: `EMBED_DOCUMENTS → DISCOVER_TOPICS → EVALUATE_TRENDS`. Sau v0.1 và đợt lọc theo query (`b743c42`), cách chia này có các vấn đề:

- **`DISCOVER_TOPICS` gánh 4 việc:** lọc bài lạc query (`_off_query`), gom cụm (UMAP, HDBSCAN), mô tả cụm (c-TF-IDF, bài đại diện, mẫu), và khớp với topic cũ rồi ghi topic (`_write`).
  - Không chỉnh hay chạy lại riêng từng việc được. Đổi ngưỡng lọc query phải chạy lại cả gom cụm.
  - Dashboard chỉ thấy counter của cả step, không biết bài bị loại ở bước nào.
  - Kết quả trung gian (doc nào bị loại, doc nào vào cụm nào, cụm trước khi khớp) chỉ nằm trong RAM, chạy xong là mất.
- **Không có bước chốt input:** `eligible_documents()` được gọi lại ở cả `EMBED_DOCUMENTS` lẫn `DISCOVER_TOPICS`. Hai step chỉ dùng chung một tập doc vì cùng tham số, không phải vì có một danh sách đã lưu.
- **Tên step trùng tên loại run:** step `INGEST` nằm trong run kind `INGEST`. Đọc log, API và dashboard dễ nhầm hai khái niệm.
- **Bước LLM cho cụm (B4 trong v0.2.0-plan) chưa có chỗ đặt.** Bước này gọi dịch vụ ngoài, tốn tiền và lỗi được độc lập, nên nhét vào `DISCOVER_TOPICS` sẽ làm step này càng khó retry.

Ràng buộc phải giữ:

- Mỗi step là một job của worker theo ADR-0011, retry phải idempotent.
- `topic_assignments` vẫn giữ `{run_id, document_id, content_item_id, topic_id}` và chỉ có doc đã vào cụm. `experiments/ground-truth/evaluate.py`, `export_sample.py` và analytics của server đọc cấu trúc này.
- `LatestEvaluatedAt` của server vẫn tìm theo tên step `EVALUATE_TRENDS`.

## Các phương án

- **A. Giữ 3 step, chỉ thêm `ANALYZE_TOPICS`:**
  - Ít việc nhất, không phải migrate tên step.
  - Không giải quyết được vấn đề nào ở trên: vẫn không thấy bài bị loại ở đâu, vẫn không chạy lại riêng phần lọc hay phần gom cụm, input vẫn chưa được chốt.
- **B. Tách theo mốc lưu kết quả (chọn):**
  - Nguyên tắc: **một step là một mốc lưu kết quả đáng giữ**.
  - Tách khi phần việc đó tốn GPU hoặc tiền, gọi dịch vụ ngoài, lỗi được độc lập, hoặc cần chạy lại riêng.
  - Gộp khi chỉ là tính toán thuần trong RAM.
  - Ra 7 step Processing, mỗi step ghi một kết quả có ý nghĩa vào Mongo.
- **C. Tách tối đa, mỗi phép biến đổi một step:**
  - Ví dụ `REDUCE_DIMENSIONS`, `CLUSTER`, `MERGE_CLUSTERS`, `DESCRIBE_CLUSTERS` thành 4 step riêng.
  - Phải lưu vector UMAP và nhãn trung gian vào Mongo chỉ để step sau đọc lại, trong khi cả chuỗi chạy trong RAM vài phút.
  - Thêm job, thêm vòng orchestration và thêm chỗ lỗi mà không có lợi ích: không ai cần chạy lại riêng UMAP mà giữ HDBSCAN.

## Quyết định

> In the context of the Processing stage of a backend-orchestrated pipeline, facing a DISCOVER_TOPICS step that hides four concerns, recomputes its input and cannot host a paid LLM call, we decided for one step per persisted checkpoint, split where work costs GPU or money, calls an external service, fails or reruns independently, and merged where it is pure in-memory computation, to make every exclusion visible and every expensive result reusable, accepting more steps, two new collections and a step-name migration, because explainable filtering and cheap retries matter more than a short step list.

### Danh sách step

| Stage | Step | Việc | Ghi vào |
|---|---|---|---|
| PREPROCESSING | `SEAL_INPUT` | Giữ nguyên | run |
| | `STORE_OBSERVATIONS` | Đổi tên từ `INGEST`, logic giữ nguyên | `item_observations`, `content_items` |
| | `BUILD_DOCUMENTS` | Giữ nguyên | `item_documents` |
| PROCESSING | `SELECT_DOCUMENTS` | Chốt các doc đủ điều kiện tại T: version hiện hành, không dính cờ loại, trong cửa sổ. Đếm số doc bị loại theo từng cờ | `run_documents` (mới) |
| | `EMBED_DOCUMENTS` | Embed doc và query còn thiếu; đọc danh sách doc từ `run_documents` | `document_embeddings`, `query_embeddings` |
| | `FILTER_OFF_QUERY` | Lọc bài lạc query (logic cũ trong `_off_query`) | `run_documents.excluded_reason` và `query_relevance`, `content_items.topic_membership` (off_query) |
| | `CLUSTER_DOCUMENTS` | `reduce` → `cluster` → `merge` → `describe`. `merge` hiện trả nguyên nhãn, chừa chỗ cho việc gộp cụm | `run_clusters` (mới), `run_documents.cluster_label` |
| | `MATCH_TOPICS` | Lấy topic ứng viên, khớp cụm với topic cũ, ghi topic (logic cũ trong `_write`) | `topics`, `topic_assignments`, `content_items.topic_membership` |
| | `ANALYZE_TOPICS` | LLM chấm độ nhất quán và phạm vi, viết tên và tóm tắt tiếng Việt | `topics.analysis` |
| | `EVALUATE_TRENDS` | Giữ nguyên, vẫn đọc `topic_assignments` theo `run_id` | như cũ |

Áp nguyên tắc vào từng chỗ tách hoặc gộp:

- `SELECT_DOCUMENTS` tách khỏi `EMBED_DOCUMENTS`: danh sách doc là mốc dùng chung cho mọi step sau, và đếm số doc bị loại theo cờ là thông tin cần hiện trên dashboard.
- `EMBED_DOCUMENTS` đứng riêng: tốn GPU trên Modal, gọi dịch vụ ngoài.
- `FILTER_OFF_QUERY` tách khỏi gom cụm: cần chạy lại riêng khi đổi ngưỡng, và kết quả lọc (doc nào bị loại, cosine bao nhiêu) đáng lưu.
- `CLUSTER_DOCUMENTS` gộp 4 hàm `reduce`/`cluster`/`merge`/`describe`: đều là tính toán trong RAM, chạy liền một mạch. `describe` dùng BERTopic ở manual mode (`BaseDimensionalityReduction`, `BaseCluster`, truyền sẵn nhãn), nên vẫn có c-TF-IDF và cách đánh số cụm của BERTopic.
- `MATCH_TOPICS` tách khỏi gom cụm: ghi vào `topics` là thay đổi trạng thái dùng chung giữa các run, cần retry riêng với cơ chế idempotent sẵn có (`uuid5(run_id:label)`, `centroid_before`).
- `ANALYZE_TOPICS` đứng riêng: gọi API trả tiền, lỗi được độc lập (rate limit, refusal), không được làm hỏng topic đã ghi.

### Hai lớp lọc

- **`SELECT_DOCUMENTS` lọc trước khi embed:** cờ rác của preprocessing (`empty_text`, `short_text`, `bot_author`, `reply`, `low_content`), cửa sổ `[T − cluster_window, T]` và version preprocessing. Những doc này không cần vector, nên loại sớm để không tốn GPU.
- **`FILTER_OFF_QUERY` lọc sau khi embed:** điều kiện là cosine giữa vector của bài và vector của query đã tìm ra nó, nên bắt buộc phải có vector trước. Vector trung bình dùng để căn giữa vẫn tính trên toàn bộ doc đã chọn, đúng như code hiện tại.
- Vector của bài bị `FILTER_OFF_QUERY` loại vẫn được cache trong `document_embeddings`. Đổi ngưỡng lọc rồi chạy lại thì không phải embed lại.
- Không bật lọc (`query_relevance_min` rỗng) thì step không loại gì và ghi `skipped_reason`.

### Collection mới

- **`run_documents`**: một bản ghi cho mỗi doc được chọn trong một run.
  - `_id = "{run_id}:{document_id}"`, `run_id`, `document_id`, `content_item_id`, `source`, `published_at`, `text_sha256`.
  - `excluded_reason` (`null` hoặc `off_query`), `query_relevance`, `cluster_label` (`-1` là outlier).
  - Sau này có `merge` thì thêm `raw_cluster_label`.
  - Mỗi step ghi đè phần của mình theo `run_id`, nên retry ra cùng kết quả.
- **`run_clusters`**: một bản ghi cho mỗi cụm của một run, trước khi khớp topic.
  - `_id = "{run_id}:{label}"`, `label`, `size`, `centroid`, `keywords`, `representative_document_ids`, `sample_document_ids`, `sources`.
  - `MATCH_TOPICS` đọc cụm từ đây thay cho object trong RAM.

### Đổi tên `INGEST`

- Step `INGEST` đổi thành `STORE_OBSERVATIONS`. Tên mới nói đúng việc của step (lưu observation và content item), và không còn trùng với run kind `INGEST`.
- Backend có migration đổi `steps.name` của các run đã lưu, bật bằng biến môi trường, từ chối chạy khi còn run chưa kết thúc.
- `DISCOVER_TOPICS` của các run cũ giữ nguyên trong lịch sử. API dựng danh sách step từ `run.Steps` đã lưu, không lấy từ định nghĩa hiện tại, nên run cũ vẫn hiện đúng các step đã chạy. Retry một run mà step hiện tại đã bị bỏ thì backend trả `409 PIPELINE_STEP_RETIRED`.

### `ANALYZE_TOPICS`

Dùng OpenAI `gpt-6-luna`, kết hợp 2 API:

- **Decisions API** chấm 2 câu hỏi dạng lựa chọn cho mỗi topic:
  - `coherence`: `COHERENT` / `MIXED` / `INCOHERENT`.
  - `scope`: `EVENT` / `GENERAL` / `COMMERCIAL` / `CHITCHAT`.
  - Mỗi mức có xác suất, nên chỉnh được ngưỡng gắn cờ và đo được so với bộ nhãn. `flagged = P(INCOHERENT) ≥ LLM_INCOHERENT_FLAG_MIN`.
  - Không lưu lý do dạng văn bản (`coherence_reason`); dashboard hiện xác suất thay cho lý do.
- **Responses API với Structured Outputs** (`reasoning.effort=low`) viết `name` và `summary` bằng tiếng Việt. Không gửi `temperature`: API không nhận tham số này khi effort khác `none`.
- Topic bị gắn cờ không bị xoá. Dashboard hiện badge và có bộ lọc để ẩn.
- Chỉ gọi lại LLM khi topic chưa có `analysis`, identity (model, effort, prompt version, schema version) thay đổi, hoặc tập doc của topic đổi đủ nhiều (Jaccard dưới ngưỡng). Retry không gọi lại topic đã phân tích trong cùng run.
- Không cấu hình LLM thì step trả `skipped_reason: LLM_NOT_CONFIGURED`, không fail.

## Hệ quả

- **Tích cực:**
  - Thấy được mỗi doc dừng ở đâu: bị loại theo cờ, bị lọc vì lạc query, thành outlier, hay vào cụm nào. Dashboard và `evaluate.py` đọc được trực tiếp từ `run_documents`.
  - Đổi ngưỡng lọc query hoặc tham số gom cụm không phải embed lại. Lỗi LLM không làm mất kết quả gom cụm và khớp topic.
  - Input của Processing được chốt một lần ở `SELECT_DOCUMENTS`, các step sau đọc cùng một danh sách đã lưu.
  - Có chỗ cho gộp cụm (`merge`) và các bước LLM về sau mà không phải tách step lần nữa.
- **Tiêu cực:**
  - Từ 3 lên 7 step Processing: thêm job, thêm vòng orchestration, thêm hằng số và nhãn ở server, worker và dashboard.
  - Hai collection mới tăng dung lượng theo số run (khoảng 20k bản ghi `run_documents` mỗi run với cửa sổ 7 ngày hiện tại). Chưa có chính sách dọn run cũ.
  - Phải migrate tên step `INGEST` trong `pipeline_runs`, và giữ tương thích hiển thị cho `DISCOVER_TOPICS` của run cũ.
  - Thêm dependency `openai` và secret `OPENAI_API_KEY` cho processor. Decisions API có thể bị chặn với một số tài khoản; khi đó phải quay về chỉ dùng Responses.
  - Chạy lại từ một step giữa chừng (không phải retry step lỗi) vẫn chưa có; ghi là việc còn mở trong v0.2.0-plan.

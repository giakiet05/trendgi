# ADR-0029: Chọn encoder theo run bằng embedding profile

> Status: Accepted<br>
> Date: 2026-11-27<br>
> Sửa một phần: [ADR-0012](0012-processing-bertopic-without-bertrend.md) (encoder không còn là biến môi trường cố định)<br>
> Liên quan: v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.3 và 3.18

## Bối cảnh

- v0.8 phải so nhiều encoder (e5-large-instruct đang dùng, bge-m3, Vietnamese_Embedding, Qwen3-Embedding…) trên backtest 66k. Trước v0.8, model, revision, prompt và giới hạn token nằm trong env `EMBEDDING_*` của processor: muốn đổi model phải sửa env và restart, kéo cả stack đổi theo, và không backtest song song hai model được.
- Gõ tay model dễ sai prompt hoặc quên ghim revision; mỗi lần sai là phải embed lại cả cửa sổ.
- Vector đã được khoá theo danh tính encoder (`identity_key` = băm của model, revision, prompt, max_seq_length), nhiều model cùng tồn tại được. Topic cũng đã có `identity_key` và MATCH chỉ lấy ứng viên cùng khoá. Nhưng khoá chỉ là mã băm: nhìn `topics` hay `run_clusters` không biết model nào, và `run_clusters` không có khoá.
- Backtest series đọc config đang chạy ở mỗi run, nên đổi config giữa chừng thì một series trộn hai model.

## Các phương án

- **A. Giữ env, đổi bằng restart.** Không phải code, nhưng không backtest song song, dễ quên đổi lại, không ghi được model nào chạy series nào.
- **B. Cho gõ model tự do trong config processing.** Linh hoạt nhưng dễ sai revision/prompt, và chọn nhầm model nặng làm đội chi phí Modal.
- **C. Danh sách profile có tên trong một file đi cùng deploy, chọn profile trong config (chọn).** Thêm model = thêm một mục trong file (hiếm, khoảng 5 lần trong lab); dashboard chỉ có dropdown.
- **D. Quản lý profile trên giao diện, lưu MongoDB.** Tiện hơn C nhưng thêm 1–2 ngày (form, kiểm model trên Modal) trước hạn 05/01/2027.

## Quyết định

- **File profile:** `packages/contracts/src/trend_contracts/embedding_profiles.json` (`default` + `profiles`: label, model, revision ghim, prompt, max_seq_length, trust_remote_code), đọc bằng `trend_contracts.embedding_profiles.load_profiles`. Server giữ bản sao byte-giống-hệt bằng `go:embed` (`apps/server/internal/pipeline/model/embedding_profiles.json`); test `TestEmbeddingProfilesMatchContracts` báo lỗi khi hai bản lệch.
- Profile `e5-large` cho đúng `identity_key` cũ `597763011bd251f5`, nên 67k vector có sẵn dùng lại được. `trust_remote_code` và `label` không vào danh tính vì không đổi vector.
- **Tham số run:** `embedding_profile` (snapshot, nhóm `embedding` trên form Configuration; env seed `PROCESSING_EMBEDDING_PROFILE`). Rỗng = profile mặc định của worker. Worker từ chối profile lạ (`EMBEDDING_PROFILE_UNKNOWN` ở step, lỗi validate ở snapshot).
- **Env:** `EMBEDDING_PROVIDER`, batch, chunk, Modal app vẫn ở env (hạ tầng). `EMBEDDING_MODEL/REVISION/PROMPT/MAX_SEQ_LENGTH` bị bỏ; worker báo lỗi nếu còn đặt, để không ai tưởng env chọn model.
- **Worker:** mỗi step lấy encoder theo profile của run (`require_embedding(settings, parameters)`); `EMBED_DOCUMENTS` giữ một encoder cho mỗi profile. Modal app nhận thêm `trust_remote_code` (chỉ gửi khi bật, để app cũ chưa deploy lại vẫn chạy với e5).
- **Ghi model đọc được:** `topics.embedding_model` và `run_clusters.identity_key` + `embedding_model` (`model@revision7`). Lệnh `backfill-embedding-model` điền cho dữ liệu cũ (cụm cũ lấy khoá qua topic mà run đó gán). `drift_lab` lấy khoá của topic thay vì đoán từ một vector bất kỳ.
- **Backtest:** series nhận `parameters` (ghi đè config, kiểm hợp lệ lúc tạo), lưu `parameter_overrides`, áp lên mọi run của series. Form tạo series có ô chọn profile.
- **Lệnh mới:** `embed-corpus --profile P --from --to` embed trước mọi document hợp lệ trong cửa sổ (series sau không gọi encoder, thời gian run so được giữa các model); `rekey-topics --profile P [--namespace]` chuyển topic ACTIVE/DORMANT sang profile mới bằng centroid tính lại từ vector mới của thành viên lần cuối, lưu khoá cũ vào `identity_history`. Cả ba lệnh ghi vào database pipeline đòi `--confirm-database`.

## Hệ quả

- Đổi model là đổi một ô trong form hoặc chọn profile cho series; vector của mọi profile nằm cạnh nhau, quay lại model cũ không tốn gì.
- Đổi profile trên production mà không chạy `rekey-topics` thì bộ topic bắt đầu lại từ đầu (MATCH lọc theo `identity_key`); topic cũ tự sang DORMANT rồi ARCHIVED, trend đang mở tự kết thúc vì hết hoạt động.
- Thêm model phải sửa file và deploy lại cả server lẫn processor; app Modal phải `modal deploy` lại một lần để nhận `trust_remote_code`.
- Output của step không được lưu trên `pipeline_runs`, nên trang run hiện profile qua tham số của run, không qua output step.

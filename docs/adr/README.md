# Architecture decisions

Records retain their original IDs and decision dates. A decision may be historical or superseded; use [the current architecture](../03-architecture.md) for the implementation overview. Local planning references are not public-clone dependencies.

| ID | Decision | Recorded status |
| --- | --- | --- |
| [0001](0001-monorepo-architecture-and-component-decoupling.md) | ADR-0001: Polyglot monorepo with isolated services | Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 3–4](../03-architecture.md) |
| [0002](0002-apache-kafka-message-broker.md) | ADR-0002: Kafka as the ingestion buffer | Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 2.2, 5, and 7.3](../03-architecture.md) |
| [0003](0003-visobert-and-hdbscan-for-topic-clustering.md) | ADR-0003: ViSoBERT, UMAP, and HDBSCAN for Vietnamese topic clustering | Superseded by [ADR-0012](0012-processing-bertopic-without-bertrend.md) (2026-11-12): ViSoBERT with mean pooling merged distinct topics; the encoder is multilingual-e5-large-instruct. |
| [0004](0004-mongodb-persistence-engine.md) | ADR-0004: MongoDB for posts and trends | Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 2.8, 4.4, 6.4, and 7.3](../03-architecture.md) |
| [0005](0005-golang-gin-api-backend.md) | ADR-0005: Go and Gin for the serving API | Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 2 and 3](../03-architecture.md) |
| [0006](0006-react-vite-web-dashboard.md) | ADR-0006: React and Vite static dashboard | Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 2, 3, and 4](../03-architecture.md) |
| [0007](0007-python-scraper-runtime-and-private-poll-control.md) | ADR-0007: Python scraper runtime and private poll control | Implemented for scraper runtime; backend integration planned · Date: 2026-10-27 · Governing SAD: [Sections 2, 3, 4, and 5](../03-architecture.md) |
| [0008](0008-mongodb-aggregate-persistence-model.md) | ADR-0008: MongoDB aggregate persistence model | Accepted |
| [0009](0009-s3-image-archive.md) | ADR-0009: Lưu ảnh thu thập trong object storage tương thích S3 | Superseded by [ADR-0010](0010-minio-local-image-storage.md) |
| [0010](0010-minio-local-image-storage.md) | ADR-0010: Dùng MinIO cho kho ảnh local | Accepted |
| [0011](0011-backend-orchestrated-pipeline.md) | ADR-0011: Backend điều phối pipeline, Processor là worker chạy từng step | Accepted |
| [0012](0012-processing-bertopic-without-bertrend.md) | ADR-0012: Stage Processing dùng BERTopic với e5 trên Modal, không dùng thư viện BERTrend | Accepted; amended by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0013](0013-processing-steps-by-checkpoint.md) | ADR-0013: Chia step của Processing theo mốc lưu kết quả | Accepted, sửa bởi [ADR-0039](0039-decisions-judge-responses-write.md) (2026-12-02): Decisions chấm, Responses chỉ viết chữ; amended by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0014](0014-keyword-proposals-from-topics.md) | ADR-0014: Đề xuất keyword từ topic, admin duyệt rồi mới crawl | Accepted |
| [0015](0015-ci-shared-template.md) | ADR-0015: CI/CD qua template dùng chung, Compose làm manifest | Accepted |
| [0016](0016-seasonal-z-score-trend-detection.md) | ADR-0016: Tìm trend bằng baseline theo khung giờ và z-score Poisson | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0017](0017-tiktok-remote-captcha-viewer.md) | ADR-0017: Xác minh CAPTCHA TikTok từ xa qua màn hình ảo và noVNC | Accepted, partly superseded by [ADR-0023](0023-tiktok-automated-captcha-handling.md) (the scraper may now solve CAPTCHA itself; this viewer stays as the fallback) |
| [0018](0018-topic-matching-by-shared-items.md) | ADR-0018: Khớp topic qua các run bằng bài chung | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0019](0019-trend-lifecycle-v2.md) | ADR-0019: Vòng đời trend theo tỷ lệ 24 giờ, giữ một trend qua nhiều sóng | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0020](0020-system-mode-and-namespaced-backtests.md) | ADR-0020: System mode và backtest có namespace trên database chính | Accepted |
| [0021](0021-run-logs-in-mongodb.md) | ADR-0021: Lưu log run trong MongoDB `run_logs` | Accepted |
| [0022](0022-dashboard-updates-over-sse.md) | ADR-0022: Dashboard nhận thay đổi qua Server-Sent Events, bỏ polling | Accepted |
| [0023](0023-tiktok-automated-captcha-handling.md) | ADR-0023: Cho phép bộ cào TikTok tự xử lý CAPTCHA | Accepted |
| [0024](0024-topic-split-join-lifecycle-general-hysteresis.md) | ADR-0024: Nhập cụm tách đôi vào topic, vòng đời topic và độ trễ khi đóng trend GENERAL | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0025](0025-facebook-logged-out-scraper.md) | ADR-0025: Cào Facebook khi chưa đăng nhập, keyword qua DuckDuckGo | Accepted |
| [0026](0026-topic-merge-guard.md) | ADR-0026: Merge guard: trả bài về topic cũ khi HDBSCAN gộp hai topic vào một cụm | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0027](0027-trend-identity.md) | ADR-0027: Trend giữ câu chuyện lúc mở, topic được phép trôi | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0028](0028-facebook-signed-in-session-and-images.md) | ADR-0028: Cào Facebook bằng tài khoản đã đăng nhập, lấy cả ảnh | Accepted |
| [0029](0029-embedding-profiles-per-run.md) | ADR-0029: Chọn encoder theo run bằng embedding profile | Accepted |
| [0030](0030-oidc-sign-in-and-roles.md) | ADR-0030: Đăng nhập OIDC, hai vai trò và trang trend công khai | Accepted |
| [0031](0031-archive-backup-to-google-drive.md) | ADR-0031: Archive kiêm backup MongoDB và ảnh lên Google Drive qua service archiver | Accepted |
| [0032](0032-connect-google-drive-from-dashboard.md) | ADR-0032: Kết nối Google Drive cho archiver ngay trên dashboard | Accepted |
| [0033](0033-keyword-and-proposal-expiry.md) | ADR-0033: Hạn dùng của keyword proposal và scraper keyword | Accepted |
| [0034](0034-llm-assisted-keyword-review.md) | ADR-0034: LLM chấm keyword proposal, người vẫn duyệt (LLM_ASSISTED) | Accepted, sửa bởi [ADR-0038](0038-proposals-belong-to-live-data.md) (2026-12-01): proposal và review chỉ thuộc live; proposal của backtest chỉ xem, không duyệt được; sửa bởi [ADR-0039](0039-decisions-judge-responses-write.md) (2026-12-02): kết luận và cờ do Decisions chấm, `score` = P(APPROVE) × 100, Responses chỉ viết lý do; amended by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0035](0035-content-parts-and-compose-recipes.md) | ADR-0035: Document giữ từng phần nội dung, processing chọn công thức ghép | Accepted |
| [0036](0036-burst-pass-and-dimension-reduction-options.md) | ADR-0036: Burst pass và lựa chọn giảm chiều (thử nghiệm, mặc định tắt) | Accepted (thử nghiệm, mặc định giữ hành vi cũ); amended by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0037](0037-topic-as-central-object.md) | ADR-0037: Topic là đối tượng trung tâm, vòng đời lan từ topic | Accepted; amended by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0038](0038-proposals-belong-to-live-data.md) | ADR-0038: Keyword proposal và review chỉ thuộc dữ liệu live | Accepted |
| [0039](0039-decisions-judge-responses-write.md) | ADR-0039: Decisions API chấm, Responses API chỉ viết chữ | Accepted; amended by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0040](0040-facebook-public-group-seeds.md) | ADR-0040: Seed Facebook là Group công khai | Accepted |
| [0041](0041-llm-auto-approve-keywords.md) | ADR-0041: Chế độ LLM tự duyệt keyword proposal theo nhịp batch | Accepted |
| [0042](0042-two-scale-density-valley-graph-clustering.md) | ADR-0042: Two-Scale Density-Valley Graph Clustering and SmartMatch Guards | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0043](0043-tiered-topic-trend-naming-and-on-story-lifecycle.md) | ADR-0043: Phân tầng tên Topic / Trend và ngưỡng `on_story` trong vòng đời trend | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0044](0044-split-anchors-absorbed-topics-and-same-run-drift-end.md) | ADR-0044: Anchor khi tách cụm, topic bị hấp thụ và kết thúc trend drift trong cùng run | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0045](0045-source-share-cap-in-select-documents.md) | ADR-0045: Trần tỷ lệ nguồn ở SELECT_DOCUMENTS | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0046](0046-public-site-trendgi-and-trend-publication.md) | ADR-0046: Site public "Trend Gì" và quản lý xuất bản chủ đề | Accepted |
| [0047](0047-topic-domain-classification.md) | ADR-0047: Phân loại lĩnh vực của topic | Accepted; amended by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0048](0048-clustering-strategy-and-method-scoped-config.md) | ADR-0048: Strategy cho thuật toán clustering và config theo thuật toán | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0049](0049-comment-enrichment-and-collection-policy.md) | ADR-0049: Thu thập bình luận như enrichment và chính sách chọn bài | Accepted |
| [0050](0050-spark-distributed-valley-carve-clustering.md) | ADR-0050: Spark-Distributed Two-Scale Density-Valley Graph Clustering (Milestone 3A) | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0051](0051-redis-api-cache-aside.md) | ADR-0051: Redis cache-aside for backend API reads | Accepted |
| [0052](0052-trend-lifecycle-anti-greedy-and-cross-platform-gate.md) | ADR-0052: Anti-Greedy Trend Lifecycle, Wave Hysteresis, and Cross-Platform Soft Gate | Superseded by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0053](0053-remove-trendscore-and-tiered-ranking.md) | ADR-0053: Remove TrendScore and Adopt Transparent Tiered Ranking | Accepted; amended by [ADR-0056](0056-topic-centred-pipeline.md), ranking superseded by [ADR-0058](0058-three-part-trend-ranking.md) |
| [0054](0054-documentation-site-starlight.md) | ADR-0054: Documentation site with Astro Starlight | Accepted |
| [0055](0055-news-syndication-dampening-and-keyword-review-v3.md) | ADR-0055: News Syndication Dampening (Social Resonance Gate) and Keyword Review v3 | Accepted; amended by [ADR-0056](0056-topic-centred-pipeline.md) |
| [0056](0056-topic-centred-pipeline.md) | ADR-0056: Topic-centred pipeline | Accepted; amended by [ADR-0060](0060-one-event-one-topic.md) and [ADR-0062](0062-merge-same-names-and-widen-matter.md) |
| [0057](0057-per-target-crawl-queue.md) | ADR-0057: Hàng đợi cào theo từng target thay cho lịch cào cả danh sách | Proposed |
| [0058](0058-three-part-trend-ranking.md) | ADR-0058: Rank Trends by Recent Posts, Interactions and Size | Accepted |
| [0059](0059-timeline-edits-apart-from-runs.md) | ADR-0059: Keep a User's Timeline Edits Apart from the Data Runs Write | Accepted |
| [0060](0060-one-event-one-topic.md) | ADR-0060: One Large Event Is One Topic | Accepted |
| [0061](0061-facets-inside-topics.md) | ADR-0061: Parts of a Large Topic Are Facets, Not Topics | Accepted |
| [0062](0062-merge-same-names-and-widen-matter.md) | ADR-0062: Merge Topics with One Name in the Same Run and Keep the Matter as Wide as the Name | Accepted |

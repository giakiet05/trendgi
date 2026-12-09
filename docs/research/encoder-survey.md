# Khảo sát encoder cho lab v0.8.1 (3.3)

> Historical research/design note, preserved during the 2026-12-08 documentation consolidation. Its dated observations and proposals are not current runtime defaults. Use the [documentation index](../../README.md) for implementation guides.

Ngày 30/11/2026. Mục đích: chốt danh sách ngắn encoder để chạy lab ở v0.8.0-plan.md (local reference: `docs/plans/v0.8.0-plan.md`) mục 3.3, trước khi tốn tiền embed lại. Kết quả lab mới là căn cứ chọn; tài liệu này chỉ lọc ứng viên.

## 1. Ràng buộc lọc

| Ràng buộc | Giá trị hiện tại | Hệ quả |
| --- | --- | --- |
| Độ dài document | Compose v3 cắt tổng 1.450 ký tự (transcript 600, OCR 400) | Khoảng 350–500 token. Model 512 token vẫn đủ; context dài chỉ có lợi nếu sau này nới trần nội dung |
| Chạy trên Modal | `trend-embed`: torch 2.15, sentence-transformers 6.2.0, transformers 5.22.1, GPU L4/A10/T4, float32 | Model phải tải bằng `SentenceTransformer` với stack này; ≤ 1B tham số để giữ chi phí và tốc độ |
| Ghim revision | Profile trong `embedding_profiles.json` ghim commit SHA (ADR-0029) | Loại model không ghim được hoặc bắt buộc `trust_remote_code` khi có lựa chọn khác |
| Prompt | Profile có một chuỗi `prompt` dùng cho mọi document (gom cụm là bài toán đối xứng) | Model cần prompt bất đối xứng (query/document khác nhau) vẫn dùng được, lấy prompt phía query cho mọi document |
| Giấy phép | Khoá luận, không thương mại | Ưu tiên MIT/Apache; CC BY-NC chỉ để dự phòng |

## 2. Bằng chứng có sẵn

### 2.1 VN-MTEB (arXiv 2507.21500, bảng 3, 15, 16)

Bộ benchmark tiếng Việt duy nhất có mục clustering. 18 model, 41 dataset dịch máy từ MTEB tiếng Anh.

| Model | Tham số | Dim | Clustering (TB 5 dataset) | Tổng TB |
| --- | ---: | ---: | ---: | ---: |
| gte-Qwen2-7B-instruct | 7B | 3584 | 53.15 | 65.84 |
| **multilingual-e5-large-instruct** (đang dùng) | 560M | 1024 | **52.96** | **67.99** |
| e5-Mistral-7B-instruct | 7B | 4096 | 51.71 | 67.67 |
| gte-multilingual-base | 305M | 768 | 50.25 | 65.22 |
| gte-Qwen2-1.5B-instruct | 1.5B | 1536 | 47.64 | 63.47 |
| KaLM-embedding-m-mini-v1 | 494M | 896 | 46.85 | 62.02 |
| bge-m3 | 568M | 1024 | 45.90 | 64.90 |
| multilingual-e5-large (không instruct) | 560M | 1024 | 45.78 | 63.87 |
| AITeamVN/Vietnamese_Embedding | 568M | 1024 | 45.61 | 63.34 |
| halong_embedding | 278M | 768 | 43.42 | 61.60 |

- Model đang dùng đứng đầu nhóm dưới 1B ở cả clustering lẫn tổng, hơn bge-m3 khoảng 7 điểm clustering.
- Bản instruct hơn bản thường 7 điểm clustering: prompt có tác dụng thật, nên trục "có/không instruction" trong ma trận 3.3 đáng giữ.
- **Giới hạn:** dữ liệu dịch máy từ Reddit, StackExchange, 20 Newsgroups (văn viết, tiếng Anh gốc), không có văn mạng xã hội, teencode, tiếng lóng. Paper không ghi có dùng instruction khi chấm. Chưa có các model ra sau 07/2025 (Qwen3-Embedding, harrier, EmbeddingGemma 2).

### 2.2 So sánh khác trên tiếng Việt

- Blog [ndthuan.com](https://ndthuan.com/embeddinggemma-2-qwen3-embedding-vs-bge-m3/) (10/2026, tự nhận không phải benchmark khoa học): 19k bài báo tiếng Việt, 120 cặp có nhãn. bge-m3, Qwen3-Embedding-0.6B, EmbeddingGemma 2 hoà nhau về AUC cùng/khác câu chuyện (0,95–0,96). Qwen3 giữ được câu chuyện dài nhiều giai đoạn tốt hơn chút; EmbeddingGemma 2 nhạy với prompt, prompt `clustering` lại tệ nhất. Không chấm NMI/ARI.
- Một bài so E5-Large, BGE-M3, SimCSE trên tin tức tiếng Việt (ResearchGate 403388005) báo E5-Large tốt nhất về NMI (0,775). Không đọc được toàn văn nên không rõ bản instruct hay không; chỉ ghi để tham khảo.
- Các model chuyên tiếng Việt (AITeamVN, halong, vietnamese-bi-encoder) đều tinh chỉnh cho truy hồi văn bản luật (Zalo legal), số tự báo cũng là truy hồi; trên VN-MTEB clustering đều thua model gốc đa ngữ.

### 2.3 Model mới (2026), chưa có số tiếng Việt

Số MTEB đa ngữ v2 theo model card; khác cách đo với VN-MTEB, không so trực tiếp được.

| Model | Tham số | Dim (MRL) | Max token | Giấy phép | MTEB đa ngữ v2 | Ghi chú |
| --- | ---: | --- | ---: | --- | ---: | --- |
| Qwen/Qwen3-Embedding-0.6B | 0.6B | 1024 (32–1024) | 32K | Apache-2.0 | (clustering 52.33 đa ngữ) | Prompt `Instruct: …\nQuery:` như e5; card khuyên viết instruction tiếng Anh |
| Qwen/Qwen3-Embedding-4B | 4B | 2560 (32–2560) | 32K | Apache-2.0 | (clustering 57.15 đa ngữ) | Gấp khoảng 7 lần 0.6B về tính toán |
| microsoft/harrier-oss-v1-0.6b | 0.6B | 1024 | 32K | MIT | 69.0 | Ra 03/2026, nền Qwen3, last-token pooling; tiếng Việt có trong danh sách ngôn ngữ |
| microsoft/harrier-oss-v1-270m | 270M | 640 | 32K | MIT | 66.5 | Nền Gemma 3 |
| google/embeddinggemma-2 | 270M chữ (740M kèm ảnh/âm thanh) | 768 (128–768) | 8K | Apache-2.0, bỏ gate | 61.36 | Ra 10/2026; có prompt riêng `task: clustering \| query: `; cấm float16 |
| jinaai/jina-embeddings-v5-text-small | 677M | 1024 (32–1024) | 32K | CC BY-NC 4.0 | ~71.7 (nguồn phụ) | Bắt buộc `trust_remote_code` |

## 3. Danh sách ngắn

| # | Profile đề xuất | Model @ revision | Prompt dùng cho mọi document | Lý do chọn |
| --- | --- | --- | --- | --- |
| 0 | `e5-large` (mốc) | `intfloat/multilingual-e5-large-instruct` @ `274baa43` | như hiện tại | Đứng đầu VN-MTEB dưới 1B; cấu hình đang chạy |
| 1 | `gte-base` | `Alibaba-NLP/gte-multilingual-base` @ `6dde5e2e` | không | Rẻ nhất (305M, 768 dim), clustering VN-MTEB chỉ kém mốc 2,7 điểm; nếu bằng điểm thì luật 3.3 chọn nó vì rẻ hơn. transformers ≥ 5.18 không cần `trust_remote_code` |
| 2 | `qwen3-0.6b` | `Qwen/Qwen3-Embedding-0.6B` @ `97b0c614` | `Instruct: Identify the main topic or event of the given Vietnamese social media post\nQuery: ` | Kiến trúc RoPE thế hệ mới, MRL, context dài; bằng chứng tiếng Việt duy nhất (blog) là ngang bge-m3 và giữ câu chuyện dài tốt hơn |
| 3 | `harrier-0.6b` | `microsoft/harrier-oss-v1-0.6b` @ `f9b9dc8d` | cùng định dạng với #2 | Điểm MTEB đa ngữ cao nhất nhóm dưới 1B có giấy phép mở; chưa ai đo trên tiếng Việt |
| 4 | `gemma2` | `google/embeddinggemma-2` @ `f9972ac2` | `task: clustering \| query: ` | Model nhỏ nhất (270M phần chữ), có prompt clustering riêng; đại diện hướng "model nhỏ, prompt theo tác vụ" |

**Có điều kiện:** `Qwen/Qwen3-Embedding-4B` @ `5cf2132a` chỉ chạy nếu #2 thắng mốc theo luật 3.3, để xem tăng kích thước có đáng tiền không (Kiệt 27/11: "cân nhắc 4B").

**Loại, kèm lý do:**

| Model | Lý do loại |
| --- | --- |
| BAAI/bge-m3 | Cùng cỡ với mốc nhưng clustering VN-MTEB thấp hơn 7 điểm; thế mạnh (sparse, multi-vector) không dùng tới khi gom cụm |
| AITeamVN/Vietnamese_Embedding | Tinh chỉnh từ bge-m3 cho truy hồi văn bản luật; clustering VN-MTEB còn thấp hơn bge-m3; max 2048 token |
| halong_embedding, vietnamese-bi-encoder, SimCSE-PhoBERT | Clustering VN-MTEB thấp nhất nhóm; tối ưu cho truy hồi |
| multilingual-e5-large (không instruct) | Thua bản instruct đang dùng 7 điểm clustering |
| harrier-oss-v1-270m | Giữ làm dự phòng nếu #3 thắng và cần bản rẻ hơn |
| jina-embeddings-v5-text-small | CC BY-NC và bắt buộc `trust_remote_code`; điểm chỉ có từ nguồn phụ. Dự phòng |
| Model ≥ 7B (gte-Qwen2-7B, e5-Mistral) | Clustering VN-MTEB ngang mốc (53,15 so với 52,96) mà tính toán gấp hơn 10 lần |

So với danh sách nháp ở 3.3: giữ e5 (mốc), gte-multilingual-base, Qwen3-0.6B (4B có điều kiện); bỏ bge-m3 và AITeamVN theo số VN-MTEB; thêm harrier-0.6b và EmbeddingGemma 2 (đều ra sau khi viết danh sách nháp).

## 4. Việc cần làm trước khi chạy lab

1. **Thêm profile** cho #1–#4 vào `packages/contracts/src/trend_contracts/embedding_profiles.json` và bản sao `go:embed` ở server, ghim đủ SHA ở bảng trên.
2. **Kiểm tải trên Modal:** gọi `describe()` của `trend-embed` cho từng model với stack hiện tại. Chỗ dễ vỡ:
   - EmbeddingGemma 2 là model đa phương thức; nếu tải cả phần ảnh/âm thanh thì vẫn chạy được nhưng nặng hơn, cần kiểm `SentenceTransformer` tải phần chữ đúng không.
   - harrier dùng last-token pooling; cần thấy `Pooling` đúng trong `describe()`.
   - Qwen3 và harrier khi dùng float32 trên T4 (16 GB) vẫn vừa với 0.6B.
3. **Đo trước số token** của document v3 bằng tokenizer từng model (lab ghi số document bị cắt), để chắc 512 token của mốc không cắt mất nội dung so với model context dài.
4. **Chạy lab** theo thứ tự 3.3: encoder trên cấu hình hiện tại (UMAP và HDBSCAN như production) → giảm chiều → nội dung, chấm bằng scorer 3.17 trên bộ nhãn `trend-labels-20261127`, áp luật X = 5 điểm.

## 5. Nguồn

- [VN-MTEB: Vietnamese Massive Text Embedding Benchmark (arXiv 2507.21500)](https://arxiv.org/html/2507.21500v1)
- [EmbeddingGemma 2 and Qwen3-Embedding vs bge-m3 (ndthuan.com)](https://ndthuan.com/embeddinggemma-2-qwen3-embedding-vs-bge-m3/)
- [Systematic Evaluation of Modern Text Embeddings for Large-Scale Vietnamese News Clustering (ResearchGate, không đọc được toàn văn)](https://www.researchgate.net/publication/403388005_Systematic_Evaluation_of_Modern_Text_Embeddings_for_Large-_Scale_Vietnamese_News_Clustering_E5-Large_BGE-M3_and_SimCSE)
- Model card Hugging Face: [multilingual-e5-large-instruct](https://huggingface.co/intfloat/multilingual-e5-large-instruct), [gte-multilingual-base](https://huggingface.co/Alibaba-NLP/gte-multilingual-base), [Qwen3-Embedding-0.6B](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B), [Qwen3-Embedding-4B](https://huggingface.co/Qwen/Qwen3-Embedding-4B), [harrier-oss-v1-0.6b](https://huggingface.co/microsoft/harrier-oss-v1-0.6b), [harrier-oss-v1-270m](https://huggingface.co/microsoft/harrier-oss-v1-270m), [embeddinggemma-2](https://huggingface.co/google/embeddinggemma-2), [jina-embeddings-v5-text-small](https://huggingface.co/jinaai/jina-embeddings-v5-text-small), [bge-m3](https://huggingface.co/BAAI/bge-m3), [Vietnamese_Embedding](https://huggingface.co/AITeamVN/Vietnamese_Embedding), [halong_embedding](https://huggingface.co/hiieu/halong_embedding)
- Revision lấy từ `https://huggingface.co/api/models/<id>` ngày 30/11/2026.

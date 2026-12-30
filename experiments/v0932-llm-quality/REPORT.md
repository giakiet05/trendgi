# Kết quả đánh giá chất lượng phân tích LLM trên bộ prod (Jev 1.16 và DeepSeek V4.1 Flash)

**Tỷ lệ tuân thủ lược đồ JSON đạt 99,7%–100% (đạt tiêu chí ≥ 99%). Độ bám bài của tóm tắt đạt tốt trên nhóm chủ đề mở trend (0% sai sự thật, 100% không lạc đề), nhưng lộ rõ 3 lỗi ở nhóm chủ đề nhỏ không mở trend khi tắt suy luận (`reasoning_effort=none`).**

## 1. Tỷ lệ tuân thủ lược đồ JSON trên chuỗi `v0930-prod` (28 run)

Đếm toàn bộ kết quả đã lưu trong MongoDB (`pipeline_runs`, `topic_analyses`, `topic_checks`) của chuỗi `v0930-prod`, không gọi lại API.

| Vai trò & Model | Bước / Lời gọi | Tổng lượt (cả cache) | Gọi API thật | Đạt (OK) | Từ chối / Lỗi | Thiếu (Incomplete) | Tỷ lệ đạt |
|---|---|---:|---:|---:|---:|---:|---:|
| **Viết JSON** (`deepseek/deepseek-v4.1-flash`) | `ANALYZE_TOPICS` (phân tích chủ đề) | 512 | 318 | 511 (317 API) | 0 | 1 (Run 10) | **99,69% API** (99,80% tổng) |
| **Viết JSON** (`deepseek/deepseek-v4.1-flash`) | Chia & tóm tắt khía cạnh (facets) | 775 (395 chia + 380 viết) | – | 775 | 0 | 0 | **100,0%** |
| **Chấm quyết định** (`typesafe/jev-1.16`) | `MATCH_TOPICS` (phân loại & ghép cụm) | > 5.100 cụm (1.334 cache) | – | Toàn bộ | 0 | 0 | **100,0%** |
| **Chấm quyết định** (`typesafe/jev-1.16`) | `REVIEW_TOPICS` (kiểm chủ đề & cặp trùng) | 1.195 (1.145 topic + 50 cặp) | – | 1.195 | 0 | 0 | **100,0%** |
| **Chấm quyết định** (`typesafe/jev-1.16`) | `ANALYZE_TOPICS` (kiểm chủ đề, gộp tên, duyệt bài) | 1.914 (85 + 30 + 501 + 1.298) | – | 1.914 | 0 | 0 | **100,0%** |

- **Ghi chú về 11 bản ghi `PENDING` trong `topic_analyses`:** 11 bản ghi này thuộc 11 chủ đề ở trạng thái `ARCHIVED` (10 chủ đề bị gộp ngay qua bước gộp tên trùng và 1 chủ đề bị gỡ bỏ trong cùng run), nên không đi tới bước viết đầy đủ; không phải lỗi JSON.
- **Chi phí token toàn chuỗi 28 run:** `MATCH_TOPICS` dùng 12,44M input / 0,43M output; `REVIEW_TOPICS` dùng 1,60M input / 0,23M output; `ANALYZE_TOPICS` dùng 8,87M input / 1,63M output (tổng cộng 3.576 lượt trúng cache).

## 2. Độ bám bài của bản tóm tắt (Faithfulness & Focus)

Chọn ngẫu nhiên phân tầng (`seed=42`) gồm **20 chủ đề** từ kết quả cuối chuỗi `v0930-prod` (12 chủ đề đã mở trend và 8 chủ đề không mở trend). Mỗi chủ đề được đọc đối chiếu trực tiếp với toàn bộ 18 bài viết nguồn (`read_document_ids`, tổng 360 bài). **Người đánh giá là trợ lý LLM đọc trực tiếp văn bản gốc, không gọi API ngoài.**

| Chỉ số | Toàn bộ 20 chủ đề (81 nhận định) | Nhóm mở trend (12 chủ đề, 48 nhận định) | Nhóm không mở trend (8 chủ đề, 33 nhận định) |
|---|---:|---:|---:|
| **Không lạc đề (No off-topic)** | **20/20 (100,0%)** | 12/12 (100,0%) | 8/8 (100,0%) |
| **Độ tập trung (Focus)** | **79/81 (97,5%)** | 48/48 (100,0%) | 31/33 (93,9%) |
| **Bám bài trực tiếp (`SUPPORTED`)** | **67/81 (82,7%)** | 40/48 (83,3%) | 27/33 (81,8%) |
| Kế thừa run trước / ngoài 18 bài cuối (`UNSUPPORTED_IN_SAMPLE`) | 11/81 (13,6%) | 8/48 (16,7%) | 3/33 (9,1%) |
| **Sai sự thật hoặc lỗi sinh văn bản (`CONTRADICTED` / `DEFECT`)** | **3/81 (3,7%)** | **0/48 (0,0%)** | 3/33 (9,1%) |

### Phân tích các điểm nổi bật và 3 lỗi phát hiện được

- **Khả năng lọc nhiễu tốt:** Ở các cụm có trộn 4–6 bài ngoài lề trong 18 bài mẫu (như *Đại hội Thể thao toàn quốc*, *Tăng Duy Tân cầu hôn Bích Phương*, *Miss Grand International All Stars*), bản tóm tắt đều giữ đúng mạch chuyện chính (20/20 không lạc đề).
- **Lý do có 13,6% nhận định không nằm trong 18 bài cuối:** Prompt `topic-writer-v7` nhận bản tóm tắt của run trước kèm 18 bài mới của run hiện tại để cập nhật tích lũy, nên các con số đã xuất hiện ở các run trước (ví dụ 197 HCV ở Đại hội Thể thao, 150.000 lượt khách ở Ngày của Phở) được giữ lại trong bản tóm tắt dù không xuất hiện trong 18 bài của run cuối.
- **Ba lỗi thật sự phát hiện trên mẫu (đều thuộc nhóm không mở trend):**
  1. **Sai dữ kiện thực tế (1 ca — *Sân vận động VinFast – Trống Đồng*):** Bài gốc nêu "16.700 người trên công trường" và "30.000 kỹ sư, công nhân đang làm việc tại công trường", nhưng bản tóm tắt viết nhầm thành *"Gần 16.700 đến 30.000 người đang theo dõi hình ảnh tiến độ mỗi ngày"*.
  2. **Lọt chỉ dẫn tự kiểm prompt (1 ca — *JBL Fest 2026*):** Cuối đoạn tóm tắt lọt câu nội bộ *"Không đúng format yêu cầu – cần viết lại chính xác 3 câu. Bỏ phần thừa và viết lại đủ 3 câu, khoảng 70 từ. Điền đủ mọi trường."*
  3. **Lặp nội dung và bị cắt cụt (1 ca — *2 Ngày 1 Đêm Mùa 5*):** Nửa sau đoạn tóm tắt lặp lại nhiều câu về tập 111 và tập 112 rồi bị cắt giữa chữ (*"Đây là chương trình truyền h…"*).

Hai lỗi định dạng/lặp xuất hiện trong cấu hình tiết kiệm `writing.topic_effort = none` (tắt suy luận của DeepSeek V4.1 Flash); có thể khắc phục bằng hậu kiểm hoặc bật mức suy luận `low` khi cần.

## Giới hạn

- **Độ đúng cảm xúc (Sentiment accuracy):** Đề cương có nêu chỉ số này nhưng chưa đo vì không có tập nhãn cảm xúc cho bộ prod và đã chốt không gán nhãn thêm.
- **Người đọc mẫu:** Đánh giá độ bám bài do trợ lý LLM thực hiện trên mẫu 20 chủ đề, chưa có người đánh giá độc lập bên thứ ba.

## File kết quả

- [results/json_compliance.json](results/json_compliance.json): thống kê chi tiết tỷ lệ JSON và bộ đếm run.
- [results/sample_20_topics.json](results/sample_20_topics.json): 20 mẫu chủ đề kèm 360 bài viết gốc.
- [results/faithfulness_20_topics.json](results/faithfulness_20_topics.json): bảng chấm chi tiết từng chủ đề và nhận định.

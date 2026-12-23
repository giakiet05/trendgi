# ADR-0043: Phân tầng tên Topic / Trend và ngưỡng `on_story` trong vòng đời trend

> Status: Superseded by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-12-03<br>
> Sửa: [ADR-0027](0027-trend-identity.md) (khoá cứng `trends.title`), [ADR-0039](0039-decisions-judge-responses-write.md) (argmax thô của `on_story`)<br>
> Liên quan: v0.9.0-plan.md (local reference: `docs/plans/v0.9.0-plan.md`) mục 3.4, 3.10, 3.17

## Bối cảnh

Sau khi triển khai gom cụm `valley_carve` + SmartMatch (ADR-0042) và chạy backtest `bt-66k-v09-valley-carve-dedup` (19 trend, 0 FP), ba vấn đề thực tế xuất hiện ở tầng LLM và vòng đời trend:

1. **Paraphrase lệch và đóng băng tiêu đề trend (ADR-0027):** `ANALYZE_TOPICS` luôn đặt tên mới từ đầu mỗi khi thành viên đổi quá 30%, còn `ANALYZE_TRENDS` khoá cứng `trends.title` tại thời điểm mở và ép model lặp nguyên `locked_title` (`10/10` mốc Olympia lặp cùng tiêu đề vòng loại dù câu chuyện đã sang chung kết và có nhà vô địch).
2. **Argmax thô của `on_story` gây báo drift oan (ADR-0039):** `analyze_trends.py` lưu thẳng `on_story.choice` không qua ngưỡng xác suất. Hai ca borderline trên `bt-66k-v09-valley-carve-dedup` bị gắn nhầm `DRIFTED`: Olympia (`P(DRIFTED)=0,47` vs `P(ON_STORY)=0,43`) và Harry Kane (`0,47` vs `0,47`), trong khi hai ca drift thật có tổng xác suất lệch rất cao (`0,96` và `0,98`).
3. **`on_story` mới chỉ để hiển thị, chưa chặn `REVIVED` sai:** Trend cướp cây xăng (`a369761a`, `container_at_open=false`) đã bị `on_story = DRIFTED` (`P(DRIFTED)=0,76`, `P(off_story)=0,96`) khi topic trôi sang các vụ trộm sông Đồng Nai, nhưng vẫn kích hoạt nhầm `REVIVED` wave 2 (`PEAKED`).

## Quyết định

1. **Topic giữ vai trò chủ đề bao trùm (`topic-analysis-v7`):**
   - `TopicInput` nhận thêm `previous_name` (tên từ lần phân tích gần nhất).
   - Decisions API (`coherence`, `scope`) chỉ nhận `render_evidence(topic)` thuần túy để không bị thiên lệch bởi tên cũ. Responses API nhận `render_describe_input(topic)` nối dòng `Current topic name` ở cuối, giữ chung prefix để tận dụng prompt caching.
   - Prompt yêu cầu đặt `name` ở cấp chủ đề bao trùm (8–20 âm tiết), giữ nguyên tên hiện tại trừ khi sai bản chất hoặc quá hẹp.

2. **Trend giữ mỏ neo `identity` bất biến, nhưng tiêu đề `trends.title` tiến hoá khi `ON_STORY` (`trend-analysis-v5`):**
   - `trends.identity` vẫn khoá một lần ở run mở đầu tiên (giữ nguyên tinh thần chống drift kiểu "ếch luộc" của ADR-0027).
   - `ON_STORY_QUESTION` làm rõ các chặng tiếp nối, kết quả và phản ứng của cùng một sự kiện/cuộc thi/vụ việc vẫn là `ON_STORY`.
   - `TREND_INSTRUCTIONS` bỏ yêu cầu lặp `locked_title`, yêu cầu `title` luôn nêu tên sự kiện/thực thể chính đi kèm diễn biến mới nhất (truyền thêm `current_title` để tránh paraphrase thừa khi không có diễn biến mới).
   - `ANALYZE_TRENDS` chỉ cập nhật `trends.title` khi `on_story == ON_STORY` và mô tả `OK`; khi `DRIFTED`, `ABSORBED` hoặc bị từ chối thì giữ khoá cứng tiêu đề gần nhất.

3. **Ngưỡng hiệu chỉnh `on_story` và tác động vòng đời (`EVALUATE_TRENDS`):**
   - Tính tổng xác suất lệch `P(off_story) = P(DRIFTED) + P(ABSORBED)` (`resolve_on_story`):
     - `P(off_story) < 0,70` → giữ `ON_STORY`.
     - `P(off_story) >= 0,70` → chọn nhãn cao hơn giữa `DRIFTED` và `ABSORBED`.
   - `trend_analyses` lưu thêm `on_story_probabilities` để kiểm tra chuỗi và hiệu chỉnh.
   - Trong `EVALUATE_TRENDS`:
     - **Tự đóng trend đang mở (`STORY_DRIFTED`):** đóng sang `ENDED` khi lần phân tích gần nhất có `P(off_story) >= 0,85` hoặc có `2` lần phân tích liên tiếp bị `DRIFTED`/`ABSORBED` (`>= 0,70`).
     - **Chặn `REVIVED` (`trends_revive_blocked_drifted`):** trend đã `ENDED` có lần phân tích cuối là `DRIFTED`/`ABSORBED` không được revive; nếu cụm mới đủ điều kiện `opens`, hệ thống mở trend mới cho câu chuyện mới.

## Kiểm chứng (Evidence Replay trên `bt-66k-v09-valley-carve-dedup`)

- **Check tất định (19 trend naming):** `v5` vòng 2 đạt `title_length_ok 19/19` (vs `18/19` của `v4`), `title_has_primary 13/13` (ngang `v4`), `entities_complete 11/13` (vượt `9/13` của `v4`), `list_counts_ok 19/19`.
- **Follow-up (15 trend có `identity`):** Olympia chuyển từ `DRIFTED (0,47)` sang `ON_STORY (1,00)` và tiêu đề cập nhật theo diễn biến vô địch; Harry Kane giữ `ON_STORY`; cướp cây xăng (`a369761a`) giữ `DRIFTED` (`P(off_story) = 0,93 >= 0,85`), đủ điều kiện tự đóng và chặn revive.
- **Topic (`v7`, 38 topic):** `title_has_primary 19/19`, `list_counts_ok 36/36`.

## Hệ quả

- Đổi `PROMPT_VERSION` (`topic-analysis-v7`, `trend-analysis-v5`) làm cache miss một lần cho topic và trend đang mở.
- Dashboard `Story timeline` (3.17 Bước 1) và `trends.title` tự động hiển thị tiêu đề tiến hoá theo diễn biến mới khi `ON_STORY`, không cần đổi API Server hay UI.
- Các ngưỡng `0,70` / `0,85` / streak `2` hiện đặt làm hằng số ở processor; có thể đưa lên cấu hình sau nếu dữ liệu live cho thấy cần chỉnh.

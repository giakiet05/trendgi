# Danh tính topic khi tách cụm và topic trùng đang hiển thị (plan v0.9.1 mục 3.7)

> Ngày 05/12/2026. Replay không gọi LLM, không ghi vào dữ liệu live. Code: nhánh `fix/topic-trend-identity`.

## Câu hỏi

1. Khi một topic lẫn hai câu chuyện tách thành hai cụm có số bài chung gần bằng nhau, phần nào nên giữ ID?
   Ca production ngày 04/12: topic `c0f6ee9f` (101 bài, tên "Ông Thân Nhơn cứu người") tách thành cụm Sơn La (77 bài, giữ 45 bài cũ) và cụm Thân Nhơn (102 bài, giữ 40 bài cũ). Matcher xếp theo số bài chung nên Sơn La giữ ID. Trend Thân Nhơn vì thế hiện summary Sơn La, còn câu chuyện Thân Nhơn mở thêm một trend thứ hai.
2. Topic cũ không được nối tiếp nhưng bài đã dồn sang một topic khác (Shark Thủy 167 → 467, Quán Nhà Haha 26 → 103) vẫn hiện ACTIVE thêm 24 giờ. Đánh dấu chúng thế nào để không ẩn nhầm sự kiện nhỏ?

## Dữ liệu

| Bộ | Nguồn | Run | Cụm |
|---|---|---|---|
| `fixture_prod_20261205` | 14 run live gần nhất trên homeserver, đọc read-only, nạp vào lab-mongo local | 13 replay | 356 |
| `bt-66k-v09-prompt-v7-v5` | series 66k local | 58 | 2.233 |
| `bt-66k-v09-valley-carve` | series 66k local | 58 | 2.296 |

Nhãn: `trend-labels-20261127` (14 sự kiện), dùng để kiểm tra các quyết định bị đổi có chạm sự kiện có nhãn hay không.

## Cách đo

- `replay_anchors.py`: với từng run, dựng lại candidate và thành viên như `candidate_topics`/`topic_members` thấy từ lịch sử đã lưu, rồi gọi `match_by_shared_items` hai lần: không và có `anchors`. Mỗi run replay độc lập trên lịch sử thật, không xích hệ quả qua run sau. Baseline tái lập đúng quyết định đã lưu ở 355/356 cụm prod và 1.996/2.233 cụm của series v7-v5. Chỗ lệch là các cụm mà guard/join của series đã đổi sau matcher; replay không chạy lại guard/join.
- `replay_absorbed.py`: với từng run, tìm candidate còn trong cửa sổ ACTIVE nhưng không được run viết lại, có ít nhất 50% bài nằm ở một topic của run. Đo thêm cosine (đã trừ mean các centroid của run) giữa centroid cũ của topic và centroid của topic nhận bài.
- Anchor của topic là các document representative + sample của các cụm nó nhận ở lần xuất hiện gần nhất. Đây là evidence `ANALYZE_TOPICS` dùng để đặt tên.

## Kết quả

### Anchor khi tách mơ hồ

Luật đầu tiên: phần nào giữ nhiều anchor hơn thì thắng. Luật này đổi 19 quyết định trên v7-v5 và có ca sai: topic "Phiên tòa xét xử Mr Pips và Shark Bình" chuyển sang cụm "Nam sinh hành hung cô giáo" chỉ vì cụm này giữ 13 anchor so với 10. Sample là ngẫu nhiên, nên chênh vài anchor chỉ là nhiễu.

Luật chốt: một cụm chỉ tranh topic khi số bài chung của nó đạt ít nhất 50% số bài chung của cụm dẫn đầu. Nó giành được ID khi giữ ít nhất gấp đôi số anchor của cụm dẫn đầu và hơn ít nhất 3 anchor.

| Bộ | Quyết định đổi | Chi tiết |
|---|---|---|
| prod | 2 cụm (một topic) | Thân Nhơn (40 chung, 7 anchor) giữ `c0f6ee9f`; Sơn La (45 chung, 3 anchor) thành topic mới. Đúng ca lỗi. |
| v7-v5 | 2 cụm | "Giải bóng chuyền VĐQG" về đúng cụm cùng tên (6 so với 1 anchor). "Mưa lớn miền Trung và triều cường" về cụm mưa lớn miền Trung (7 so với 3). |
| valley-carve | 2 cụm | Hai ca tương tự v7-v5. |

Không quyết định nào bị đổi chạm cụm có sự kiện có nhãn, nên ARI và phát hiện của 14 nhãn không bị ảnh hưởng ở mức từng run.

### Topic bị hấp thụ

| Bộ | Chỉ xét share ≥ 0,5 | Thêm cosine ≥ 0,93 | Số topic riêng |
|---|---|---|---|
| prod | 58 lượt | 16 lượt | 9 |
| v7-v5 | 182 lượt | 38 lượt | 18 |

Chỉ xét share thì luật bắt cả các sự kiện nhỏ bị cụm rộng khác chủ đề nuốt, ví dụ "Ô nhiễm không khí Hà Nội" vào cụm showbiz (cos -0,01) và "Hội nghị Quân chính" vào cụm biên chế (0,70). Các ca trùng thật có cosine 0,94–1,0: Shark Thủy (0,94–0,96), Quán Nhà Haha (0,97), V-League (0,999), "Ngày hội sống xanh" vào topic cùng tên (0,996). Ngưỡng 0,93 loại được các ca 0,91 không chắc chắn: điện thoại thông minh vào "AI, thiết bị số", V-League vào U17.

## Quyết định

- MATCH dùng anchor với hai ngưỡng `SPLIT_ANCHOR_RATIO = 0,5` và `SPLIT_ANCHOR_MIN_FACTOR = 2` / `SPLIT_ANCHOR_MIN_LEAD = 3`. Anchor đọc từ `run_clusters` của run thành viên, nên retry cho cùng kết quả.
- Topic bị hấp thụ (`ABSORBED_MIN_SHARE = 0,5`, `ABSORBED_MIN_COS = 0,93`) chỉ đổi trạng thái hiển thị: `lifecycle_status = DORMANT`, `absorbed_into = {topic_id, run_id, share}`. Topic vẫn là candidate của matching. v0.7 vòng 2 đã đo phương án loại topic khỏi matching (SUPERSEDED) và thấy nó làm phân mảnh các run sau. Khi một cụm nối tiếp lại topic, `absorbed_into` bị xoá và topic về ACTIVE.

## Giới hạn

- Replay đo từng run độc lập. Chưa chạy lại cả series 66k với matcher mới, vì processor local đang chạy image của worktree khác. Hệ quả xích chỉ giới hạn ở 2 topic đổi ID mỗi series, đều không có nhãn.
- Trùng ngay trong cùng một run (Quán Nhà Haha 71 + 26 ở run đầu tiên, cả hai là topic mới) không thuộc phạm vi matcher. Luật absorbed xử lý ca này từ run sau, khi topic nhỏ không được nối tiếp. Gộp trong cùng run vẫn phụ thuộc join/guard và policy kích thước ở 3.8.
- Ngưỡng cosine 0,93 chốt từ 13 run prod và 58 run của một series. Cần theo dõi log `topic absorbed by another topic` sau deploy.

## File

- `replay_anchors.py`, `replay-prod-20261205.json`, `replay-bt-66k-v09-prompt-v7-v5.json`, `replay-bt-66k-v09-valley-carve.json`
- `replay_absorbed.py`, `absorbed-prod-20261205.json`, `absorbed-bt-66k-v09-prompt-v7-v5.json`

## Kiểm chứng production (v0.9.4, 05/12/2026)

- Lúc 06:19 UTC deploy v0.9.4 lên homeserver. Trước khi tag đã kiểm tra: không có scraper hay pipeline đang chạy, main CI xanh.
- Sửa dữ liệu bằng `repair_off_story_content.py`. Dry-run tìm được đúng 1 trend: `697ccf96`, đã ENDED, đang mang tiêu đề Thân Nhơn nhưng summary của Sơn La. Sau khi apply, summary và entities quay về câu chuyện Thân Nhơn của run `01a23f1f`; verdict `DRIFTED` vẫn giữ. Bản `analysis` trước khi sửa nằm trong `repair-dryrun-prod-20261205.jsonl`.
- Run live `01a24500` (07:00 UTC) chạy bằng v0.9.4, COMPLETED, không có log WARN/ERROR. Run này đánh dấu 5 topic bị hấp thụ, cả 5 đều là trùng thật:
  - Quán Nhà Haha (26 bài, 0,81) → "Chương trình thực tế Quán Nhà Haha"
  - Luật Đất đai 2027 → "Quy định mới của Luật Đất đai về cấp sổ đỏ từ 2027"
  - tai nạn liên hoàn → "Xe đầu kéo tông liên hoàn 5 ô tô trên Quốc lộ 9"
  - chuyển tiền nhầm → "Công an xác minh chuyển nhầm..."
  - idol K-pop → "Khoảnh khắc và tin tức về thần tượng K-pop"
- Shark Thủy 167 (`88c88fc1`) đã chuyển DORMANT theo lifecycle thường, vì quá 24 giờ không được nối tiếp.
- Trend: chỉ còn một trend Thân Nhơn đang mở (`121553d6`, PEAKED, ON_STORY); `697ccf96` đã ENDED. Run này không có trend drift nào cần kết thúc.

# Backtest `bt-66k-v07r8`: luật chủ `recent`, join cos 0,4, danh tính trend, `TOPIC_DRIFTED`

> 26/11/2026. Plan: docs/v0.7.0-plan.md (local reference: `docs/plans/v0.7.0-plan.md`) mục 3.11. ADR: [0026](../../../../docs/adr/0026-topic-merge-guard.md), [0027](../../../../docs/adr/0027-trend-identity.md).
> Cùng cửa sổ với `bt-66k-v07r6` (20/10 17:00 đến 04/11 05:00 UTC, bước 6 giờ, 59 run). Config series (revision 10): join 0,5, cos 0,4, guard 30/0,3, GENERAL×2. Code: `dev` sau PR #69.
> `bt-66k-v07r7` chạy nhầm với config mặc định của stack local (join 0, guard 0), nên không dùng để so. Series đó chỉ dùng để kiểm danh tính trend: 13/13 trend có `identity`.

## Topic (đo trên assignment đã lưu, `lab rematch --stored`)

| Chỉ số | v07r6 (`id`, cos 0,5) | v07r8 (`recent`, cos 0,4) |
|---|---|---|
| Topic | 74 | **80** (đúng số lab dự đoán) |
| Sống 1 run | 12 | 10 |
| Topic bị nuốt trong cụm gộp | 52 | **43** |
| Đổi topic chính của sự kiện mẫu | 15 | **13** |
| Drift share | 0,118 | **0,107** |
| Phát hiện / không ghép | 15 / 7 | 14 / 6 |
| Thời gian series | 82 phút | 34 phút (token tách sẵn, cache LLM) |

Sự kiện mẫu (số topic / độ thuần topic chính / topic được phát hiện / giờ phát hiện đầu):

| Sự kiện | v07r6 | v07r8 |
|---|---|---|
| organ_donation | 1 / 0,855 / 1 / 18 | 1 / 0,855 / 1 / 18 |
| iphone_duo | 1 / 0,633 / 1 / 42 | 1 / 0,633 / 1 / 42 |
| bigbang | 7 / 0,903 / 4 / 6 | **6** / 0,887 / 4 / 6 |
| california_fitness | 1 / 0,365 / 0 / – | 1 / 0,365 / 0 / – |
| halloween | 1 / 0,848 / 1 / 6 | 1 / 0,848 / 1 / **24** |
| olympia | 1 / 0,66 / 1 / 0 | 1 / 0,66 / 1 / 0 |

## Trend

12 trend (v07r6: 13).

- **ECCO:** đóng sau 18 giờ với lý do **`TOPIC_DRIFTED`**. Ở v07r6 trend này còn PEAKED tới hết series.
- **Tên trend giữ nguyên câu chuyện:** "Lương thưởng Tết 2027 và việc làm lao động ECCO". Ở v07r6 tên đã thành "ECCO Việt Nam giải thể, áp lực việc làm và tiền lương…".
- **BIGBANG, iPhone Duo, Olympia, bầu cử Mỹ, trại giam A2, Chủ tịch Quốc hội Lào:** giữ nguyên trạng thái và độ dài.
- **Shark Bình:** không còn trend. Ở v07r6 trend này đã bị DISMISSED. Ở v07r8 câu chuyện nằm trong topic thùng chứa GENERAL "Tin thời sự và quản lý hành chính cuối tháng 10", nên không mở trend.
- **Halloween:** phát hiện chậm 18 giờ (31/10 11:00 thay vì 30/10 17:00). Đây **không do luật ghép**: topic có cùng thành viên (199 → 203 → 299 → 426 bài) và cùng z ở cả hai series. Khác nhau là scope LLM trả về, vốn sát ngưỡng: lúc 30/10 17:00, v07r6 ra EVENT 0,61, v07r8 ra GENERAL 0,55, nên cổng GENERAL chặn thêm 3 run. LLM không tất định, và cache giữ lại câu trả lời của lần gọi đầu.

## Rủi ro

- Halloween ở v07r8 có `scope_before_open = GENERAL`. Nếu scope lật về GENERAL lúc trend còn mở, `TOPIC_DRIFTED` sẽ đóng nó ngay, trong khi trước đây phải chờ 2 lần GENERAL. Ở series này điều đó không xảy ra (trend kết thúc vì `BACK_TO_PRE_TREND_LEVEL` sau 42 giờ). Nhưng luật thùng chứa nhạy với scope sát ngưỡng. Hướng xử lý có thể làm ở v0.8: chỉ coi là thùng chứa khi xác suất GENERAL trước lúc mở cao (ví dụ ≥ 0,7), hoặc khi topic đã GENERAL ≥ 2 lần liền.

## Kết luận

Tiêu chí "Xong khi" của mục 3.11:

- Không trend nào đổi sang câu chuyện khác: **đạt**.
- Không trend nào sống trên topic GENERAL quá 1 run: **đạt** (ECCO đóng).
- Topic bị nuốt giảm (52 → 43): **đạt**.
- 6 sự kiện mẫu giữ nguyên số trend; độ trễ giữ nguyên ở 5/6. Halloween chậm do scope LLM sát ngưỡng, không do thay đổi của 3.11.

Release v0.7.2. Rủi ro thùng chứa chuyển sang plan v0.8.

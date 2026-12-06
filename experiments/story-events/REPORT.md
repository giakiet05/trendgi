# Khóa tên topic và diễn biến gộp (plan v0.9.1 3.18)

Ngày chạy: 06/12/2026. Branch `feat/topic-name-lock-story-events`, nối tiếp `claude/topic-domain-7439ce`. Image local `local-story-events-f798067` cho server, dashboard và processor.

## Câu hỏi

1. Sau khi khóa tên topic lúc mở trend, tên trend có luôn bằng tên topic không?
2. Prompt `trend-analysis-v8` (`new_events` có ngày, input gồm các sự kiện đã ghi nhận) có cho ra một timeline không lặp không?
3. Tốn bao nhiêu token?

## Cách chạy

Series `bt-3d-v091-namelock-events`: 13 run, 01/11 05:00 → 04/11 05:00 UTC, bước 6 giờ, cùng `parameters` với series trước `bt-3d-v091-domain-sharecap-naming`:

```json
{"analysis_mode": "full", "clustering_method": "valley_carve", "detection.general_end_analyses": 2, "keyword_review_mode": "MANUAL",
 "source_max_share": 0.5, "topic_guard_drop_remnant_below": 15, "topic_guard_min_items": 30, "topic_guard_min_share": 0.3,
 "topic_guard_trend_min_items": 0, "topic_join_min_cos": 0.55, "topic_join_min_lex_cos": 0.3, "topic_join_min_overlap": 0.5,
 "topic_match_min_topic_share": 0.25}
```

Kết quả đọc qua `GET /api/v1/admin/analytics/snapshot?namespace=bt-3d-v091-namelock-events` và counter của từng run.

## Kết quả

| Chỉ số | Series trước (`…-domain-sharecap-naming`) | Series này |
|---|---|---|
| Trend có tên bằng tên topic | 11/13 | **13/13** |
| Lần khóa tên topic | — | 13 (mỗi trend một lần, lúc đặt tên đầu) |
| Lần phân tích trend | — | 25 |
| Input token ANALYZE_TRENDS | — | khoảng 124k (cache trend mất vì đổi prompt) |
| Input token ANALYZE_TOPICS | — | khoảng 11k (275/277 lần phân tích trúng cache) |

Hai trend lệch ở series trước nay đã khớp:

- "ECCO Việt Nam giải thể nhà máy Bàu Bàng": topic giữ đúng tên này.
- "Phạm Duy Anh bị bắt sau vụ trộm tiệm bánh ở TP.HCM": topic giữ đúng tên này.

Counter trong bản ghi run xuất hiện hai lần (`progress` và `counts` của mỗi attempt). Số trong bảng đã chia đôi.

### Timeline sự kiện

Mỗi trend có 1–7 sự kiện. Ví dụ ECCO: 3 sự kiện, không lặp. Sự kiện giải thể (ngày 02/11) chỉ xuất hiện một lần dù trend được phân tích hai lần. Lần phân tích thứ hai chỉ thêm sự kiện mới: 12 doanh nghiệp đến tuyển dụng.

| Ngày | Ghi nhận lúc (UTC) | Sự kiện |
|---|---|---|
| 2026-11-02 | 03/11 05:00 | ECCO Việt Nam dừng sản xuất tại nhà máy Bàu Bàng từ chiều 2/11 để làm thủ tục giải thể. |
| (không rõ) | 03/11 05:00 | Doanh nghiệp được đưa tin cam kết chi lương tháng 13 và thêm hỗ trợ cho người lao động. |
| (không rõ) | 03/11 11:00 | Ít nhất 12 doanh nghiệp đến tuyển dụng công nhân tại nhà máy; cơ quan chức năng kết nối việc làm. |

Olympia có 7 sự kiện qua 3 lần phân tích: nhà vô địch, cổ vũ ở hai điểm cầu, nhận xét trận đấu, điểm số, giải thưởng 50.000 USD, khoảnh khắc ngôi sao hy vọng. Không câu nào lặp lại.

## Hạn chế

- Nhiều sự kiện không có ngày (`date` rỗng) khi bài đăng không nêu rõ. Dashboard đặt chúng ngay trước lần phân tích đã ghi nhận chúng, nên thứ tự vẫn đúng tương đối nhưng không có nhãn ngày.
- Việc bỏ trùng dựa vào model đọc danh sách sự kiện đã ghi nhận. Processor chỉ loại thêm các câu trùng y nguyên. Một diễn biến cũ được viết lại kiểu khác hẳn vẫn có thể lọt qua. Với 13 trend lần này chưa thấy ca nào.
- Learjet có một sự kiện từ lần phân tích 02/11 05:00 (phòng không quanh Mar-a-Lago) mà sau đó được làm rõ là tin đồn. Timeline ghi lại đúng những gì bài đăng nói lúc đó; model không sửa lại sự kiện cũ.
- Chưa đo trên bộ 66k, và chưa kiểm tra tay giao diện trang trend.

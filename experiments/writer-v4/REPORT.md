# Thử prompt viết `topic-writer-v4` trên 10 topic (27/12/2026)

**Kết luận: chưa đạt.** Diễn biến gọn hẳn và không còn đọc lại bài cũ, nhưng model vẫn ghi lại cùng một việc bằng câu khác. Trượt 3 trong 6 tiêu chí đã chốt trước ở [plan v0.9.25](../../docs/v0.9.25-plan.md), phần B. Theo plan thì dừng, không chỉnh prompt cho vừa 10 topic này.

## Cách thử

- 10 topic của `v0924-prod`: 5 topic nhiều diễn biến nhất, 5 topic ngẫu nhiên (seed 42).
- Viết lại từ đầu, theo đúng thứ tự các lần viết cũ, mỗi topic tối đa 11 lần. Đây là số lớn nhất giữ tổng số lần gọi trong mức 60.
- Dùng đúng code đọc bài, viết và lưu của ANALYZE_TOPICS trên một database riêng. Database lab chỉ đọc. Không gọi bước chấm.
- Model `deepseek/deepseek-v4.1-flash`, không suy luận. Chạy một lần duy nhất: 58 lần gọi, 58 thành công, 362.693 token vào, 90.959 token ra.

## Kết quả

| Tiêu chí | Ngưỡng | Kết quả | |
|---|---|---|---|
| Số mục mỗi ngày | tối đa 5 | nhiều nhất 5 (bản cũ 28) | Đạt |
| Bài mới đã từng đọc | 0 | 0; nạp lại lần nữa ra cùng danh sách ở 58/58 lần | Đạt |
| Đủ 5 đề xuất mỗi bên | ≥ 95% lần viết | 57/58 (98%). Một lần model điền chữ "GHI" vào một ô mỗi bên | Đạt |
| Mục chỉ là nhận định | ≤ 5% | 15/179 (8,4%), đọc tay | **Trượt** |
| Mục lặp ý | ≤ 1 mỗi topic | 4 topic vượt: 3, 3, 3 và 2 mục | **Trượt** |
| Không sót việc lớn | 0 | sót 1: topic `f27694b6` không có mục nói chính việc qua đời | **Trượt** |

Cả 58 lần viết đều có câu lý do rủi ro, dài nhất 36 từ.

| Topic | Diễn biến cũ | Mới | Nhiều nhất một ngày, cũ → mới | Lặp ý ở bản mới |
|---|---|---|---|---|
| `46b83db9` | 64 | 26 | 28 → 5 | 3 |
| `7b19fc0f` | 40 | 17 | 10 → 4 | 3 |
| `e5dad390` | 55 | 39 | 11 → 5 | 1 |
| `cd284817` | 48 | 40 | 9 → 5 | 2 |
| `1b5d9ebc` | 53 | 33 | 14 → 5 | 3 |
| `f27694b6` | 6 | 4 | 4 → 2 | 0 |
| `24cfadb8` | 4 | 4 | 2 → 3 | 0 |
| `0374e283` | 5 | 4 | 1 → 2 | 0 |
| `6057ad44` | 10 | 8 | 4 → 4 | 0 |
| `546d50e9` | 4 | 4 | 1 → 2 | 0 |

"Lặp ý" là mục không nói thêm việc nào so với các mục khác của topic. Một người đọc, nên số này có thể lệch một hai mục.

## Việc bị sót có lặp lại không

Không thấy lặp lại. `repeat_first.py` viết lại đúng lần viết của `f27694b6` 10 lượt, cùng bài đọc và cùng prompt:

- 0/10 lượt sót việc qua đời: 8 lượt có câu ghi rõ, 2 lượt chỉ nhắc trong mục hậu sự ("sau khi cô qua đời").
- Tính cả lần thử là 1/11. Kết quả trên giữ là trượt vì tiêu chí chốt trước là không sót lần nào.
- Ngày của mục này chưa ổn định: 5 lượt ghi 6/12 (đúng theo bài đọc), 4 lượt gắn vào 8/12, 1 lượt không có ngày.
- Mới lặp trên một topic, nên chưa phải tỷ lệ sót chung.

## Vì sao còn lặp

- Model **có thấy** các diễn biến đã ghi (prompt gửi tối đa 60 mục) và được dặn không ghi lại, nhưng ở topic `46b83db9` vẫn ghi quyết định của ngày 10/12 ở bốn lần viết liên tiếp, mỗi lần một câu khác.
- Code chỉ chặn được câu trùng nguyên văn. Mục lặp lại được đánh dấu bước ngoặt nên còn đẩy mục phụ khác ý ra khỏi ngày đã đủ 5.
- Vậy thêm lời dặn vào prompt khó giải quyết. Hướng hợp lý hơn: trước khi lưu, hỏi model chấm từng mục mới "đã có trong danh sách chưa" và "có phải việc đã xảy ra không", một lần gọi cho mỗi lần viết. Đã làm sau đó: [event-filter](../event-filter/REPORT.md).

## Giới hạn

- Bản mới bắt đầu từ dòng thời gian trống. Topic đang chạy thật vẫn giữ các mục cũ dài.
- Chỉ một model và một lần chạy. Model prod (luna) chưa thử.
- 5 topic ngẫu nhiên chỉ có một lần viết, nên phần lặp ý chủ yếu nói về 5 topic lớn.

## Chạy lại

`extract.py` xuất dữ liệu từ lab, `run_trial.py` viết lại, `measure.py` đếm. Nguyên văn bài và câu trả lời không commit vì repo công khai.

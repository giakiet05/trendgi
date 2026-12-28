# Tìm topic trùng tên và mô tả hẹp hơn tên

28/12/2026. Thử ngoài pipeline cho plan v0.9.30 (`docs/v0.9.30-plan.md`, nhánh `docs/defense-prep`), mục A và B. Model: DeepSeek V4.1 Flash tìm và viết, Jev 1.16 xác nhận, không bật suy luận.

**Kết luận: dùng được với tên topic của bản hiện tại.** Bắt đủ 12/12 topic trùng của `v0929-prod`, không gộp nhầm cặp nào. Với tên topic kiểu cũ thì bước tìm đạt 83/90, nhưng qua bước xác nhận chỉ còn 74/90.

## Kết quả

| Tiêu chí, đặt trước khi chạy | Đạt khi | Kết quả |
|---|---|---|
| `v0929-prod`: topic trùng được bắt | Từ 11/12 | 12/12, cả hai lần chạy |
| `v0924-prod`: topic trùng được bắt | Từ 90% | Tìm ra 83/90 (92%), gộp được 74/90 (82%) |
| Cặp cấm bị gộp | 0 | 0 |
| Mô tả hẹp hơn tên, trong 78 topic còn sống | Đủ 3, báo nhầm tối đa 4 | Đủ 3, báo thêm 1 |
| Mô tả viết lại, đọc tay | Không rộng hơn tên, không dính giai đoạn | 4/4 đạt |

Tiêu chí thứ hai không nói rõ tính ở bước tìm hay sau khi xác nhận. Tính kết quả cuối thì **chưa đạt**.

Chuỗi `overhaul3-prod` chạy thêm, ngoài plan: tìm ra 18/23, gộp được 16/23, không gộp nhầm.

Câu hỏi được viết trước và không sửa lần nào sau khi xem kết quả. `v0924-prod` và `overhaul3-prod` chạy sau cùng.

## Vì sao tên kiểu cũ đạt thấp hơn

Prompt đặt tên cũ lấy tên theo từng phần hoặc từng giai đoạn. 16 topic bị sót của `v0924-prod` gồm:

- 6 topic Đại hội Thể thao. Bốn topic là hai phần ngang hàng, ví dụ "Cờ tướng tại Đại hội" và "MMA tại Đại hội": không cái nào chứa cái nào nên Jev trả lời là khác nhau. Hai topic còn lại DeepSeek không tìm ra, dù danh sách có topic của cả đại hội.
- 4 topic về Nvidia, đáp án coi là một chuyện còn Jev coi là khác.
- 3 topic Giáng sinh, 2 topic kỷ niệm 80 năm và 1 topic G20. Phần lớn có tên không gợi ra nhau, ví dụ "Lời thề non sông tổ chức tại Mỹ Đình".

Từ v0.9.29, tên lấy theo cả sự kiện nên nhóm đầu gần như không còn. Loại trùng mà tên không gợi ra nhau thì bước này không bắt được, vẫn phải nhờ `REVIEW_TOPICS`.

## Mô tả rộng hơn chưa đủ để tránh topic trùng

Đem cụm Manchester United ở run cuối hỏi lại với topic Ngoại hạng Anh đầu tiên:

| Mô tả của topic | Cùng chuyện |
|---|---:|
| Đang lưu: "Trận Man City gặp Chelsea ở vòng 15…" | 0% |
| Rộng bằng tên: cả mùa giải | 47% |

Mô tả hẹp đúng là một nguyên nhân, nhưng sửa xong vẫn dưới mức 70% để nối. Có thể vì các bài mẫu của topic vẫn chỉ nói về trận đấu đó; chưa kiểm chứng. Vậy bước so tên mới là thứ chặn được ca này, còn mô tả chỉ giúp thêm.

Hai topic đó trùng nguyên tên, mà Jev vẫn trả lời khác nhau 74% khi đọc mô tả cũ. Vì vậy trùng nguyên tên phải gộp thẳng, không hỏi xác nhận.

## Ghi nhận khác

- Ở một run, DeepSeek xếp 18 tên không liên quan vào một nhóm. Jev loại hết, chỉ tốn thêm lời gọi. Lần chạy lại không gặp.
- Mô tả báo thêm là "Xung đột Nga - Ukraine", đang ghi "giai đoạn cuối năm".
- Chi phí cả năm lượt: tối đa 0,07 USD, tính theo giá làm tròn lên.

## Giới hạn

- `v0929-prod` là chỗ phát hiện ra lỗi, nên 12/12 không phải bằng chứng trên data mới.
- Danh sách tên ở mỗi run được dựng lại, giả định topic trùng rời danh sách ngay sau run sinh ra nó. Thứ tự này do đáp án quyết định, không phải do kết quả của LLM.
- Chưa thử việc gộp ảnh hưởng tới các run sau. Backtest mới trả lời được.

## Chạy lại

```bash
docker exec -i overhaul-processor-1 python -c "$(cat trial.py)" find v0924-prod < ../ground-truth/sets/benchmark-prod-v1/events.json > find.jsonl
```

```bash
python3 score.py v0924-prod find.jsonl
```

`trial.py matter <chuỗi>` kiểm mô tả, `root_cause.py` hỏi lại ca Manchester United. Script chỉ đọc MongoDB và tự dừng khi một lượt vượt 0,06 USD.

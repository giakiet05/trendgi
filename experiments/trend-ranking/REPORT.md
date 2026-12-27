# Xếp hạng trend có tính tương tác: không đạt, giữ cách xếp cũ

> 27/12/2026. Cách đo và tiêu chí ở [README.md](README.md), commit trước khi tính ra bảng nào. Không gọi LLM, không chạy backtest, chỉ đọc Mongo lab.

**Tóm tắt.** Công thức độ mới 50%, tương tác 25%, độ phủ 25% trượt tiêu chí 2: bỏ đi **một** bài nhiều tương tác nhất thì khoảng 6% số lượt đổi quá 2 hạng. Trang public vẫn xếp theo số bài 24 giờ như cũ. Không chỉnh trọng số để cứu.

| Tiêu chí | `v0924-prod` | `overhaul3-prod` | Kết quả |
|---|---|---|---|
| 1. Danh sách trend không đổi | 0/1.388 dòng lệch | 0/1.438 dòng lệch | Đạt |
| 2. Bỏ bài mạnh nhất, đổi không quá 2 hạng | **46/700 lượt vượt** | **43/729 lượt vượt** | **Không đạt** |
| 3. Trend chủ yếu trên báo không bị dồn xuống | tụt trung bình −0,77 hạng, 0 lượt rơi | tụt trung bình −0,39 hạng, 0 lượt rơi | Đạt |
| 4. Đọc 10 hạng đầu | chờ Kiệt | chờ Kiệt | Chưa chấm |

Mỗi run có 11 tới 38 trend đang mở, giữa là khoảng 31. So với bảng cũ, mỗi trend lệch trung bình 2,1–2,3 hạng, nhiều nhất 11.

## Tiêu chí 1

`trend_rules.py` và `update_trends.py` không đổi dòng nào. Integration test của bản cài đặt (commit `db4021f`): cùng bộ bài, có số tương tác, không có, hoặc chỉ có số đọc sau mốc, đều ra cùng danh sách trend.

## Tiêu chí 2: vì sao trượt

| Số hạng bị đổi | 0 | 1 | 2 | 3 | 4 trở lên |
|---|---:|---:|---:|---:|---:|
| `v0924-prod`, công thức mới | 440 | 147 | 67 | 18 | 28 |
| `v0924-prod`, bảng cũ | 556 | 120 | 23 | 1 | 0 |
| `overhaul3-prod`, công thức mới | 481 | 152 | 53 | 26 | 17 |
| `overhaul3-prod`, bảng cũ | 597 | 111 | 16 | 5 | 0 |

- **Phần tương tác là nguyên nhân chính.** Chỉ bỏ bài đó khỏi phần tương tác, giữ nguyên số bài, kênh và nguồn, thì đã có 28 và 27 lượt vượt. Chỉ đổi số bài, kênh, nguồn thì 9 và 6. Điểm trung bình của các topic nằm sát nhau, nên lệch vài phần trăm là vượt qua nhiều topic.
- **Mốc 5 bài gây nhảy.** 14 và 9 lượt vượt là topic có đúng 5 bài có điểm: mất một bài thì cả phần tương tác bị bỏ.
- **Phần lớn nằm ngoài 10 hạng đầu.** Trong 10 hạng đầu, 8/280 và 9/280 lượt vượt; bảng cũ là 1/280 và 0/280.
- **Bảng cũ cũng không đạt tuyệt đối** (1 và 5 lượt vượt), nên mức "không trường hợp nào" là rất chặt. Nhưng công thức mới vượt nhiều gấp khoảng 9 tới 46 lần, không phải do ngưỡng khắt khe.

## Tiêu chí 3

Có 22 và 31 lượt trend chủ yếu trên báo. 16 và 22 lượt trong đó không đủ 5 bài có điểm nên được tính bằng hai phần còn lại. Tụt nhiều nhất là 2 và 3 hạng. Số âm nghĩa là trung bình còn lên hạng.

## Bảng cho Kiệt đọc

Run 7, 14, 21, 28 của mỗi chuỗi, chọn trước khi đo: [results/tables.md](results/tables.md). Số đầy đủ: [results/summary.json](results/summary.json).

Chỗ khác bảng cũ đáng xem: ở run 14, "Fed họp lãi suất" có 236 bài (`v0924-prod`) và 370 bài (`overhaul3-prod`), nhưng xuống hạng 6 vì điểm tương tác chỉ 0,23–0,24. "Hà Nội đào vỉa hè" có 38–40 bài thì từ hạng 16–18 lên hạng 8–10.

## Đã giữ lại gì

Hai lỗi của `latest_metrics` tìm ra khi viết plan được sửa, vì sai bất kể xếp hạng thế nào:

- Run cũ chạy lại thấy số tương tác của tương lai. Giờ chỉ lấy số đọc trước hoặc đúng mốc của run.
- Lần đọc cuối thiếu lượt thích làm mất lượt thích đã đọc được trước đó. Giờ từng loại số lấy lần đọc gần nhất có giá trị.

Các số này hiện trên trang topic. Với bảng xếp hạng, chúng chỉ phân định khi hai topic bằng số bài, như trước.

## Giới hạn

- Một tuần dữ liệu (08–14/12/2026); hai chuỗi dùng cùng bộ bài nên không phải hai lần kiểm độc lập.
- Không phải bài nào cũng có số đọc trước mốc của run: Facebook 90%, YouTube 88%, TikTok 83%, Threads 72%. Báo chí không có số nào.
- Bảng cũ ở đây bỏ mức phân định "lần cuối có bài", và không lọc Drama hay rủi ro cao như trang public.
- Phần "vì sao trượt" viết sau khi có kết quả, chỉ để giải thích.

## Nếu muốn thử tiếp

Phải là thử nghiệm mới: công thức mới, tiêu chí viết trước, và **tuần dữ liệu khác**, vì tuần này đã xem kết quả. Bản cài đặt đầy đủ (processor, server, test) nằm ở commit `db4021f`; hàm Go của commit đó khớp bản Python ở đây trên 56/56 run.

## Chạy lại

```bash
cd experiments/trend-ranking
python3 bundle.py export_activity.py | docker exec -i overhaul-processor-1 python - > /tmp/activity.json
python3 compare.py /tmp/activity.json
python3 -m unittest
```

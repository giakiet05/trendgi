# Xếp hạng trend có tính tương tác

> 27/12/2026. Cách đo và tiêu chí ở [README.md](README.md), commit trước khi tính ra bảng nào. Không gọi LLM, không chạy backtest, chỉ đọc Mongo lab.

**Tóm tắt.** Thử hai công thức. Công thức thứ hai (bài 24 giờ, tương tác, tổng bài) ổn định và **đang dùng**, xem [phần cuối](#công-thức-thứ-hai-đang-dùng). Phần ngay dưới là công thức thứ nhất, **không đạt**.

## Công thức thứ nhất: không đạt

Công thức độ mới 50%, tương tác 25%, độ phủ 25% trượt tiêu chí 2: bỏ đi **một** bài nhiều tương tác nhất thì khoảng 6% số lượt đổi quá 2 hạng. Không chỉnh trọng số để cứu.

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

## Công thức thứ hai: đang dùng

`điểm = 100 × (0,50 × P(bài 24h) + 0,25 × P(tương tác) + 0,25 × P(tổng bài))`, với `P(x) = log(1 + x) / log(1 + giá trị lớn nhất)`. Quyết định ở [ADR-0058](../../docs/adr/0058-three-part-trend-ranking.md).

| | `v0924-prod` | `overhaul3-prod` |
|---|---:|---:|
| Bỏ bài nhiều tương tác nhất, nhảy quá 2 hạng | **3/700** (bảng cũ 1, công thức thứ nhất 46) | **2/729** (bảng cũ 5, công thức thứ nhất 43) |
| Tên mới trong top 10 mỗi run | 2,07 (bảng cũ 1,89) | 2,78 (bảng cũ 2,37) |
| Trend đang hạ nhiệt trong top 10 | 37% (bảng cũ 31%) | 36% (bảng cũ 27%) |
| Trúng 10 topic nhiều bài nhất của 24 giờ sau | 6,8/10 (chỉ bài 24h: 7,2) | 5,9/10 (chỉ bài 24h: 6,7) |
| Top 10 giữ lại khi đổi sang 40/30/30 | 9,2/10 | 9,1/10 |
| Top 10 giữ lại khi đổi sang 60/20/20 | 9,2/10 | 9,3/10 |

- **Được:** một bài khó kéo cả topic, và đổi trọng số một chút không làm bảng khác đi nhiều.
- **Mất:** đoán ngày mai kém hơn chỉ dùng số bài 24 giờ, và nhiều trend đang hạ nhiệt hơn trong top 10. Đây là chủ ý: trend cũ còn to thì vẫn nằm trên.
- **Đây không phải phép kiểm độc lập.** Công thức do Kiệt chọn sau khi xem kết quả lần đầu, đo trên cùng tuần dữ liệu, không có ngưỡng đạt viết trước. `v0924-prod` đo trước khi code, `overhaul3-prod` đo sau khi code.
- **Theo ngưỡng "không trường hợp nào" của lần đầu thì vẫn chưa đạt**, nhưng bảng cũ cũng không đạt.
- **Chưa có người chấm** thứ hạng nào hợp lý hơn.

Số đầy đủ: [v0924-prod](results/three-parts-v0924-prod.json), [overhaul3-prod](results/three-parts-overhaul3-prod.json).

## Chạy lại

```bash
cd experiments/trend-ranking
python3 bundle.py export_activity.py | docker exec -i overhaul-processor-1 python - > /tmp/activity.json
python3 compare.py /tmp/activity.json
python3 -m unittest

for s in v0924-prod overhaul3-prod; do
  docker exec -i overhaul-processor-1 python - $s < export_totals.py > /tmp/totals-$s.json
  python3 three_parts.py /tmp/activity.json /tmp/totals-$s.json $s
done
```

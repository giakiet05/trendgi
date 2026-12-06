# Trần tỷ lệ nguồn ở SELECT_DOCUMENTS (Option B, ADR-0045)

Ngày 05/12/2026. Chỉ chạy lab trên `lab-mongo` (database `lab`), không gọi encoder, không gọi LLM, không đụng homeserver.

## Câu hỏi

Trên prod, news chiếm 59% document đầu vào clustering (run 14:00 VN 05/12: news 8.623, youtube 3.185, facebook 1.876, threads 762, tiktok 148). Nếu giới hạn mỗi nguồn tối đa một tỷ lệ của run (`source_max_share`) và bỏ phần dư bằng hash ổn định theo item, việc gom cụm trên bộ 66k có tốt hơn không?

## Cách làm

- **Code**: `processing/source_balance.py`. Các nguồn lớn nhất bị hạ về cùng một mức trần (water-filling) để không nguồn nào vượt `max_share` của tổng sau khi cắt. Item bị bỏ được chọn theo `sha256(seed:content_item_id)`, nên item đã giữ ở một run vẫn được giữ ở các run sau. Áp ở cả recipe mặc định và recipe compose của `SELECT_DOCUMENTS`. Counter `documents_capped_<source>`.
- **Lab**: `run.sh` replay SELECT_DOCUMENTS..MATCH_TOPICS của series `bt-66k-v09-prompt-v7-v5` (valley_carve; 50 run, 22/10 23:00 → 04/11 05:00 UTC), sau đó EVALUATE_TRENDS không LLM, rồi chấm bằng `trend-labels-20261127` trên 42 tiêu chí (không đo phát hiện).
- **Lượt chạy**: baseline và trần 35% với seed 42 và 43, trần 45% với seed 42. Lượt 45% đầu tiên (`sc-cap45`) chết ở run 16 do lỗi DNS `lab-mongo`, nên chạy lại thành `sc-cap45b`.

## Tỷ lệ nguồn trong bộ 66k

Run cuối của baseline: news 9.336 (44%), threads 5.056 (24%), tiktok 4.021 (19%), youtube 2.732 (13%). Bộ 66k không có Facebook, và news lệch ít hơn prod (44% so với 59%).

## Kết quả

| Lượt | Trần | Seed | Document bị cắt (50 run) | % kỳ vọng đạt | Nhãn đạt đủ | ARI |
|---|---|---|---|---|---|---|
| `sc-base` | không | 42 | 0 | 83,33 | 9/14 | 0,8929 |
| `sc-base-s43` | không | 43 | 0 | 83,33 | 9/14 | 0,8920 |
| `sc-cap35` | 35% | 42 | news 45.611, threads 18.555 (50/50 run) | **78,57** | 8/14 | 0,8883 |
| `sc-cap35-s43` | 35% | 43 | news 45.611, threads 18.555 (50/50 run) | **76,19** | 9/14 | 0,8811 |
| `sc-cap45b` | 45% | 42 | news 643 (3/50 run) | 88,10 | 9/14 | 0,8924 |

Theo nhãn (coverage / purity / số mảnh, số tiêu chí đạt):

| Nhãn | base 42 | base 43 | cap35 42 | cap35 43 | cap45 42 |
|---|---|---|---|---|---|
| laos_na_visit | 0,73 / 0,57 / 2, 2/3 | 0,73 / 0,58 / 2, 2/3 | 0,52 / 0,59 / 3, **0/3** | 0,48 / 0,54 / 3, **0/3** | 0,73 / 0,58 / 2, 2/3 |
| ecco | 0,86 / 0,71 / 1, 3/3 | 0,87 / 0,72 / 1, 3/3 | 0,56 / 0,66 / 1, **2/3** | 0,82 / 0,69 / 1, 3/3 | 0,86 / 0,72 / 1, 3/3 |
| iphone_duo | 0,97 / 0,73 / 1, 3/3 | 0,97 / 0,74 / 1, 3/3 | 0,91 / 0,74 / 1, 3/3 | 0,90 / 0,75 / 1, 3/3 | 0,97 / 0,73 / 1, 3/3 |
| binance_hack | 0,78 / 0,92 / 2, 2/3 | 0,55 / 0,14 / 2, 0/3 | 0,63 / 0,92 / 2, 2/3 | 0,52 / 0,92 / 2, 1/3 | 0,78 / 0,92 / 2, 2/3 |
| us_midterms | 0,35 / 0,68 / 3, 0/3 | 0,64 / 0,60 / 2, 2/3 | 0,43 / 0,05 / 2, 1/3 | 0,53 / 0,05 / 3, 0/3 | 0,63 / 0,56 / 2, 2/3 |
| shark_binh_trial | 0,85 / 0,26 / 1, 2/3 | 0,81 / 0,27 / 1, 2/3 | 0,89 / 0,33 / 1, 2/3 | 0,93 / 0,29 / 1, 2/3 | 0,85 / 0,26 / 1, 2/3 |

Các nhãn còn lại gần như không đổi giữa các lượt.

## Đọc kết quả

1. **Trần 35% làm tệ hơn ở cả hai seed**: % kỳ vọng đạt giảm 4,8 và 7,1 điểm, ARI giảm 0,004–0,011. Thiệt hại lặp lại ở cả hai seed tại các sự kiện nhỏ chủ yếu có bài từ báo. `laos_na_visit` rơi về 0/3 ở cả hai seed, coverage của `iphone_duo` giảm khoảng 0,06. Khi cắt news, các sự kiện này mất đúng phần bài giúp chúng đủ dày để thành cụm. `shark_binh_trial` có purity nhích lên 0,03–0,07 nhưng không đủ để đạt thêm tiêu chí nào.
2. **Trần 45% không nói lên được điều gì**: chỉ cắt 643 bài ở 3/50 run. Mức +4,8 điểm hoàn toàn đến từ `us_midterms` (0/3 → 2/3). Hai baseline seed 42 và 43, vốn **không cắt gì**, cũng tự đổi `us_midterms` 0/3 ↔ 2/3 và `binance_hack` 2/3 ↔ 0/3. Đây là biên nhiễu của lab (±2 tiêu chí), không phải tác dụng của trần.
3. **Bộ 66k không mô phỏng được prod**: bộ này có news 44%, không có Facebook. Muốn trần chạm được dữ liệu thì phải hạ xuống dưới 44%, và ở mức đó (35%) trần cắt luôn cả threads.

## Kết luận

**Bật trần 50% trên prod** (quyết định của Kiệt ngày 05/12/2026). Luật chọn của plan v0.8 3.3 (tăng ít nhất 5 điểm, không nhãn nào tụt) không áp được cho thay đổi này:

- Bộ nhãn 66k được gán trên dữ liệu vốn nghiêng về news, và các sự kiện nhỏ như ECCO, Lào chủ yếu được nhận ra qua bài báo. Cắt news thì điểm giảm là đương nhiên. Điểm này đo độ khớp với bộ nhãn lệch news, không đo được bias nguồn.
- Mục tiêu khi chạy live là trend phản ánh nhiều nguồn, không để một nền tảng chiếm đa số đầu vào clustering.

Cái giá đã biết: sự kiện chỉ có trên báo bị mất bớt bằng chứng và volume. Ca nhỏ như ECCO có thể không lên được trend (lab: `laos_na_visit` 0/3 với trần 35%). Trần 50% nhẹ hơn trần 35% đã đo. Trên prod ngày 05/12 (news 8.623, các nguồn khác 5.971), trần 50% cắt khoảng 2,6k bài news (31%), trần 35% sẽ cắt khoảng 5,4k.

Trần không thêm bài mạng xã hội. Muốn đa dạng nguồn thật thì vẫn phải nhờ scraper cào được nhiều hơn: sửa captcha TikTok, nâng limit Facebook. Trần chỉnh được trên form Processing config, đặt `1` là tắt.

Theo dõi sau khi bật: so thành phần nguồn của các trend trước và sau, và xem các trend thuần news có biến mất không. Sau vài ngày mới tính đến việc hạ xuống 45%.

## Tái lập

```bash
experiments/source-share-cap/run.sh sc-base=none sc-cap35=0.35
experiments/source-share-cap/run.sh --skip-snapshot sc-cap45b=0.45
SEEDS=43 experiments/source-share-cap/run.sh --skip-snapshot sc-base-s43=none sc-cap35-s43=0.35
```

Report JSON: [results/](results/).

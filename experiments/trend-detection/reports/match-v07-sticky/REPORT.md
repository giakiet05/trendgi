# Lab v0.7 T5: giữ cố định thành viên topic và merge guard

> 25/11/2026. Plan: docs/v0.7.0-plan.md (local reference: `docs/plans/v0.7.0-plan.md`) mục 3.9. Ca gốc: [docs/investigations/2026-11-25-ecco-laos-trend.md](../../../../docs/investigations/2026-11-25-ecco-laos-trend.md).
> Lệnh: `experiments/lab/lab.sh rematch --name match-v07-sticky --pipeline-series bt-66k-v07r3 --thresholds "" --min-overlaps 0.2 --join-overlaps none,0.5 --join-cos none,0.5 --sticky 0.2,0.3,0.5 --sticky-outliers yes,no --guards 10:0.1,20:0.2,30:0.3`
> Phát lại trên các cụm đã lưu của series `bt-66k-v07r3` (59 run, 66k bài). Không gọi LLM; scope của topic mượn từ topic gốc theo từng bài (`borrowed_scopes`). Không ghi gì vào MongoDB.

## Câu hỏi

Mỗi run gom cụm lại toàn bộ cửa sổ 7 ngày, nên bài cũ có thể đổi topic. Có nên giữ cố định thành viên cũ của topic không (hướng C), và nếu giữ thì giữ đến đâu?

## Các cấu hình

| Cấu hình | Ý nghĩa |
|---|---|
| `shared_items:min_overlap=0.2,join=0.5,join_cos=0.5` | **Deploy hiện tại (A)**. Phát lại ra đúng 70 topic như pipeline, nên bản phát lại đáng tin. |
| `sticky:join=x` | **C thô:** một bài đã vào topic thì không bao giờ đổi topic. Bài chưa có topic vào topic chiếm ≥ x phần cụm của nó, không thì tạo topic mới. `clustered_only` là không tính bài lúc bị HDBSCAN đánh outlier. |
| `guard:items=n,share=s` | **A + merge guard:** giữ nguyên matcher deploy. Riêng cụm nào chứa ≥ n bài và ≥ s phần cụm của **từ hai topic đang sống trở lên** thì bài cũ trả về topic cũ, chỉ bài còn lại theo topic mà matcher chọn. |

## Kết quả

| Cấu hình | Topic | Topic sống 1 run | Topic/run (trung vị) | Trôi (cos trung vị) | Cụm bị can thiệp | Đổi topic chính | Topic được phát hiện (không khớp sự kiện) |
|---|---|---|---|---|---|---|---|
| A deploy | 70 | 9 | 24 | 0,954 | – | 10 | 14 (7) |
| sticky 0,2 | **15** | 0 | 14 | 0,903 | 1.357 cụm tranh chấp | 2 | **5** (0) |
| sticky 0,3 | 15 | 0 | 14 | 0,903 | 1.357 | 2 | 5 (0) |
| sticky 0,5 | **601** | 26 | **174** | 0,963 | 1.406 | 13 | **155** (49) |
| guard 10 / 0,1 | 75 | 14 | 27 | 0,936 | 358 | 5 | 14 (7) |
| guard 20 / 0,2 | 73 | 14 | 25 | 0,939 | 131 | 9 | 14 (7) |
| **guard 30 / 0,3** | **69** | 10 | 24 | 0,945 | **35** | 9 | **14 (7)** |

Sự kiện mẫu (topic chính, độ thuần trung vị, độ trễ phát hiện):

| Sự kiện | A deploy | sticky 0,2 | guard 30 / 0,3 |
|---|---|---|---|
| organ_donation | 1 topic, 0,855, 18 h | 1, **0,531**, 18 h | 1, 0,855, 18 h |
| iphone_duo | 1, 0,633, 42 h | 1, 0,61, 48 h | 1, 0,633, 42 h |
| bigbang | 5, 0,908, 6 h | 1, **0,558**, 6 h | 4, 0,908, 6 h |
| california_fitness | 1, 0,365, – | 0, 0,064, – | 1, 0,365, – |
| halloween | 1, 0,848, 6 h | 1, 0,886, 6 h | 1, 0,848, 6 h |
| olympia | 1, 0,66, 0 h | 1, **0,2**, 6 h | 1, 0,66, 0 h |

**Gộp topic là chuyện thường:** với cấu hình deploy có 69 cụm chứa ≥ 20 bài và ≥ 20% cụm của từ hai topic run trước trở lên, trên 59 run (`merges.csv`). Ca ECCO/Lào chỉ là một trong số đó.

**Ca ECCO/Lào ở run cuối (04/11 05h):**

| | A deploy | guard 20 / 0,2 |
|---|---|---|
| 182 bài của topic Lào (run trước) | 178 bài sang topic Lao động | 178 bài **ở lại topic Lào** |
| Topic Lao động | 487 bài, trong đó 178 bài Lào | 309 bài, **0 bài Lào** |

## Kết luận

1. **C thô (sticky) không dùng được, hỏng theo cả hai chiều:**
   - Ngưỡng 0,2–0,3: bộ topic bị đóng băng theo run đầu (15 topic, chỉ 1 topic sinh sau). Sự kiện mới bị nuốt vào topic chung chung: độ thuần BIGBANG 0,908 → 0,558, Olympia 0,66 → 0,2, số topic được phát hiện 14 → 5.
   - Ngưỡng 0,5: bài mới của chủ đề cũ không đủ đa số nên mỗi run lại đẻ topic mới, và topic không bao giờ chết. Ra 601 topic, 174 topic mỗi run, 155 topic được phát hiện.
   - Lý do: cả cụm bỏ phiếu ở mọi run, mà cụm HDBSCAN thì rộng và xáo trộn liên tục. Bài cũ đã gắn chết vào topic run đầu sẽ kéo bài mới theo.
2. **Merge guard sửa đúng chỗ cần sửa mà không làm hỏng gì khác:**
   - Số topic 70 → 69–73.
   - Mọi chỉ số sự kiện và phát hiện y hệt deploy: 14 topic được phát hiện, cùng độ trễ, cùng độ thuần.
   - Ca ECCO/Lào được xử lý: topic Lào không chết, topic Lao động không bị phình.
   - Ngưỡng **30 bài / 0,3** can thiệp ít nhất (35 cụm), ra 69 topic, và vẫn bắt được ca ECCO/Lào (178 bài = 0,37 cụm).
3. **Hạn chế còn lại:**
   - Bài *mới* trong cụm gộp vẫn đi theo topic mà matcher chọn. Ví dụ tin Lào mới ở run gộp sẽ vào topic Lao động. Muốn chia đúng thì phải gán bài mới theo vector (topic gộp nào gần hơn), mà dữ liệu cụm đã lưu không có vector từng bài.
   - Khi HDBSCAN gộp hai topic nhiều run liền, guard phải tách lại ở mỗi run: đo được 120 cụm gộp ở guard 20 / 0,2, so với 69 ở deploy, vì topic nhỏ không còn chết.
   - Không chạy lại LLM, nên tên và scope của topic sau khi tách chưa được kiểm.

## Đề xuất

- Không đổi sang C thô.
- Nếu đưa vào pipeline thì làm **merge guard trong MATCH_TOPICS**: ngưỡng 30 bài / 0,3, bật bằng tham số snapshot theo run như join. Bước sau: gán bài mới trong cụm gộp theo vector, và chạy lại backtest có LLM để kiểm tên, scope và trend.

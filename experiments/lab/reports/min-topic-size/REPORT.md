# Ngưỡng kích thước topic tối thiểu của valley_carve (plan v0.9.7 3.7)

Ngày 06/12/2026. Branch `claude/v097-clustering-config-b39cda`. Không gọi LLM, không đụng DB, stack hay homeserver.

## Kết luận

- **Ngưỡng 30:** gần như không mất gì. Trên bộ `flat`, % kỳ vọng giảm 1,8 điểm, chỉ do nhãn `laos_na_visit` hụt coverage. Trên bộ `full`, giảm 0,6 điểm, ECCO mở trend trễ 6 giờ (05:00 → 11:00 ngày 03/11). Không trend có nhãn nào bị mất. Số cụm mỗi run giảm 11–15%, các cụm bị bỏ đều dưới 30 bài.
- **Ngưỡng 40:** bắt đầu mất sự kiện nhỏ. Trên `flat`, trend riêng của ECCO (22 bài khi mở, purity 0,9) biến mất ở cả 3 seed. Binance mở trễ 6 giờ, Olympia trễ gần 7 ngày.
- **Ngưỡng 50:** mất 5,5 điểm (`full`) và 9,1 điểm (`flat`). Coverage của ECCO trên `flat` rơi từ 0,95 xuống 0,05. Coverage của A2 prison escape giảm từ 0,83–0,85 xuống 0,52–0,56. Trên `full`, mất trend Halloween ở cả 3 seed. Đổi lại, số trend bị đánh dấu dương tính giả trên `full` giảm từ 20 xuống 15.
- **Khuyến nghị:** nếu muốn có ngưỡng sàn thì chọn **30**. Ngưỡng 50 đi ngược mục tiêu của ADR-0042 (giữ sự kiện nhỏ). Kiệt chốt ở bước 3.9.

## Cách chạy

- **Bộ dữ liệu:** dùng cache của [topic-trend-research](../topic-trend-research/REPORT.md) trên bộ ground truth 66k, 59 run (20/10 17:00 → 04/11 05:00 UTC). Có hai bộ:
  - `full`: 34.131 document.
  - `flat`: 24.670 document, mỗi ngày giảm mẫu về cùng một khối lượng.
- **Nhãn:** `trend-labels-20261127` (14 nhãn, 55 tiêu chí).
- **Clustering:** giống hệt đường production của ADR-0048: đồ thị SNN lai đã cache → `valley_carve_cluster` → `merge_repeated_story_fragments` → `drop_small_clusters(min_topic_size)`. Mọi tham số khác giữ mặc định của `ValleyCarveParameters`.
- **Matching và trend:** dùng simulator SmartMatch/trend offline cố định của topic-trend-research. `min_topic_share` 0,25, join 0,5/0,55/0,30, guard 30/0,3, bỏ remnant dưới 15. Simulator không có bước LLM, nên không chặn được topic GENERAL/NOISE. Vì vậy "dương tính giả" ở đây là trend có đa số bài không gán nhãn, không phải số trend sai trên prod.
- **Seed và ngưỡng:** 3 seed (42, 43, 44), 4 ngưỡng (18, 30, 40, 50). Label carve chỉ tính một lần cho mỗi cặp corpus và seed, sau đó áp từng ngưỡng lên cùng bộ label đó.
- **Đối chứng:** ngưỡng 18 trên `full`, seed 42 khớp đúng kết quả [subtrend-dedup](../topic-trend-research/SUBTREND-DEDUP.md): 78,18%, ARI 0,8824, 35 trend, 18 dương tính giả.

## Số đo (trung bình 3 seed)

### Bộ `full`

| min_topic_size | % kỳ vọng | Nhãn đạt đủ | ARI | NMI | Trend | Dương tính giả | Cụm/run | Bài trong cụm/run |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 18 | 78,18 | 6,00 | 0,8837 | 0,8551 | 37,0 | 20,0 | 38,6 | 7.394 |
| 30 | 77,58 | 6,00 | 0,8784 | 0,8499 | 36,3 | 19,3 | 33,0 | 7.264 |
| 40 | 75,76 | 6,00 | 0,8698 | 0,8427 | 33,0 | 16,0 | 28,7 | 7.117 |
| 50 | 72,73 | 6,00 | 0,8658 | 0,8368 | 31,0 | 15,0 | 26,1 | 7.003 |

### Bộ `flat`

| min_topic_size | % kỳ vọng | Nhãn đạt đủ | ARI | NMI | Trend | Dương tính giả | Cụm/run | Bài trong cụm/run | Nhãn nhỏ đạt purity |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 18 | 84,24 | 7,33 | 0,8782 | 0,8560 | 17,0 | 2,67 | 30,9 | 5.861 | 6,0/7 |
| 30 | 82,43 | 6,33 | 0,8710 | 0,8485 | 17,0 | 2,67 | 27,5 | 5.783 | 6,0/7 |
| 40 | 80,61 | 6,00 | 0,8631 | 0,8429 | 16,0 | 2,67 | 24,1 | 5.666 | 6,0/7 |
| 50 | 75,15 | 6,00 | 0,8580 | 0,8355 | 15,7 | 2,33 | 22,2 | 5.579 | 5,0/7 |

### Phân bố cỡ cụm (tổng cụm qua 59 run, trung bình 3 seed)

| min_topic_size | `full` <30 | 30–49 | 50–99 | ≥100 | `flat` <30 | 30–49 | 50–99 | ≥100 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 18 | 331 | 407 | 479 | 1.060 | 197 | 320 | 416 | 890 |
| 30 | 0 | 407 | 479 | 1.060 | 0 | 320 | 416 | 890 |
| 40 | 0 | 154 | 479 | 1.060 | 0 | 116 | 416 | 890 |
| 50 | 0 | 0 | 479 | 1.060 | 0 | 0 | 416 | 890 |

Ngưỡng chỉ xóa cụm dưới nó. Cụm lớn hơn giữ nguyên, vì gate chạy sau carve.

### Sự kiện nhỏ theo ngưỡng

Mỗi ô ghi giờ mở trend (UTC, giống nhau ở cả 3 seed) và coverage trung bình. Dấu `*` đánh dấu chỗ khác với ngưỡng 18.

| Bộ | Nhãn | 18 | 30 | 40 | 50 |
|---|---|---|---|---|---|
| full | ecco | 03/11 05:00, 0,94 | *03/11 11:00, 0,83 | *03/11 11:00, 0,83 | *03/11 11:00, 0,83 |
| full | binance_hack | 30/10 05:00, 0,79 | 30/10 05:00, 0,79 | *30/10 11:00, 0,78 | *30/10 11:00, 0,78 |
| full | a2_prison_escape | 03/11 05:00, 0,83 | 03/11 05:00, *0,78 | 03/11 05:00, *0,75 | 03/11 05:00, *0,56 |
| full | laos_na_visit | 02/11 17:00, 0,71 | 02/11 17:00, *0,67 | 02/11 17:00, *0,67 | 02/11 17:00, *0,57 |
| full | olympia | 25/10 11:00, 0,93 | 25/10 11:00, 0,93 | *01/11 05:00, 0,93 | *01/11 05:00, 0,92 |
| flat | ecco | 02/11 17:00, 0,95 | 02/11 17:00, *0,84 | 02/11 17:00, *0,66 | 02/11 17:00, *0,05 |
| flat | binance_hack | 30/10 05:00, 0,82 | 30/10 05:00, 0,82 | *30/10 11:00, 0,81 | *30/10 17:00, 0,79 |
| flat | a2_prison_escape | 03/11 05:00, 0,85 | 03/11 05:00, *0,79 | 03/11 05:00, *0,76 | 03/11 05:00, *0,52 |
| flat | laos_na_visit | 03/11 11:00, 0,67 | *03/11 17:00, 0,57 | *03/11 17:00, 0,57 | *03/11 17:00, 0,51 |
| flat | olympia | 25/10 11:00, 0,93 | 25/10 11:00, 0,93 | *01/11 05:00, 0,93 | *01/11 05:00, 0,92 |

Trên `flat`, mốc mở của ECCO (02/11 17:00) đến từ một trend noise 84 bài có chứa bài ECCO. Trend riêng của ECCO, có purity 0,9 và mở lúc 03/11 05:00 với 22 bài, mất ở ngưỡng 40 và 50. Ở ngưỡng 30 nó vẫn mở: cụm gốc phải có từ 30 bài trở lên mới qua cổng, và topic chỉ còn 22 bài sau bước MATCH_TOPICS.

### Trend mất so với ngưỡng 18

Ghép theo cặp (nhãn được theo dõi, nhãn chiếm đa số). Cột số đếm tổng số lần mất qua 3 seed. Cỡ topic là số bài của topic tại run mở trend.

| Bộ | Ngưỡng | Trend | Số lần mất | Cỡ topic khi mở |
|---|---:|---|---:|---|
| full | 30 | noise | 2 | 912, 735 |
| full | 40 | noise | 12 | 271–912 |
| full | 50 | noise | 15 | 224–912 |
| full | 50 | halloween | 3 | 318 ×3 |
| flat | 40 | ecco | 3 | 22 ×3 |
| flat | 40 | noise | 1 | 195 |
| flat | 50 | ecco | 3 | 22 ×3 |
| flat | 50 | noise | 1 | 195 |

Các trend noise bị mất là topic lớn (224–912 bài). Ngưỡng không xóa chúng trực tiếp. Chúng mất vì bỏ cụm nhỏ làm thay đổi cách MATCH_TOPICS nối topic qua các run, kéo theo chuỗi share mà detection dùng. Halloween mất ở ngưỡng 50 theo cùng cơ chế gián tiếp đó.

## Giới hạn

- Simulator không có LLM, nên không có cổng GENERAL/NOISE. Trên prod, phần lớn trend noise ở bộ `full` đã bị chặn bởi `general_scope=block`. Mức giảm dương tính giả khi tăng ngưỡng vì vậy là cận trên.
- Bộ 66k là đợt crawl lấy ground truth ngày 03–04/11, không phản ánh khối lượng live. Cửa sổ cluster live là 168 giờ. Phân bố cỡ cụm trên prod có thể khác.
- Số đo này cùng chiều với backtest 3 ngày `bt-3d-v091-namelock-events`: ở đó ngưỡng 50 bỏ 2/13 trend thật (VGC 25 bài, concert HIEUTHUHAI 26 bài).

## Tệp

- [run_min_topic_size.py](run_min_topic_size.py): replay. [summarize.py](summarize.py): sinh bảng. [results.json](results.json): số liệu từng series. [summary.md](summary.md): bảng thô.
- Lệnh chạy (từ gốc worktree, `EXP` là thư mục `.cache` của worktree `exp-topic-trend`, mount read-only):

```bash
docker run --rm --network none --cpus=4 --memory=3g --memory-swap=3g --entrypoint python3 \
  -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/src:/contracts:/scripts:/gt -e OPENBLAS_NUM_THREADS=4 \
  -v "$PWD/apps/processor/src:/src:ro" -v "$PWD/packages/contracts/src:/contracts:ro" \
  -v "$PWD/experiments/lab/reports/topic-trend-research/scripts:/scripts:ro" -v "$EXP:/cache:ro" \
  -v "$PWD/experiments/ground-truth:/gt:ro" -v "$PWD/experiments/lab/reports/min-topic-size:/run" \
  v097-proc-processor-test /run/run_min_topic_size.py --gates 18 30 40 50 --out /run/results.json
```

Thời gian chạy khoảng 21 phút cho 24 series, giới hạn 4 CPU và 3 GiB.

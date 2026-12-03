# Mục tiêu nghiên cứu: Tách sự kiện nhỏ mà không làm vỡ topic lớn

> Chốt ngày 02/12/2026 trên branch `exp/topic-trend-research` (rẽ từ `dev` `5b14e0f`).
> Tiền đề: [ecco-small-events/HANDOFF.md](../ecco-small-events/HANDOFF.md), [ecco-small-events/REPORT.md](../ecco-small-events/REPORT.md), [daily-hdbscan/REPORT.md](../daily-hdbscan/REPORT.md).

## Câu hỏi cốt lõi

**Làm sao để processing pipeline vừa tách được cụm/sự kiện nhỏ (purity cao, không bị topic thùng chứa nuốt), vừa giữ nguyên vẹn cụm to không bị nát, đồng thời giữ danh tính ổn định qua các run để mở trend đúng lúc và ít báo nhầm?**

Lưu ý: dữ liệu `flat-mcs50` đã chứng minh chỉ gom ra được cụm nhỏ ở tầng HDBSCAN là **chưa đủ** — bước `MATCH` và kiến trúc định danh 1 tầng lập tức nhập ngược nó vào topic thùng chứa, hoặc làm nó cướp ID / đổi ID mỗi run. Vì vậy bài toán phủ trọn chuỗi `REDUCE → CLUSTER → MATCH → EVALUATE_TRENDS`.

## 1. Mốc chuẩn để so sánh (Baseline)

Mọi thử nghiệm đánh giá trong giai đoạn nghiên cứu chạy **không LLM**, trên **khối lượng phẳng** (bài nền chặn 900/ngày bằng `flat_volume.py`, giữ mọi bài trend), đủ **59 run** (`20/10 17:00 → 04/11 05:00 UTC`), **3 seed** (`42 / 43 / 44`), chấm đủ **55 tiêu chí** của bộ nhãn `trend-labels-20261127` (14 nhãn):

| Mốc | % kỳ vọng đạt (55) | Nhãn đạt đủ (14) | ARI | Dương tính giả (no-LLM) | 7 nhãn nhỏ-vừa đạt purity (40–399 bài) |
|---|---:|---:|---:|---:|---:|
| **`flat-mcs100` (mốc chính)** | **70,91%** (39/55) | 3–4 / 14 | 0,67–0,75 (TB 0,706) | 3–5 (TB 3,7) | **0 / 7** |
| `flat-mcs50` (tạm deploy) | 74,55% (40–42/55) | 3–5 / 14 | 0,63–0,70 (TB 0,672) | 5–7 (TB 6,0) | **0 / 7** |

Bối cảnh 14 nhãn:
- **7 nhãn lớn (≥ 640 bài):** `bigbang` (3.754), `organ_donation` (3.184), `olympia` (1.336), `iphone_duo` (1.185), `halloween` (1.100), `france_unrest` (1.035), `california_fitness` (641) — hiện đa số đạt purity 0,65–0,94 và coverage 0,74–0,95.
- **7 nhãn nhỏ-vừa (40–399 bài):** `quan_nha_haha` (399), `shark_binh_trial` (222), `us_midterms` (185), `binance_hack` (156), `a2_prison_escape` (155), `laos_na_visit` (64), `ecco` (40) — hiện **0/7 đạt purity** (chỉ đạt 0,02–0,42) do bị topic thùng chứa nuốt.

Mốc xác nhận cuối cùng (chỉ chạy 1 lần khi có phương án thắng ở lab và Kiệt duyệt chi phí token LLM): **`bt-66k-v08-episode`** (69,09%, 6/14 `all_met`, ARI 0,866, 1/12 dương tính giả).

## 2. Tiêu chí ĐẠT — Tầng tổng thể (bắt buộc qua hết)

So trung bình 3 seed với mốc chính **`flat-mcs100`**:

1. **% kỳ vọng đạt (55 tiêu chí):** tăng ít nhất **+5 điểm %** (luật X = 5) → bắt buộc **≥ 76,0%**, mục tiêu đẹp **≥ 82%** (≥ 45/55).
2. **Số nhãn đạt đủ (`all_met`):** từ 3–4/14 lên **≥ 7/14** (mục tiêu đẹp **≥ 9/14**).
3. **Không làm vỡ/tụt cụm to (Non-regression):** toàn bộ 7 nhãn lớn không nhãn nào tụt từ đạt xuống trượt ở `coverage`, `purity`, hoặc `fragments`.
4. **Dương tính giả (no-LLM lab):** tăng tối đa **+2** so với `flat-mcs100` (luật Y = 2) → trung bình 3 seed **≤ 5,7**, không seed nào vượt quá 7.
5. **Độ ổn định phân hoạch:** ARI trung bình 3 seed **≥ 0,68** (không rơi quá 0,03 so với mốc 0,706).

## 3. Tiêu chí ĐẠT — Đánh thẳng vào Pain Point

6. **Ca ECCO (40 bài chắc chắn):**
   - Có đơn vị topic/sự kiện riêng, giữ danh tính ổn định qua các run (không cướp ID topic lao động, không đổi ID mỗi run, không bị nhập ngược): **coverage ≥ 0,60**, **purity ≥ 0,60**, **fragments ≤ 1** (tối đa 2 nếu liên tục).
   - Mở trend trước hoặc đúng **`03/11 11:00 UTC`** (≤ 22h từ bài đầu `02/11 12:44Z`; lý tưởng `03/11 05:00 UTC` tức ≤ 16h). Khi báo cáo ghi cả hai số: độ trễ theo `expectations.json` gốc (đang lệch onset sớm 20h) và độ trễ thật từ bài đầu tiên.
7. **Tổng quát hoá cho 7 nhãn nhỏ-vừa (không overfit mỗi ECCO):**
   - Ít nhất **4/7 nhãn** nhỏ-vừa đạt ngưỡng purity của `expectations.json` (≥ 0,6–0,7), thay vì 0/7 ở mốc hiện tại.
8. **Ca Learjet (không trend mồ côi / trùng câu chuyện):**
   - Mở đúng 1 trend cho sự kiện Learjet, không bị nuốt về 0 bài ở run kế tiếp khi sự kiện còn bài.

## 4. Ràng buộc vận hành & chi phí

9. **Homeserver (4 core, 7 GB RAM, trống ~2–3 GB):**
   - RAM đỉnh tầng `REDUCE → CLUSTER → MATCH` mỗi run **≤ 2,0 GB**.
   - Thời gian chạy tầng đó mỗi run **≤ 3 phút** ở tải 11–20k bài/cửa sổ.
10. **Chi phí LLM:**
    - Số đơn vị cần gọi LLM phân tích mỗi run **≤ 1,8×** mốc `flat-mcs100`, hoặc chỉ gọi LLM cho đơn vị có tín hiệu/đủ lớn để tổng token không tăng vượt trần.
11. **Xác nhận cuối (sau khi thắng lab, cần Kiệt duyệt token):**
    - Full series có LLM đạt vượt `bt-66k-v08-episode` và check tất định (plan v0.9 mục 3.4) xác nhận title trend ECCO có thực thể `"ECCO"`, không lan man sang chủ đề nền.

## 5. Kỷ luật thực nghiệm & Ngắt mạch

- **Sàng lọc nhanh được phép dùng 1 cửa sổ hoặc replay**, nhưng **chỉ công nhận thắng/thua trên chuỗi quyết định: khối lượng phẳng, 3 seed, đủ 59 run, có `EVALUATE_TRENDS` (55 tiêu chí)**.
- **Công bằng khi so kiến trúc 2 tầng:** giữ nguyên 100% luật chấm (`coverage`, `purity`, `fragments`, `delay`, `false_positives`), chỉ chấm trên "đơn vị phát hiện trend" tương ứng của từng phương án.
- **Ngắt mạch (Circuit Breaker):** một hướng thử tối đa 2 vòng chỉnh mà vẫn trượt tiêu chí 1–4 hoặc làm vỡ cụm to → dừng hướng đó, ghi kết quả âm tính vào `REPORT.md` và `experiments/LOG.md`, chuyển hướng khác.
- **An toàn môi trường:** luôn `flat_volume.py undo` sau khi chạy lab; không chạy 2 tiến trình cùng seed ghi chung `umap-cache`; không đụng homeserver khi chưa được duyệt.

# Bàn giao: sự kiện nhỏ bị gộp vào topic lớn (ca ECCO)

> Soạn 02/12/2026 để giao cho agent khác nghiên cứu tiếp. Đọc file này trước, rồi [REPORT.md](REPORT.md) (mục 1–8) khi cần số chi tiết.
> Người duyệt: Kiệt. Trả lời Kiệt bằng tiếng Việt, xưng mày-tao.

## 1. Bài toán

Giữ được trend lớn (BIGBANG khoảng 3.800 bài, hiến tạng khoảng 3.400 bài) mà **không mất trend nhỏ, ngắn** (ECCO giải thể: 44 bài, gần hết trong ngày 03/11; Learjet tương tự). Trend chỉ mở trên một topic. Nên chừng nào sự kiện nhỏ không có topic riêng, ổn định qua các run, thì nó không có trend riêng, và title/summary sẽ lan man theo topic thùng chứa ("lương thưởng Tết, việc làm").

## 2. Sự thật đã đo (đừng đo lại)

1. **ECCO chưa từng có topic riêng** ở mọi run của các series `bt-66k-v08-*`. Nó bị trộn ngay ở HDBSCAN vào cụm "lương thưởng Tết" 174–309 bài (purity 4–14%). Lý do cấu trúc: 44 bài nhỏ hơn `min_cluster_size` 100.
2. **Burst pass (ADR-0036) làm tệ hơn:** % kỳ vọng 69 → 57–62, trend lớn vỡ 2 mảnh. Nó coi mọi đợt bài mới dày là sự kiện riêng, kể cả diễn biến mới của câu chuyện lớn. Giữ `burst_mode = off`.
3. **Khối lượng corpus 66k tăng khoảng 12 lần** (450 → 5.700 bài/ngày, 13/10 → 03/11) do cách thu thập, không giống live. Backtest khối lượng phẳng (bài nền chặn 900/ngày, giữ mọi bài trend) giảm dương tính giả 10–11 xuống 3–5 ở cùng tham số. **Dùng khối lượng phẳng làm mốc chính.**
4. **`min_cluster_size` 50** (3 seed, chuỗi đầy đủ 59 run): % kỳ vọng +2,4 (corpus gốc) / +3,6 (khối lượng phẳng); dương tính giả +7–9 / +2–3; số cụm khoảng gấp đôi. Chưa qua luật X = 5, Y = 2. mcs 75, 60 còn thua mốc.
5. **Ở khối lượng phẳng, mcs 50 tách được ECCO ở tầng gom cụm** (cụm 33/64, 39/71), nhưng **MATCH** nhập lại vào topic lao động (split-join, ADR-0024).
6. **Đổi luật MATCH không cứu được** (đã thử 2 hướng, dừng theo luật ngắt mạch):
   - nới hoặc bỏ luật nhập: ECCO riêng mỗi run, nhưng cụm ECCO **nối tiếp ID của topic lao động** (20/173 bài chung), BIGBANG vỡ, ARI −0,15;
   - luật nối hai chiều (cụm phải giữ ≥ τ phần topic cũ): ECCO hết cướp ID nhưng **đổi ID mỗi run** rồi bị nhập lại; BIGBANG coverage tụt xuống 0,09–0,27.
7. **Kết luận lớn:** một tầng topic, nối theo bài chung, không phục vụ được cả chủ đề 3.800 bài lẫn sự kiện 40 bài. Đây là vấn đề kiến trúc, không phải ngưỡng.
8. Bỏ UMAP không dùng được: HDBSCAN trên 1024 chiều không ra cụm. Đổi UMAP 10/20/50 không đổi ECCO purity (0,08–0,12). ECCO gần "lương thưởng" là do nghĩa thật trong không gian embedding.

## 3. Quyết định tạm của Kiệt (02/12)

- Hệ thống giữ kiến trúc hiện tại. **Lần deploy tới đặt `min_cluster_size = 50`, `burst_mode = off` trên homeserver.** Sửa qua trang Processing config, vì config nằm trong Mongo `processing_config`, không phải env.
- Không đụng homeserver trước lúc deploy.

## 4. Việc giao: tìm hướng tốt nhất

Hai hướng còn lại, cần so có số:

- **A. Hai tầng topic:**
  - topic cha giữ như hiện tại;
  - thêm tầng **sự kiện con**: ví dụ gom cụm lại các bài mới (24–48 giờ) bên trong từng topic cha với ngưỡng nhỏ;
  - sự kiện con có ID riêng, chỉ nối với sự kiện con của cùng topic cha;
  - phát hiện trend trên sự kiện con.
  - Cần ADR (đụng ADR-0024, 0027, 0036), sửa MATCH, EVALUATE_TRENDS, schema topic/trend, dashboard.
- **B. Dồn vào evidence:**
  - giữ một tầng; trend mở trên topic cha;
  - dồn công vào chọn evidence của đợt bùng (`episode_evidence` đã có, PR #116/#117) và đặt tên theo đợt bùng.
  - Rẻ, nhưng không sửa được phát hiện chậm và topic thùng chứa.
- Có thể kết hợp: B trước cho production, A làm thí nghiệm.

**Làm theo thứ tự, đừng thử mò:**
1. Viết bản thiết kế ngắn: giả thuyết, phương án, **tiêu chí chấp nhận đặt trước** (luật X = 5 điểm, Y = 2 dương tính giả, không nhãn nào tụt; thêm "ECCO có topic/trend riêng mở trước 03/11 11:00 UTC"), chi phí. Kiệt duyệt rồi mới làm.
2. Một thí nghiệm quyết định trong lab: khối lượng phẳng, 3 seed, chuỗi đầy đủ, không LLM.
3. Ghi báo cáo (`experiments/lab/reports/<tên>/REPORT.md` + dòng trong `experiments/LOG.md`) **cho mọi lần chạy, kể cả âm tính**.

## 5. Công cụ và cách chạy

- **Lab** (`experiments/lab/lab.sh`, database `lab` trong container `lab-mongo`, local):
  - `lab.sh run --name <n> --base-run 01a21817-f552-7db3-99f0-161c339f87cf --seeds <s> --from 2026-10-20T17:00:00+00:00 --to 2026-11-04T05:00:00+00:00 --step-hours 6 --set compose_recipe=v3 [--set key=value]`;
  - phát hiện không LLM: `processor lab evaluate --runs-file ...`;
  - chấm có phát hiện: `evaluate_trends.py --trend-namespace <n>`.
  - Script gói sẵn: [scripts/run_mcs_full.sh](scripts/run_mcs_full.sh) (`NAME_PREFIX=flat-` cho khối lượng phẳng).
- **Khối lượng phẳng:** [scripts/flat_volume.py](scripts/flat_volume.py) `apply --cap 900` trước khi chạy, `undo` sau khi chạy (đánh và gỡ `flags.bot_author` trong DB `lab`). **Hiện lab đã được undo.** Nhớ undo, nếu không các lab khác chạy trên dữ liệu đã lấy mẫu.
- **Chạy lại MATCH không gom cụm lại:** [scripts/rematch_flat.py](scripts/rematch_flat.py), [scripts/two_sided.py](scripts/two_sided.py) và [scripts/rematch_two_sided.py](scripts/rematch_two_sided.py). Vài phút, chỉ đọc, chấm 42 tiêu chí (không phát hiện), **không so trực tiếp với 55 tiêu chí**.
- **Tra ECCO từng run:** [scripts/ecco_lab.py](scripts/ecco_lab.py) (lab) và [scripts/ecco_runs.py](scripts/ecco_runs.py) (DB deploy local, chỉ đọc).

## 6. Bẫy đã gặp

- **Kết luận từ 1 seed / chuỗi ngắn bị lạc quan** (mcs 50: +4,8 ở chuỗi ngắn, còn +2,4 khi đủ 3 seed). Luôn 3 seed, chuỗi đầy đủ.
- **Onset `ecco` trong `expectations.json` sai** (02/11 00:00 VN, trước bài đầu 20 giờ), nên "trễ ≤ 12 giờ" không thể đạt. Chưa sửa, chờ Kiệt duyệt. Tính độ trễ thật từ bài đầu tiên (02/11 12:44Z).
- Lab không LLM thì gate coherence/scope cho qua, nên dương tính giả cao hơn thật. Chỉ so tương đối giữa các cấu hình.
- Cache UMAP (`experiments/lab/runs/umap-cache`) ghi không nguyên tử. Chạy song song **theo seed**, không chạy hai chuỗi cùng seed cùng lúc. Máy 15 GB RAM, chỉ chạy được khoảng 3 tiến trình lab.
- Không đụng homeserver (kể cả đọc) khi Kiệt chưa cho. Mọi series 66k có gọi LLM (khoảng 2,6M input token) phải báo giá và chờ duyệt.
- `burst_pass` có luật "cụm cha < 50% bài mới". Ở mùa thưởng Tết, cụm cha của ECCO có 55–59% bài mới nên ECCO bị loại. Lý do lab v0.8 thất bại không phải MATCH như ADR-0036 ghi.

## 7. Liên quan

- Plan: docs/v0.9.0-plan.md (local reference: `docs/plans/v0.9.0-plan.md`) mục 3.5 (topic biến mất), 3.12 (`min_cluster_size` co giãn), E2. Plan nằm ở branch `chore/v09-plan`.
- Prompt analysis (3.4): làm lại sau khi tầng topic xong. Prompt B đã thử và thua; diff ở `experiments/analysis-judge/results/prompt-b-topic-v7-trend-v5.patch`; README ở `experiments/analysis-judge/`.

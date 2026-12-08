# Đặc tính và Phân loại Trend Mạng Xã Hội (Hệ quy chiếu Thiết kế)

> Historical research/design note, preserved during the 2026-12-08 documentation consolidation. Its dated observations and proposals are not current runtime defaults. Use the [documentation index](../../README.md) for implementation guides.

> Cập nhật ngày 20/11/2026. Liên quan: v0.3.0-plan.md (local reference: `docs/plans/v0.3.0-plan.md`), [trend-detection.md](../trend.md), [ADR-0016](../adr/0016-seasonal-z-score-trend-detection.md), [events.json](../../experiments/trend-detection/events.json).

Tài liệu này thiết lập **hệ quy chiếu rõ ràng** về đặc tính và phân loại trend mạng xã hội (gồm cả cơ sở học thuật, phân loại theo tác nhân/lĩnh vực, và phân loại theo đường cong tín hiệu thuần kỹ thuật). Đây là căn cứ để định hình lại cơ chế tìm trend, vòng đời trend và bộ thước đo đánh giá.

---

## 1. Bản chất của Trend Mạng Xã Hội

Trend trên mạng xã hội khác về bản chất so với xu hướng dài hạn ở các lĩnh vực khác (chứng khoán, crypto, giá vàng, xu hướng công nghệ, dịch chuyển xã hội diễn ra trong nhiều tuần/tháng). Một trend mạng xã hội có 4 đặc tính cốt lõi:

| Đặc tính | Trend Mạng Xã Hội (Mục tiêu) | Xu hướng dài hạn / Chủ đề thường trực (Không phải mục tiêu) |
|---|---|---|
| **Thời gian sống** | **Ngắn hạn hoặc theo đợt sóng hữu hạn**: 1 sóng kéo dài vài giờ đến 1–4 ngày; dạng nhiều sóng (liên tục có tình tiết mới) kéo dài 1–3 tuần rồi tắt hẳn. | Kéo dài nhiều tuần, nhiều tháng hoặc tồn tại quanh năm. |
| **Hình dạng hoạt động** | **Bùng nổ bất chợt**: tăng dựng đứng so với mức nền trước đó (thậm chí từ gần như 0 bài). | Đi ngang đều đặn theo nhịp ngày–đêm hoặc biến động chậm. |
| **Độ cụ thể** | **Mức sự kiện / hiện tượng cụ thể**: chung kết Olympia, concert BIGBANG, California Fitness đóng cửa, bê bối Jensen Huang. | **Mức danh mục rộng**: bóng đá, phim ảnh, giá vàng, chứng khoán, giáo dục, crypto. |
| **Tính lan tỏa** | **Lan tỏa ngang qua nhiều nguồn độc lập**: nhiều kênh/tài khoản khác nhau (và mạnh hơn khi lan chéo TikTok, Threads, YouTube, báo chí) cùng nhắc tới. | Một vài kênh chuyên biệt đăng đều đặn hoặc nhiều tin lẻ không liên quan gộp lại. |

---

## 2. Cơ sở học thuật tham khảo (Nguồn gốc các khung phân loại)

Trong tài liệu nghiên cứu về collective attention và social media trend detection, có 4 bài báo kinh điển chia trend theo hai góc nhìn: **động lực thời gian (temporal dynamics)** và **tác nhân khởi phát (triggers)**:

1. **Crane & Sornette (PNAS, 2008)** — *Robust dynamic classes revealed by measuring the response function of a social system*:
   - Phân loại trên hàng triệu chuỗi lượt xem YouTube theo **2 trục cơ chế**: nguồn gốc kích hoạt (**Exogenous** — cú sốc bên ngoài vs **Endogenous** — tự lan truyền nội sinh trong mạng) × độ nhạy của mạng (**Subcritical** — tắt nhanh vs **Critical** — cộng hưởng kéo dài theo luật lũy thừa), tạo ra **4 lớp động lực**:
     - *Exogenous-Subcritical:* cú sốc bên ngoài nhưng không kích hoạt lan truyền sâu, tắt nhanh ngay khi tin hết (ví dụ: bản tin tai nạn/sự cố địa phương, chiến dịch quảng cáo ngắn ngày).
     - *Exogenous-Critical:* cú sốc bên ngoài đánh trúng cộng đồng nhạy cảm nên cộng hưởng lớn và kéo dài (ví dụ: thảm họa lớn, bê bối chấn động như vụ Jensen Huang).
     - *Endogenous-Subcritical:* tự lan trong nhóm nhỏ rồi nhanh chóng tắt (ví dụ: video hài/meme ngách chỉ nổi trong một cộng đồng nhỏ).
     - *Endogenous-Critical:* tự lan truyền kiểu "dịch bệnh" bùng thành trào lưu đại chúng và kéo dài (ví dụ: video viral kinh điển, challenge/meme bùng nổ hữu cơ trên TikTok/YouTube).
2. **Yang & Leskovec (ACM WSDM, 2011)** — *Patterns of Temporal Variation in Online Media*:
   - Dùng thuật toán gom cụm chuỗi thời gian **K-SC** (bất biến theo độ lớn và độ lệch thời gian) trên 580 triệu tweet và 170 triệu bài blog/báo, rút ra thực nghiệm **6 hình dạng đường cong chú ý ($C_1$–$C_6$)**:
     - *$C_1$ (Sharp Spike):* nhọn và tắt rất nhanh (ví dụ: tin nóng chớp nhoáng, phản ứng tức thì với một câu nói/sự cố nhỏ).
     - *$C_2$ (Fat-Spike):* đỉnh rộng hơn, truyền thông chính thống đồng loạt đưa tin (ví dụ: họp báo lớn, sự kiện công bố có lịch trước).
     - *$C_3$ (Fatter-Spike):* đỉnh rất lớn do cú sốc ngoại sinh cực mạnh (ví dụ: tiêu đề chấn động toàn cầu, khủng hoảng lớn, sự kiện văn hóa lớn).
     - *$C_4$ (Small Rebound):* báo chí tạo đỉnh 1, 1–2 ngày sau blogger/MXH bình luận tạo sóng phụ nhỏ hơn (ví dụ: phát ngôn chính trị hoặc dự thảo chính sách gây tranh cãi).
     - *$C_5$ (Big Rebound):* MXH/blogger khơi mào trước, lắng nhẹ rồi báo chí nhập cuộc đẩy sóng 2 lớn hơn (ví dụ: phong trào cơ sở hoặc phốt doanh nghiệp bắt đầu từ người dùng rồi lên báo lớn).
     - *$C_6$ (Late Rebound):* duy trì chủ yếu trên MXH/blog qua nhiều ngày với các nhịp lặp khoảng 24 giờ (ví dụ: chủ đề công nghệ ngách, tranh luận văn hóa kéo dài nhiều ngày).
3. **Lehmann et al. (WWW, 2012)** — *Dynamical Classes of Collective Attention in Twitter*:
   - Đo tỉ trọng hoạt động **trước đỉnh ($f_b$), ngày đỉnh ($f_p$), sau đỉnh ($f_a$)** trên hashtag Twitter và phân thành **4 lớp động lực**:
     - *Anticipatory* (trước & tại đỉnh): tăng dần trước sự kiện có lịch rồi rớt mạnh ngay sau đỉnh (ví dụ gốc: `#masters` — giải golf Masters; tương đương VN: Chung kết Olympia, Concert BIGBANG).
     - *Reactionary / Impact* (tại & sau đỉnh): bùng đột ngột rồi nguội từ từ nhiều ngày (ví dụ gốc: `#winnenden` — vụ xả súng trường học ở Đức; tương đương: tin khủng hoảng/thảm họa bất ngờ).
     - *Symmetric* (cân xứng): lên từ từ trước đỉnh và xuống từ từ sau đỉnh (ví dụ gốc: `#watchmen` — ra mắt phim *Watchmen*; tương đương: ra mắt iPhone Duo).
     - *Transient* (tập trung trọn ngày đỉnh): hầu như toàn bộ hoạt động gói gọn trong 24 giờ (ví dụ gốc: `#nsotu` — Thông điệp Liên bang Mỹ, `#gfail` — sự cố sập Gmail).
4. **Zubiaga et al. (JASIST, 2015)** — *Real-time classification of Twitter trends*:
   - Phân loại theo **tác nhân khởi phát** thành **4 nhóm**:
     - *News:* tin nóng do báo chí/thời sự kích hoạt (ví dụ: khủng hoảng chính trị, tai nạn lớn, bê bối lãnh đạo).
     - *Ongoing Events:* sự kiện diễn ra trực tiếp khiến người dùng đăng liên tục theo thời gian thực (ví dụ: trận đấu thể thao trực tiếp, lễ trao giải, chung kết truyền hình).
     - *Memes:* trào lưu hài, câu cửa miệng, thử thách do người dùng mạng tự lan truyền (ví dụ: hashtag bắt trend, tiểu phẩm hài, tiếng lóng MXH).
     - *Commemoratives:* ngày lễ, ngày kỷ niệm lặp lại theo lịch (ví dụ gốc: `#ThrowbackThursday`, `#EarthDay`; tương đương VN: Halloween, 20/10, 20/11).

> **Lưu ý về tính minh bạch khoa học:** Hai bảng phân loại ở Mục 3 và Mục 4 dưới đây là **khung tổng hợp riêng cho bài toán của đề tài**, xây dựng trên nền 4 công trình gốc nêu trên kết hợp khảo sát thực tế 8 topic ground-truth + case Jensen Huang (10–11/2026). Khi viết báo cáo luận văn, cần trích dẫn trực tiếp 4 bài báo gốc ở Chương 2 và trình bày khung tổng hợp của đề tài ở Chương 3 như một hệ quy chiếu áp dụng cho dữ liệu Việt Nam.

---

## 3. Phân loại theo Ngữ cảnh & Tác nhân khởi phát (Domain / Trigger View)

Khảo sát thực tế 8 topic đã xác định trước trong bộ ground-truth (`olympia`, `bigbang`, `iphone_duo`, `halloween`, `organ_donation`, `california_fitness`, `france_unrest`, `finance`) cùng case `Jensen Huang` (11/2026) và các trào lưu MXH Việt Nam cuối 2026 cho thấy 6 nhóm chính:

| # | Nhóm Trend | Cách khởi phát & Vòng đời thực tế | Kênh dẫn dắt chính | Ví dụ trong dữ liệu đề tài | Ví dụ khác |
|---|---|---|---|---|---|
| **D1** | **Tin nóng / Sự cố bất ngờ 1 sóng** *(Breaking Incident)* | Nổ đột ngột từ `~0`, đạt đỉnh trong vài giờ, hạ nhiệt sau 1–4 ngày | Báo chí + TikTok/Threads/YouTube đồng loạt | *(chưa có ví dụ thuần 1 sóng bất ngờ trong bộ 8)* | Sự cố sập dịch vụ diện rộng (Facebook/Cloudflare/ngân hàng lỗi), bão lớn đổ bộ đột ngột, cháy lớn, phát ngôn gây sốc 1 lần |
| **D2** | **Sự kiện có lịch / Theo mùa / Ra mắt** *(Scheduled, Seasonal & Launch)* | Có lịch trước; rục rịch 1–7 ngày trước ngày G, bùng đỉnh 1–2 ngày rồi tắt nhanh; sản phẩm có thể nổ theo nhiều mốc (công bố → đặt trước → mở bán) | Đa nền tảng (fan/người dùng + báo chí) | **Chung kết Olympia** (01/11), **Concert BIGBANG Hà Nội** (24–25/10), **iPhone Duo** (10/09 → 16/10 → 23/10), **Halloween** (30–31/10) | *2 Ngày 1 Đêm* Mùa 5 (bùng theo từng tập phát sóng cuối tuần), *Ngày Chuyển đổi số quốc gia* (10/10), chung kết tuyển VN, SEA Games, ngày sale 11/11, công bố điểm thi THPT |
| **D3** | **Khủng hoảng / Scandal nhiều đợt sóng** *(Unfolding Multi-wave Crisis)* | Kéo dài 1–3 tuần; liên tục có tình tiết mới đẩy Sóng 1 → Sóng 2 → Sóng 3; khởi phát bất ngờ từ 0 hoặc âm ỉ từ tin đồn rồi vỡ | Báo chí + YouTube phân tích + Threads/TikTok bàn tán | **Jensen Huang** (29/10 rò rỉ → 08/11 nhận ngoại tình → 12/11 từ chức → 17–19/11 SEC/HĐQT), **Bạo loạn Pháp** (tháng 9 → đỉnh 17/10 → tuần hành tháng 11), **California Fitness** (tin đồn đầu tháng 10 → CEO xin lỗi 19/10 → đóng hàng loạt cuối tháng 10) | Bê bối KOL/nghệ sĩ nhiều tập (bóc phốt → sao kê/phản hồi → cơ quan chức năng vào cuộc), khủng hoảng thương hiệu kéo dài |
| **D4** | **Tranh luận chính sách / Dư luận xã hội** *(Public Policy Debate)* | Nhiều sóng cách nhau vài ngày đến 1 tuần theo lịch họp, phản biện và chỉnh lý chính sách | Báo chí chính thống + tranh luận trên Threads, YouTube | **Dự thảo Luật hiến mô, tạng <18 tuổi** (21/10 trình → 28/10 phản biện → 02/11 chỉnh lý) | Nghị định xử phạt vi phạm an ninh mạng & bảo vệ dữ liệu cá nhân (10–11/2026), chiến dịch an toàn trực tuyến *Không Một Minh 2026*, thay đổi mức phạt giao thông, dự thảo cải cách thi cử/thuế |
| **D5** | **Cú sốc trên chủ đề thường trực** *(Evergreen-Topic Shock)* | Bình thường là chủ đề thường trực quanh năm, nhưng bùng lên 1–3 ngày khi xảy ra biến động cực đoan | Báo chí chuyên ngành + hội nhóm đầu tư (YouTube, Threads) | **Giá vàng** (gãy mốc 4.000 USD ngày 30/10), **Bitcoin** (>80k → <62k USD đầu tháng 11), **VN-Index** bán tháo cuối tháng 10 | Cổ phiếu Nvidia lao dốc mạnh sau tin CEO từ chức, giá xăng tăng/giảm kỷ lục, trận cầu kinh điển trong chủ đề "bóng đá" |
| **D6** | **Trào lưu văn hóa / Meme / Challenge hữu cơ** *(Organic Viral Format)* | Không xuất phát từ bản tin; tự lan truyền bằng remix/bắt chước, tăng từ từ 2–5 ngày và sống 1–3 tuần | Thuần MXH (TikTok, Threads, YouTube); báo chí đưa tin rất muộn hoặc không đưa | *(chưa tách thành topic riêng trong bộ 8, xuất hiện lồng vào Halloween)* | Biến hình *Ramalama* (TikTok cuối tháng 10), tiểu phẩm *"Xin lỗi vì hôm nay mình hơi quá khích"* (TikTok), câu cửa miệng Threads (*"Cổ điển, tôn trọng"*, *"Hài hước tưởng mình vô duyên"*), trend đồ ăn/check-in |

### Ghi chú quan trọng về bộ ground-truth hiện có
- **Bạo loạn Pháp (`france_unrest`):** Đích thực là một trend khủng hoảng rất lớn vào đỉnh đêm **17/10/2026** (đập phá cửa hàng xa xỉ, bắt gần 1.800 người). Trong [events.json](../../experiments/trend-detection/events.json), nó bị xếp vào nhóm đối chứng đi ngang chỉ vì cửa sổ backtest 57 run bắt đầu từ **21/10** (sau đỉnh 4 ngày, lúc sự kiện chuyển sang giai đoạn kéo dài).
- **Tài chính (`gold`, `stocks`, `crypto`):** Không phải mọi bài về vàng/chứng khoán/crypto đều là trend, nhưng các phiên biến động cực đoan cuối tháng 10 – đầu tháng 11 là ví dụ rõ của nhóm **D5**.

---

## 4. Phân loại theo Đường cong Tín hiệu thuần kỹ thuật (Signal-Pattern View)

Bỏ qua lĩnh vực nội dung, chỉ xét chuỗi thời gian số bài `n(t)` và hành vi của cụm vector theo **4 trục kỹ thuật**: (1) mức nền trước đó `E`, (2) độ dốc khởi phát, (3) cấu trúc đỉnh & thời lượng, (4) độ dịch chuyển ngữ nghĩa (semantic drift). Mọi trend MXH gom về **5 pattern kỹ thuật (`T1–T5`)** và **2 dạng nhiễu không phải trend (`N1–N2`)**:

### 4.1. Năm pattern Trend (`T1–T5`)

| Mã | Pattern kỹ thuật | Hình dạng `n(t)` | Tương ứng học thuật | Đặc trưng toán học | Ví dụ (bất kể domain) | Va chạm với thuật toán hiện tại (`6h` + `baseline 3 ngày` + `HDBSCAN 7 ngày`) |
|---|---|---|---|---|---|---|
| **T1** | **Xung đột ngột đơn đỉnh** *(Impulsive Single-Spike)* | `___/^\___` | Lehmann *Transient / Reactionary*; Crane & Sornette *Exogenous-Subcritical*; Yang & Leskovec *$C_1$–$C_3$* | `E ≈ 0`; độ dốc lên cực gắt (1–2 khung `6h`); 1 đỉnh nhọn; phân rã nhanh (1–3 ngày) | Sự cố sập mạng diện rộng (Facebook/Cloudflare/Gmail `#gfail`), bão lớn đổ bộ, cháy lớn, phát ngôn gây sốc 1 lần | **Bắt rất tốt** bằng `z-score 6h`. Chỉ vướng độ trễ nếu 6h đầu có < `min_cluster_size` bài. |
| **T2** | **Leo dốc rồi bùng đỉnh** *(Ramp-up + Peak)* | `___../^\___` | Lehmann *Anticipatory / Symmetric*; Yang & Leskovec *$C_2$* | Tăng dần 2–5 ngày trước khi dựng đứng thành đỉnh nhọn, rồi rớt nhanh | Chung kết Olympia (01/11), Concert BIGBANG Hà Nội (24–25/10), Halloween (30–31/10), iPhone Duo mở bán (23/10), *2 Ngày 1 Đêm* theo tập | Hay mở trend **trước ngày đỉnh** (pre-peak buzz). Nếu leo dốc kéo dài > 3 ngày thì tự kéo `E` lên, làm `z` tại ngày đỉnh giảm bớt. |
| **T3** | **Đa sóng / Đỉnh nối tiếp** *(Multi-Wave)* | `___/^\__/^^\___/^\___` | Crane & Sornette *Exogenous-Critical*; Yang & Leskovec *$C_4$, $C_5$* | 2 đỉnh trở lên cách nhau vài ngày; sóng sau có thể lớn hơn sóng trước; kéo dài 1–3 tuần; có **semantic drift** | Jensen Huang (08→12→18/11), Luật hiến mô tạng (21/10→28/10→02/11), Bạo loạn Pháp (17/10→các cuối tuần sau), iPhone Duo nhiều mốc (10/09→16/10→23/10) | **3 thách thức:** (1) sóng 1 kéo `E` 3 ngày lên làm che sóng 2 (**baseline contamination**); (2) khoảng lặng giữa 2 sóng làm lifecycle đóng sớm; (3) semantic drift đòi cửa sổ gom cụm đủ dài (7 ngày) để không vỡ thành nhiều topic. |
| **T4** | **Tăng chậm & Cao nguyên** *(Slow-Burn / Plateau)* | `___../¯¯¯¯¯¯\..___` | Crane & Sornette *Endogenous-Critical*; Yang & Leskovec *$C_6$* | Không có khung `6h` nào dựng đứng; tăng nhẹ theo từng ngày rồi giữ cao nguyên 1–3 tuần; biên độ từng khung `6h` nhỏ–vừa | California Fitness (đóng dần từng chi nhánh), biến hình *Ramalama* (TikTok), tiểu phẩm *"Xin lỗi vì hôm nay mình hơi quá khích"*, slang Threads (*"Cổ điển, tôn trọng"*) | **Điểm mù lớn nhất.** Mỗi khung `6h` so với 3 ngày trước có `z` thấp (`< 6`) và dễ nhỏ hơn `min_cluster_size` → dễ bị trượt hoàn toàn. |
| **T5** | **Xung trên nền cao** *(Spike-on-High-Baseline)* | `‾‾‾‾‾/^\‾‾‾‾‾` | Cú sốc ngoại sinh trên quá trình nền dừng | `E` vốn lớn và có nhịp ngày–đêm rõ; giật mạnh 1–3 ngày rồi quay về mức nền cũ (không về 0) | Vàng SJC/thế giới gãy mốc 4.000 USD (30/10), Bitcoin >80k sập dưới 62k USD, VN-Index bán tháo cuối tháng 10, cổ phiếu Nvidia lao dốc | Poisson `z` tự đòi mức tăng tuyệt đối lớn hơn khi `E` lớn (tốt). Khó ở chỗ phân biệt cú sốc thật với cụm `GENERAL` gom nhiều tin lẻ cùng ngày. |

### 4.2. Hai pattern KHÔNG PHẢI TREND (`N1–N2`, nhiễu cần loại)

| Mã | Dạng nhiễu | Hình dạng `n(t)` | Ví dụ | Trạng thái xử lý hiện tại |
|---|---|---|---|---|
| **N1** | **Chu kỳ đều / Dừng** *(Stationary / Periodic)* | `~^~^~^~^` | Giá vàng, chứng khoán, tin hằng ngày (sáng đông, đêm vắng) | **Đã loại tốt** nhờ baseline cùng khung giờ 3 ngày trước. |
| **N2** | **Trôi theo lưu lượng cào** *(Collection Drift)* | Mọi topic cùng tăng/giảm theo tổng lượng cào `N` | Cào bù, thêm keyword mới, scraper gián đoạn | **Đã loại tốt** nhờ chế độ `share` (chuẩn hóa theo tổng `N`). |

---

## 5. Đối chiếu với Pipeline hiện tại & Các điểm nghẽn đã lộ diện

### 5.1. Ma trận năng lực của thuật toán v0.3 hiện tại

| Pattern | Phát hiện khởi phát (`detection.py`) | Gom cụm đầu vào (`CLUSTER_DOCUMENTS`) | Theo dõi vòng đời (`lifecycle.py` v0.2) |
|---|---|---|---|
| **T1** (Xung đột ngột) | Tốt | Có độ trễ nếu 6h đầu < `min_cluster_size` | Dễ bị `ENDED` nhầm ban đêm |
| **T2** (Leo dốc + đỉnh) | Tốt (mở sớm ở pha leo dốc) | Tốt | Dễ bị `ENDED` nhầm ban đêm |
| **T3** (Đa sóng) | Bắt tốt sóng 1; sóng 2–3 dễ bị baseline 3 ngày che | **Cửa sổ 7 ngày là cần thiết** để giữ mạch qua semantic drift | Tắt sớm giữa các sóng hoặc khi baseline trượt tăng lên |
| **T4** (Tăng chậm / Cao nguyên) | Yếu (cửa sổ 6h + baseline 3 ngày khó đạt `z >= 6`) | Yếu nếu tổng bài nhỏ hơn `min_cluster_size` (California Fitness) | Chưa giải quyết |
| **T5** (Xung trên nền cao) | Tốt về mặt thống kê, nhưng dễ nhiễu nếu cụm quá rộng (`GENERAL`) | Cụm rộng dễ trộn nhiều tin lẻ | Giống trên |
| **N1, N2** (Nhiễu) | Loại tốt | Ổn | — |

### 5.2. Các điểm nghẽn kỹ thuật cụ thể cần xử lý

1. **`min_cluster_size = 100` đặt cứng trên cửa sổ 7 ngày:**
   - Không co giãn theo tổng số bài thực tế trong cửa sổ 7 ngày (khi kho nhỏ 5.000 bài, 100 chiếm tới 2%; khi kho 25.000 bài chỉ 0,4%).
   - Tạo khoảng mù từ 10 đến 99 bài cho sự kiện mới nổ (`T1`) và sự kiện quy mô vừa/tăng chậm (`T4` như California Fitness).
   - *Ghi nhận:* Không bỏ cửa sổ gom cụm 7 ngày vì cần giữ mạch câu chuyện cho `T3` (như Jensen Huang đổi từ "ngoại tình" sang "từ chức CEO" sang "SEC điều tra") và cần bản đồ 7 ngày trên tab Topics; thay vào đó cần thử nghiệm ngưỡng nhỏ hơn / adaptive theo quy mô kho trên `lab`, và bổ sung góc nhìn 24h gần đây trên UI.
2. **Baseline trượt 3 ngày vs Mức nền đóng băng (`pre_trend_baseline`):**
   - Baseline trượt 3 ngày phù hợp để **phát hiện khởi phát** (`detection.py`, v0.3).
   - Nhưng với `T3` (kéo dài nhiều ngày/nhiều sóng như Jensen Huang), sau ngày thứ 3 mức nền trượt sẽ tự tăng lên bằng mức đang nóng → **phần quản lý vòng đời (v0.4)** phải đóng băng mức nền trước khi mở trend (`pre_trend_baseline`) để đánh giá trend đã thực sự nguội hay chưa, không được dùng baseline trượt hay so 6h ban đêm.
3. **`TrendScore` hiện tại không phản ánh bản chất tín hiệu:**
   - Công thức `100 * (0.7 * clip(z / 20) + 0.3 * spread)` không quyết định mở trend, tạo điểm sàn ảo ~25–30/100 ngay cả khi `z <= 0`, bị bão hòa trần ở `z = 20`, và trên trang Trend Detail đang hiển thị lẫn với `Burst / Velocity / Spread` của v0.2.

---

## 6. Bước tiếp theo để định hình lại cơ chế tìm trend

Dựa trên hệ quy chiếu `T1–T5` + `N1–N2` này, các quyết định cần chốt theo thứ tự:

1. **Chốt phạm vi pattern mục tiêu cho hệ thống:**
   - Bắt buộc bắt tốt: `T1`, `T2`, `T3` (sóng đầu ở v0.3, toàn bộ vòng đời nhiều sóng ở v0.4), và loại sạch `N1`, `N2`.
   - Cần quyết định rõ có nhắm tới **`T4`** (tăng chậm/quy mô vừa — đòi hạ/adaptive `min_cluster_size` và/hoặc cửa sổ `24h`) và **`T5`** (cú sốc trên chủ đề thường trực — quyết định không chặn cứng `GENERAL` mà dùng ngưỡng `z`/độ đồng nhất cao hơn) hay không.
2. **Xây bộ thước đo theo từng pattern:** Thay vì chỉ gộp chung một con số recall cho mọi sự kiện, báo cáo độ nhạy, độ trễ và báo nhầm **phân tách theo pattern (`T1–T5`)** và **tỉ lệ lọc sạch nhiễu (`N1–N2`)**.
3. **Thử nghiệm có kiểm soát trên `lab`:** Đo dải `min_cluster_size` (ví dụ 40–100 hoặc adaptive theo % số bài trong 7 ngày) trên cả bộ ground-truth 525 nhãn lẫn chuỗi backtest sự kiện.
4. **Chốt thiết kế lại (hoặc bỏ) `TrendScore`** sao cho chỉ số hiển thị phản ánh đúng bản chất bùng nổ và lan tỏa của từng pattern.

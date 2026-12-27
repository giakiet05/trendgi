# Hàng đợi cào: ngân sách tìm kiếm YouTube và nhịp theo bài mới

26/12/2026. Mục 2.2 của plan v0.9.23, quyết định ở [ADR-0057](../../docs/adr/0057-per-target-crawl-queue.md).

**Kết quả:** mô phỏng 7 ngày cho thấy bớt 12–28% lượt cào kênh mà không mất bài. Tìm kiếm YouTube còn 47 lượt mỗi ngày thay vì chạm trần 100, và thu được nhiều bài từ khóa hơn (97,8% so với 95,1%). Đổi lại, bài của kênh ít đăng có thể tới trễ tối đa 2 ngày thay vì 1 ngày. Facebook không đăng nhập sót 23% số bài thay vì 42%, với tối đa 600 lượt mỗi ngày (mục 4). Chưa chạy với nền tảng thật.

## 1. Đang có gì

Đọc từ MongoDB và Kafka local, từ 24/12 17:42 đến 26/12 08:20 giờ Việt Nam.

- **YouTube có 56 từ khóa đang bật, không phải 165.** 165 là tổng của bốn nguồn: YouTube 56, Threads 56, TikTok 30, Facebook 23. Với nhịp 12 giờ và 2 trang, YouTube cần tối đa 224 lượt tìm mỗi ngày.
- **Hạn mức là 100 lượt tìm mỗi ngày.** Tính từ 15:00 ngày 25/12, YouTube trả lời đúng 100 lượt rồi mới báo 429 đầu tiên; sau đó chỉ lọt thêm 4 lượt (số trang suy từ số bài).
- **Mọi từ khóa đang bật đều do người thêm** (`USER`). Độ nóng đã có sẵn ở `last_hit_at` (ADR-0033), nhưng chỉ từ khóa sinh từ topic mới được chấm. Vì vậy nhịp phải dựa thêm vào số video mà chính lần tìm đó thấy.
- **197/1.073 kênh YouTube không có bài nào trong 7 ngày**, 141 kênh khác có bài gần nhất cách đây từ 2 đến 7 ngày. Luật cũ vẫn cào các kênh này mỗi ngày vì chúng mới được thêm.
- **Cào thưa không làm mất bài** ở nguồn đọc được đủ xa: mỗi lần cào đọc lùi tới lần cào trước cộng 7 giờ, tối đa 168 giờ (`TargetLedger`).

## 2. Luật mới

| Phần | Trước | Sau |
|---|---|---|
| 429 ở từ khóa | Lô hỏng hẳn thì cả nguồn nghỉ 45 phút | Chỉ từ khóa nghỉ (45 phút, gấp đôi, tối đa 6 giờ, hết khi có hạn mức mới). Kênh chạy tiếp |
| Số lượt tìm | Không đếm | Đếm từ các run đã lưu, dừng ở 90, ngày tính theo giờ Los Angeles |
| Mỗi từ khóa | Tối đa 2 trang, 429 thì thử lại 2 lần | 1 trang, không thử lại |
| Nhịp từ khóa YouTube | 12 giờ | 3 ngày, 2 ngày, 1 ngày, 12 giờ hoặc 6 giờ: chọn nhịp thưa nhất mà dự kiến không quá 15 video mới. Từ khóa mới (3 ngày đầu) hoặc nóng (có bài vào topic trong 48 giờ): tối đa 1 ngày, và được xếp trước |
| Kênh im lặng | 1 ngày, 14 ngày không bài thì 3 ngày | 3 ngày không bài: 2 ngày. 7 ngày không bài: 3 ngày. Có bài lại thì về 1 ngày |
| Kênh mới | Ép 1 ngày/lần trong tuần đầu | Bỏ. Lần cào đầu đã đọc 7 ngày nên đủ để xếp nhịp |
| Sau lượt chạy tay trên 25 mục | Tất cả tới hẹn cùng lúc | Rải từ 0,5 đến 1,5 lần nhịp của từng mục |

**Khác đề bài ở nhịp từ khóa.** Bản đầu làm đúng "nóng thì mỗi ngày, còn lại 2–3 ngày" chỉ giữ được 72,2% số bài trong khi còn thừa hơn nửa ngân sách, vì vài từ khóa có trên 50 video mỗi ngày mà một trang chỉ chứa 50. Các mức đã thử, cùng dữ liệu:

| Cách chọn nhịp | Lượt tìm/ngày | Bài từ khóa thu được |
|---|---:|---:|
| Bậc cố định 1, 2, 3 ngày | 29,6 | 72,2% |
| Dự kiến 25 video mỗi lần tìm, theo 24 giờ gần nhất | 34,9 | 85,7% |
| Dự kiến 15, theo 24 giờ gần nhất | 43,4 | 92,8% |
| **Dự kiến 15, theo mức cao hơn giữa 24 giờ và trung bình 7 ngày** | **47,0** | **97,8%** |
| Dự kiến 10, như trên | 57,3 | 98,8% |

Chọn 15 vì còn chỗ cho từ khóa mới trong 90 lượt.

## 3. Trước và sau

Mỗi nguồn chạy riêng, 7 ngày kể từ 26/12 08:30, trung bình mỗi ngày.

| Nguồn | Lượt cào kênh/ngày | Bài từ kênh thu được | Trễ trung vị | Trễ tối đa |
|---|---|---|---|---|
| YouTube | 1.092 → 952 (−13%) | 22.306 → 22.306 (100%) | 9,6 → 7,5 giờ | 25 → 48 giờ |
| TikTok | 1.038 → 909 (−12%) | 20.399 → 20.399 (100%) | 12,7 → 11,9 giờ | 25 → 48 giờ |
| Threads | 358 → 256 (−28%) | 2.971 → 2.971 (100%) | 10,6 → 10,8 giờ | 25 → 49 giờ |
| Facebook, thấy 50 bài mỗi lần | 418 → 335 (−20%) | 11.867 → 12.300 (96,5% → 100%) | 7,5 → 5,4 giờ | 25 → 48 giờ |

| Tìm kiếm YouTube | Trước | Sau | Trước, 168 từ khóa | Sau, 168 từ khóa |
|---|---:|---:|---:|---:|
| Ngày nhiều nhất | 100 (chạm trần) | 57 | 101 (chạm trần) | 90 |
| Lần bị 429 mỗi ngày | 23,9 | 0 | 91,7 | 0 |
| Kênh phải chờ vì từ khóa bị chặn, cả tuần | 21 giờ | 0 | 89 giờ | 0 |
| Bài từ khóa thu được | 95,1% | 97,8% | 62,0% | 81,1% |

Cột 168 từ khóa nhân ba danh sách hiện tại để kiểm tra trần 90.

**Chạy tay toàn bộ TikTok:** số kênh tới hẹn cùng lúc cao nhất giảm từ 1.032 xuống 64.

## 4. Facebook không đăng nhập

Không đăng nhập, mỗi lượt chỉ thấy 6 hoặc 9 bài mới nhất (70 lượt thật đầu tiên trên stack 3090, sáng 26/12). Kênh đăng nhiều thì bài cũ bị đẩy ra trước lần cào sau và mất hẳn.

**Luật mới:**

- **Nhịp theo số bài nhìn thấy:** `0,6 × số bài thấy / số bài mỗi ngày`, từ 2 giờ đến 48 giờ. Ví dụ thấy 9 bài, kênh đăng 20 bài/ngày thì 6,5 giờ quay lại. Số bài thấy lấy từ chính lượt cào trước, không cố định; lượt hỏng giữa chừng không làm đổi nhịp. Kênh im lặng từ 3 ngày vẫn theo nhịp 2–3 ngày.
- **Tối đa 600 mục mỗi ngày**, tính cả từ khóa và lượt chạy tay. Lô 25 mục xong thì phải chờ đủ 1 giờ kể từ lúc bắt đầu, nên không dồn cục. Lượt chạy tay lớn làm hàng đợi Facebook nghỉ tương ứng, nhiều nhất một ngày.
- **Thiếu lượt thì kênh thưa nhường kênh dày:** xếp theo số lần nhịp đã trễ, không theo số giờ trễ. Áp dụng cho mọi nguồn; mô phỏng lại cho thấy số bài của YouTube, TikTok, Threads không đổi.

Mô phỏng Facebook và Threads chạy chung một làn, 7 ngày:

| Luật | Lượt Facebook/ngày | Ngày cao nhất | Bài kênh bị sót | Trễ trung vị | Threads: giờ làn/ngày, bài sót, trễ trung vị |
|---|---:|---:|---:|---:|---|
| Trước plan này (`a778ce1`) | 512 | 538 | 48,8% | 5,3 giờ | 8,7; 0%; 10,3 giờ |
| Trước mục này (`dd2f887`) | 430 | 554 | 42,4% | 4,5 giờ | 8,5; 0%; 10,6 giờ |
| Trần 500 | 484 | 507 | 27,1% | 2,7 giờ | 8,4; 0%; 10,6 giờ |
| **Trần 600 (đã chọn)** | **541** | **600** | **23,2%** | **2,3 giờ** | **8,5; 0%; 10,7 giờ** |
| Trần 800 | 567 | 703 | 21,4% | 2,1 giờ | 8,7; 0%; 10,9 giờ |
| Không trần | 588 | 850 | 19,2% | 2,0 giờ | 8,3; 0%; 10,6 giờ |

**Chọn 600** vì tổng lượt gần bằng luật cũ, mà bỏ trần cũng chỉ thêm được 4 điểm phần trăm. Phần sót còn lại nằm ở kênh đăng dồn nhiều bài trong vài giờ: hạ cận dưới xuống 1 giờ còn sót 20,1%, đổi lại một kênh có thể bị mở mỗi giờ. Cận trên 24 giờ thay vì 48 không giúp gì khi đã có trần (24,0%).

**Threads không bị ảnh hưởng:** Facebook dùng 2,6 giờ làn mỗi ngày thay vì 2,0; Threads dùng 8,5 giờ.

**Khi bật thêm kênh phải nâng trần.** Nhân ba số kênh hiện tại (396) mà giữ 600 thì sót 53,2%; trần 1.500 thì sót 23,5% và Facebook dùng 6,4 giờ làn mỗi ngày.

**Chỉnh ở đâu:** hằng số `facebookTargetsPerDay` trong `queue_policy.go`. Hạ xuống khi Facebook bắt đầu chặn.

## 5. Giới hạn

- **Mô phỏng lặp lại tuần vừa rồi**, không có bài lỗi, captcha hay kênh hỏng. Số 15 được chọn trên chính dữ liệu này, nên 97,8% là mức lạc quan.
- **Bộ đếm chỉ thấy lượt tìm của server này.** Prod hoặc máy khác dùng chung project Google thì vẫn có thể gặp 429.
- **Chạy tay vẫn có thể vượt 90.** Bộ đếm tính cả lượt chạy tay nhưng không chặn. Sau đó hàng đợi tự dừng từ khóa tới 15:00.
- **Ngày deploy đầu tiên** đếm thiếu, vì các run cũ dùng tới 2 trang mà bộ đếm tính là 1. Server và scraper YouTube phải deploy cùng lúc.
- **Chưa biết 600 lượt Facebook mỗi ngày có an toàn không.** Mới thấy 209 mục/giờ trong nửa giờ mà không bị chặn. Trần chỉ đếm lượt kênh hoặc từ khóa. Chưa tính tối đa 50 lần mở lại bài mỗi ngày, và mỗi từ khóa có thể mở tới 20 bài (thực tế 20 từ khóa cho 18 bài). Phiên Facebook đề nghị bắt đầu quanh 530 lượt kênh mỗi ngày; ở đây trung bình 455 lượt kênh, cộng 86 từ khóa.
- **Kênh có bài ghim** cũ 1–7 ngày có thể làm tốc độ đăng bị tính thấp, nên cào thưa hơn cần thiết, tối đa 48 giờ. Chưa gặp trong 18 lượt thử của phiên Facebook.
- **Mô phỏng Facebook dựa trên bài đã từng thu được**, nên kênh mà trước giờ đã sót bài thì tốc độ đăng thật có thể cao hơn. Thời gian mỗi lượt lấy cố định: Facebook 17 giây mỗi mục, Threads 406 giây cộng 7,5 giây mỗi mục.
- **Cần scraper Facebook của nhánh `claude/facebook-logged-out-04d206`.** Bản đang chạy bỏ các bài cũ hơn lần cào trước nên báo số bài thấy được ít hơn thật, và kênh sẽ bị cào dày hơn cần thiết (vẫn trong trần).

## 6. Chạy lại

[`queue_simulation_test.go`](queue_simulation_test.go) chạy chính `QueueService.Tick` của commit được kiểm tra, nên luật cũ và mới đi qua cùng một mô phỏng. Kết quả gốc ở [`results.txt`](results.txt).

1. Xuất `scraper_runs`, `scraper_crawl_states`, `scraper_keywords`, `scraper_seed_channels` bằng `EJSON.stringify`, và các topic `raw-*` thành `raw-<nguồn>.jsonl` (chỉ đọc, không dùng consumer group). Định dạng nằm ở đầu `prepare.py`.
2. `python3 experiments/queue-budget/prepare.py <thư mục>` tạo `simulation.json`.
3. Đặt file test vào `apps/server/internal/scraper/service/` của commit cần đo, rồi chạy trong container `golang`:

```bash
QUEUE_SIM_DATA=<thư mục>/simulation.json QUEUE_SIM_PAGES=1 go test ./internal/scraper/service -run TestSimulateQueue -v
```

`QUEUE_SIM_PAGES` là 2 cho code cũ (`a778ce1`), 1 cho code mới. Bảng ở mục 3 đo tại `dd2f887`.

Mục 4 dùng thêm [`facebook_lane_simulation_test.go`](facebook_lane_simulation_test.go), đặt cạnh file trên và chạy `-run TestSimulateFacebookLane`. `QUEUE_SIM_SEEDS=3` nhân ba số kênh Facebook.

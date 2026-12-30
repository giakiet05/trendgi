# Kết quả kiểm thử tự động toàn hệ thống TrendGi v0.9.32 (trong Docker)

**Đạt 100% trên toàn bộ các phân hệ (0 lỗi).** Tổng cộng **2.007 bài kiểm thử** (2.545 nếu tính cả Go subtest) chạy trong các Docker container cô lập trên mã nguồn `v0.9.32` (`origin/dev` `e45b974e`) đều vượt qua, cùng với kiểm tra tĩnh (`go vet`, TypeScript, ESLint) và build production thành công.

## Bảng tổng hợp kiểm thử theo phân hệ

| Phân hệ | Phạm vi kiểm tra | Môi trường Docker | Kết quả |
|---|---|---|---|
| **API Server (Go 1.27.4)** | Unit test, race detector (`-race`), integration với MongoDB 7 cô lập trên 37 package, `go vet` | `trendgi-server-test:v0929` + `mongo:7.0` | **484/484 hàm test đạt** (1.022 test case tính cả subtest), 0 lỗi, `go vet` đạt |
| **Processor (Unit test)** | Tiền xử lý, gom cụm HDBSCAN trừ tâm, tính hợp lệ cụm, ghép chủ đề, luật xu hướng, worker API | `overhaul-processor` (Python 3.14) | **339/339 đạt**, 0 lỗi (71,5s) |
| **Processor (Integration)** | Nạp từ Kafka 3.8, chống trùng, OCR, Spark, 12 bước pipeline với MongoDB 7 cô lập | `overhaul-processor` + `apache/kafka:3.8.0` + `mongo:7.0` | **81/81 đạt**, 0 lỗi (80/81 + `test_pipeline` chạy lại trên Kafka sạch trong 15,6s) |
| **Scraper Shared** | Hợp đồng bản ghi, điều khiển lệnh, sổ thu thập, media, transcript | `thesis-tiktok-scraper:captcha-retry` | **137/137 đạt** (3 skipped có điều kiện Kafka/MinIO), 0 lỗi |
| **Scraper News** | Đọc RSS, chống gửi lặp, API điều khiển, phân loại sức khỏe | `thesis-tiktok-scraper:captcha-retry` | **61/61 đạt** (1 skipped có điều kiện Kafka), 0 lỗi |
| **Scraper YouTube** | Gọi YouTube Data API, phân tích bình luận, transcript, timeout | `thesis-tiktok-scraper:captcha-retry` | **80/80 đạt**, 0 lỗi |
| **Scraper Threads** | Phiên trình duyệt, parser, media, giới hạn thời gian | `thesis-tiktok-scraper:captcha-retry` | **105/105 đạt**, 0 lỗi |
| **Scraper Facebook** | Không đăng nhập, pacing, parser, tìm kiếm, làm mới | `thesis-tiktok-scraper:captcha-retry` | **122/122 đạt**, 0 lỗi |
| **Scraper TikTok** | Trích xuất, captcha trình duyệt, chống quá tải, khôi phục lỗi | `thesis-tiktok-scraper:captcha-retry` | **241/241 đạt**, 0 lỗi |
| **Website quản trị (`admin-web`)** | 48 file test giao diện và luồng dữ liệu, `tsc`, ESLint | `overhaul-admin-test` (Node/Vitest) | **335/335 đạt** (26,8s), `typecheck` và `lint` đạt |
| **Website người dùng (`user-web`)** | 7 suite kiểm thử định tuyến, định dạng, dữ liệu + Astro SSR build | `trendgi-user-web-test:v0929` | **22/22 đạt**, Astro production build thành công |
| **Tổng cộng** | Toàn hệ thống (không gồm E2E đa container) | 100% trong Docker | **2.007 đạt** (2.545 gồm Go subtest), 4 skipped, **0 lỗi** |

## Ghi chú khi thực thi

- Khi chạy song song 6 container kiểm thử cùng lúc, một số test nhạy về thời gian chờ (2 test MongoDB của Go server, 1–2 test jsdom của `admin-web`, và 1 test trình duyệt của TikTok `test_captcha.py`) bị timeout do tranh CPU. Khi chạy độc lập từng phân hệ không tranh tải, cả 3 phân hệ đều đạt 100% mà không sửa bất kỳ dòng code nào.
- Trong lần chạy đầu của `processor` integration test, bài `test_pipeline_end_to_end` đọc dư bản ghi còn sót trên topic `raw-news` của container Kafka test từ phép đo hiệu năng trước đó; sau khi xóa và tạo lại các topic test trên Kafka, bài test đạt 100% trong 15,6 giây.
- Kiểm thử E2E trình duyệt đầu cuối giữa các dịch vụ (`admin-web` ↔ `server` ↔ `user-web`) chưa chạy lại trong đợt này.

## File log kết quả

Toàn bộ log chạy thực tế được lưu tại thư mục [results/](results/):
- `server_go_test.log`
- `processor_unit_test.log`, `processor_integration_test.log`, `processor_integration_pipeline_rerun.log`
- `scraper_shared_test.log`, `scraper_news_test.log`, `scraper_youtube_test.log`, `scraper_threads_test.log`, `scraper_facebook_test.log`, `scraper_tiktok_test.log`, `scraper_tiktok_captcha_rerun.log`
- `admin_web_test.log`, `user_web_test.log`

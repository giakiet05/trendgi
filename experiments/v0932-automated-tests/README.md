# Kiểm thử tự động toàn hệ thống TrendGi v0.9.32 (trong Docker)

## Mục tiêu

Chạy lại toàn bộ bộ kiểm thử tự động trên mã nguồn bản `v0.9.32` (`origin/dev` `e45b974e`, không sửa mã nguồn) hoàn toàn bên trong các Docker container cô lập (không dùng runtime máy host, không đụng dữ liệu vận hành thật) để cập nhật số liệu kiểm thử cho Chương 6 báo cáo KLTN.

## Phạm vi kiểm thử

1. **API Server (Go):** Unit test + integration test với MongoDB cô lập (`go test -race -count=1 ./...`) và kiểm tra tĩnh (`go vet ./...`).
2. **Processor (Python):**
   - Unit test (`python -m unittest discover -s unit`).
   - Integration test với Kafka và MongoDB cô lập (`PROCESSOR_INTEGRATION=1 python -m unittest discover -s integration`).
3. **Scrapers (Python):** Toàn bộ các bộ unit test của `shared`, `news`, `youtube`, `threads`, `facebook`, `tiktok` trong Docker.
4. **Website quản trị (`admin-web`):** Unit test (`vitest`) + kiểm tra kiểu (`tsc`) + build production trong Docker.
5. **Website người dùng (`user-web`):** Unit test + build production trong Docker.

## Tiêu chí đạt

- 100% test pass (0 failed) trên mọi phân hệ.
- Ghi nhận rõ số lượng test pass, thời gian chạy và phiên bản image/runtime trong Docker.

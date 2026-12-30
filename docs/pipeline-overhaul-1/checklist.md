# Checklist đại tu

`[x]` là đã chốt hướng thiết kế. Mục 1–12 và 16 đang chạy trên `dev` (27/12/2026), kết quả ở [goal-report.md](goal-report.md). Đợt sửa sau lượt review, gồm mục 9b: [goal-2.md](goal-2.md), kết quả ở [goal-2-report.md](goal-2-report.md). Danh sách phần thêm sau thiết kế ban đầu: [README](README.md#thêm-sau-thiết-kế-ban-đầu).

## Tiền xử lý

- [x] 1. `SEAL_INPUT`: chốt phạm vi dữ liệu của run ([chi tiết](seal-input.md))
- [x] 2. `STORE_OBSERVATIONS`: lưu bài và số đo tương tác, bỏ bài thiếu giờ đăng, quá 7 ngày, bot và bài trả lời ([chi tiết](store-observations.md))
- [x] 3. `EXTRACT_OCR`: đọc chữ trong ảnh, **giữ code, để tắt** ([chi tiết](extract-ocr.md))
- [x] 4. `BUILD_DOCUMENTS`: làm sạch, ghép thành văn bản để phân tích ([chi tiết](build-documents.md))

## Xử lý

- [x] 5. `SELECT_DOCUMENTS`: chọn bài trong cửa sổ 7 ngày, bỏ giới hạn 35% mỗi nguồn ([chi tiết](select-documents.md))
- [x] 6. `EMBED_DOCUMENTS`: đổi văn bản thành vector; gửi 4 lượt GPU cùng lúc, giữ e5-large ([chi tiết](embed-documents.md))
- [x] 7. `FILTER_OFF_QUERY`: loại bài lạc từ khóa tìm kiếm; giữ nguyên, ngưỡng 0,21 ([chi tiết](filter-off-query.md))
- [x] 8. `CLUSTER_DOCUMENTS`: gom cụm ([chi tiết](clustering.md))
- [x] 9. `MATCH_TOPICS`: nối cụm vào topic ([chi tiết](topic-matching.md))
- [x] 9a. Gom lại phần bị bỏ: mặc định bật ([chi tiết](topic-matching.md#gom-lại-phần-bị-bỏ))
- [x] 9b. `REVIEW_TOPICS`: gỡ topic sai, gộp topic trùng ([chi tiết](review-topics.md))
- [x] 10. `ANALYZE_TOPICS`: đặt tên và viết toàn bộ nội dung topic ([chi tiết](topic-analysis.md))
  - [x] Lọc diễn biến và viết lại ([chi tiết](topic-analysis.md#lọc-diễn-biến-và-viết-lại))
  - [x] Chọn bài tiêu biểu ([chi tiết](topic-analysis.md#bài-tiêu-biểu))
  - [x] Người dùng sửa, xóa diễn biến ([chi tiết](topic-analysis.md#người-dùng-sửa-diễn-biến))
- [x] 11. `EVALUATE_TRENDS`: tách thành 2 bước
  - [x] `DETECT_TRENDS`: mở trend ([chi tiết](detect-trends.md))
  - [x] `UPDATE_TRENDS`: theo dõi và kết thúc trend ([chi tiết](update-trends.md))
  - [x] Nguồn cào bị sập: không để trend giảm hoặc kết thúc oan ([chi tiết](update-trends.md#khi-nguồn-cào-bị-sập))
- [x] 11b. Xếp hạng trend có tính tương tác: cách đầu **không đạt** ([chi tiết](trend-ranking.md)); đã thay bằng điểm ba phần: bài 24 giờ, tương tác, tổng bài ([chi tiết](detect-trends.md#9-xếp-hạng-trend))
- [x] 12. `ANALYZE_TRENDS`: **bỏ**, nội dung chuyển về bước 10 ([chi tiết](topic-analysis.md#phần-nhận-từ-bước-12))

## Kiến trúc hệ thống

- [ ] 13. Ranh giới các service: scraper, server, processor, dashboard, trang public
- [ ] 14. Server (Go): chia module, điều phối run, xử lý lỗi
- [ ] 15. Processor: worker, checkpoint, chạy lại và hủy run
- [x] 16. Database: giữ MongoDB, 13 bảng chính, bỏ `trend_observations` và `trend_analyses`, chi tiết run tự xóa sau 7 ngày ([chi tiết](database.md))
- [ ] 17. Kafka: topic, số phân vùng, định dạng message, đọc lại dữ liệu
- [ ] 18. Lưu ảnh và cache: object storage, Redis
- [ ] 19. Spark: **giữ** cho đọc dữ liệu và tạo văn bản, thêm nhánh cho bước 6, 7, 8 khi dữ liệu quá sức một máy ([hướng](clustering.md#khi-dữ-liệu-quá-sức-một-máy)); còn bàn cách chạy nhiều máy và cách đo ([hiện trạng](store-observations.md#4-spark-ở-bước-này), [kế hoạch đo](store-observations.md#kế-hoạch-đo-spark))
- [ ] 20. API và cập nhật trực tiếp (SSE)
- [ ] 21. Đăng nhập, phân quyền, quản lý secret
- [ ] 22. Cấu hình pipeline: tham số thừa, giá trị mặc định
- [ ] 23. Log, theo dõi, cảnh báo
- [ ] 24. Triển khai, sao lưu và khôi phục
- [ ] 25. Hiệu năng và chi phí LLM
- [ ] 26. Kiểm thử và bộ dữ liệu đánh giá

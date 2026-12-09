# ADR-0049: Thu thập bình luận như enrichment và chính sách chọn bài

> Status: Accepted<br>
> Date: 2026-12-06<br>
> Liên quan: plan v0.9.8 (historical local planning reference; not shipped), [ADR-0046](0046-public-site-trendgi-and-trend-publication.md)

## Bối cảnh

Đề cương yêu cầu thu thập bình luận nổi bật (YouTube và các nền tảng mạng xã hội có tương tác: Facebook, Threads, TikTok) để nắm bắt phản ứng công chúng quanh xu hướng. Hiện các scraper chỉ thu số đếm `comments` trong `metrics`, chưa lấy nội dung bình luận.

Có hai hướng thiết kế được cân nhắc:

- **A (Enrichment trên contract hiện có)**: Gắn `content.comments: NotRequired[CommentSample]` trực tiếp vào `RawPostEvent` (theo đúng mẫu `content.transcript`), không tạo topic Kafka mới. Processor tách và lưu vào collection riêng `item_comments` (`_id = content_item_id`). Bình luận không đi vào embedding hay gom cụm.
- **B (Tài liệu độc lập)**: Phát bình luận thành event/tài liệu riêng để embed và gom cụm chung với bài viết.

## Quyết định

Chọn **A** (Kiệt duyệt và chốt mặc định ngày 06/12/2026).

1. **Bình luận là enrichment, không phải tài liệu**: Không embed, không đưa vào gom cụm và không cộng vào số lượng bài viết của topic hay TrendScore ở bản này. Lý do: bình luận ngắn, lặp và nhiều nhiễu; đưa vào gom cụm sẽ làm lệch cụm và thổi phồng khối lượng.
2. **Contract dùng chung, không thêm topic Kafka**: Mở rộng `Content` với `comments: NotRequired[CommentSample]` (`status`, `observed_at`, `order`, `items`, `error_code`), từ chối trên `Source.NEWS`. Processor (`STORE_OBSERVATIONS`) ghi/upsert vào `item_comments` và không cho lỗi `FAILED`/`SKIPPED` ghi đè kết quả `SUCCESS` mới hơn.
3. **Chính sách chọn bài và giới hạn**: Không lấy bình luận cho mọi bài. Chỉ chọn top `K` bài theo tổng tương tác mỗi target (bỏ qua bài có `metrics.comments == 0`), mỗi bài lấy tối đa `N` bình luận nổi bật (`order=relevance`). Mặc định `K=10`, `N=20` (riêng TikTok `K=5`), tất cả cấu hình được trên dashboard Scrapers. Cờ bật/tắt `fetch_comments` mặc định `false` trên production cho tới khi đo xong chi phí.
4. **Ẩn danh bắt buộc**: Tuyệt đối không lưu tên/handle người bình luận. Scraper chỉ băm ID tác giả thành `author_hash` (SHA-256 có salt). API phân tích, dashboard và site public (Trend Gì) chỉ hiển thị nội dung bình luận, nền tảng, lượt thích và liên kết về bài gốc; lĩnh vực Drama trên site public vẫn qua hàng chờ duyệt theo ADR-0046.
5. **Triển khai theo rủi ro từng nền tảng**:
   - **YouTube**: Triển khai thẳng qua Data API v3 `commentThreads.list` (1 quota unit/video); mã `403 commentsDisabled` được ghi nhận là `status="UNAVAILABLE", error_code="COMMENTS_DISABLED"`.
   - **Facebook, Threads, TikTok**: Bắt buộc spike đo tỷ lệ thành công, thời gian thêm (ngưỡng đạt `≤ 20%` thời gian lượt quét) và mức tăng CAPTCHA/checkpoint trước khi đưa vào scraper production.
6. **Tích hợp phân tích xu hướng (LLM)**: Đưa tối đa 30 bình luận nổi bật mỗi trend (mỗi bình luận cắt tối đa 200 ký tự) vào mục `Public reactions (top comments)` của prompt `ANALYZE_TRENDS`.

## Hệ quả

- Kết quả gom cụm và backtest hiện tại giữ nguyên 100%, không cần re-embed hay re-cluster dữ liệu cũ.
- `trend_analysis` chỉ thay đổi cache key trên các trend có bình luận; các trend chưa có bình luận giữ nguyên cache hit.
- Dễ bật/tắt độc lập từng nền tảng mà không ảnh hưởng luồng thu thập bài viết chính.

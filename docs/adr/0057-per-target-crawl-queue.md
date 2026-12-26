# ADR-0057: Hàng đợi cào theo từng target thay cho lịch cào cả danh sách

- Status: Proposed (đã code, chưa chạy thử với nền tảng thật)
- Date: 2026-12-24
- Related: ADR-0007, ADR-0014, `docs/v0.9.22-plan.md` mục 2.5 và 2.6

## Context

Mỗi 6 giờ, một run cào toàn bộ target của một nguồn. Seed ít bài cũng bị cào 4 lần/ngày, scraper chết thì mất phần còn lại của poll, và máy rảnh phần lớn thời gian. Mục tiêu là tiến tới 1000 seed mỗi nguồn trên cùng phần cứng.

## Options

- **A. Giữ lịch, tăng số scraper hoặc account:** không đủ RAM trên `homeserver`, và thêm account để né giới hạn làm tăng rủi ro bị khóa.
- **B. Scraper tự giữ hàng đợi:** phải nhân logic cho từng nguồn, và server mất quyền điều phối (ADR-0007).
- **C. Server giữ hàng đợi, giao từng lô nhỏ qua API poll sẵn có (chọn).**

## Decision

- Mỗi target có một bản ghi `scraper_crawl_states` với giờ hẹn riêng. Server giao lô tối đa 25 target thành một run thường, nên log, pause, cancel và luật hết hạn từ khóa giữ nguyên.
- Scraper báo kết quả từng target. Nhịp của seed tính từ số bài **đăng trong 24 giờ trước lúc cào**, là số bài mỗi ngày của seed. Lần cào bị cắt sớm thì suy ra từ khoảng thời gian thấy được. Số này không phụ thuộc lần cào trước cách bao lâu và không cần chờ pipeline.
- TikTok một làn. Facebook và Threads chung một làn, thay phiên nhau. YouTube không dùng trình duyệt nên đứng riêng. News giữ lịch.
- Run lỗi thì nguồn nghỉ, thời gian nghỉ tăng gấp đôi mỗi lần. Riêng TikTok còn tự chỉnh khoảng nghỉ giữa hai target.
- Bật theo nguồn bằng `SCRAPER_QUEUE_SOURCES`, mặc định tắt. Bỏ biến này là quay về lịch cũ, không cần sửa dữ liệu.

## Consequences

- Tốt: seed đăng nhiều được cào dày hơn, scraper chết chỉ mất một lô, thêm seed không cần đổi lịch.
- Đánh đổi: nhiều run nhỏ hơn trên trang admin; giờ neo và chu kỳ trong lịch bị bỏ qua với nguồn dùng hàng đợi, chỉ còn công tắc bật/tắt có tác dụng.
- Bổ sung 25/12/2026: giữ cả hai cách chạy. Admin chọn cho từng nguồn bằng `schedule.mode`; `SCRAPER_QUEUE_SOURCES` chỉ còn là giá trị mặc định. Mỗi nguồn dùng một cách tại một thời điểm, và hai cách dùng chung làn trình duyệt.
- Hạn chế: chỉ một server được chạy hàng đợi. Unique index một run mỗi nguồn vẫn chặn được cào trùng, nhưng hai server có thể mở hai trình duyệt trong cùng làn.

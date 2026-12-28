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
- Bổ sung 26/12/2026 (`experiments/queue-budget/REPORT.md`):
  - **Từ khóa nghỉ riêng.** Nền tảng chỉ chặn tìm kiếm thì từ khóa của nguồn đó nghỉ, seed vẫn chạy. Mã lỗi cần chủ tài khoản xử lý vẫn dừng cả nguồn.
  - **YouTube tối đa 90 lượt `search.list` mỗi ngày**, ngày bắt đầu lúc nửa đêm giờ Los Angeles. Đếm từ các run đã lưu, không dùng bộ đếm riêng, nên tính cả lượt chạy tay và không lệch khi server khởi động lại. Mỗi từ khóa một trang, không thử lại khi bị 429, vì vậy một từ khóa đúng bằng một lượt. Không xoay API key giữa nhiều project: chính sách YouTube cấm.
  - **Nhịp từ khóa YouTube** là nhịp thưa nhất (6 giờ đến 3 ngày) mà dự kiến không quá 15 video mới. Từ khóa mới hoặc nóng thì tối đa 1 ngày.
  - **Seed im lặng** 3 ngày thì 2 ngày một lần, 7 ngày thì 3 ngày một lần. Bỏ luật ép seed mới cào mỗi ngày trong tuần đầu.
  - **Lượt chạy tay trên 25 target** được rải giờ hẹn từ 0,5 đến 1,5 lần nhịp.
  - **Facebook theo số bài nhìn thấy.** Không đăng nhập, một lượt chỉ thấy 6–9 bài, nên seed còn đăng bài được cào lại sau 60% thời gian các bài đó bị thay hết, từ 2 đến 48 giờ.
  - **Facebook tối đa 600 target mỗi ngày**, tính cả lượt chạy tay (`targets_per_day`), vì cả hệ thống dùng một IP. Mỗi lô phải chờ đủ phần thời gian của nó trong ngày rồi lô sau mới chạy; mốc chờ lưu ở `next_batch_at`. Bật thêm seed thì phải xem lại con số này.
  - **Facebook bị chặn thì chậm lại, không tắt hẳn.** Nghỉ 45 phút, tăng gấp đôi tới tối đa 6 giờ rồi tự chạy lại. Khoảng cách giữa các lô cũng gấp đôi (tối đa 4 lần, tức còn khoảng 150 target mỗi ngày), mỗi lô sạch giảm 10%. Không áp dụng luật ba lô bị chặn thì dừng chờ admin, vì không có tài khoản nào để mất. Facebook từ chối ở một từ khóa cũng tính cho cả nguồn, vì từ khóa tìm qua DuckDuckGo.
  - **Seed xếp theo số lần nhịp đã trễ** thay vì số giờ trễ, để khi thiếu lượt thì seed thưa nhường seed dày.
- Bổ sung 27/12/2026: **từ khóa TikTok cào lại bình thường**, 6 giờ một lần như Threads và Facebook, tối đa 5 từ khóa một lô. Trước đó cả nguồn chỉ dò một từ khóa mỗi ngày vì ngày 22-23/12 tìm kiếm không ra bài nào; từ 24/12 cả 32 lượt tìm đều ra bài. Nếu TikTok lại trả kết quả rỗng (`SEARCH_RESULTS_UNVERIFIED`) thì từ khóa nghỉ riêng như luật ở trên, seed vẫn chạy.
- Bổ sung 27/12/2026: **mọi con số của hàng đợi chỉnh được trên trang admin**, theo từng nguồn, không cần build hay khởi động lại. Các số nêu trong ADR này là giá trị mặc định.
  - Danh sách, đơn vị, mặc định và giới hạn nằm ở `model.QueueSettings`; API là `GET` và `PUT /admin/scrapers/:source/queue/settings`. Collection `scraper_queue_settings` chỉ lưu số khác mặc định, nên số chưa đổi vẫn theo mặc định của bản mới.
  - Hàng đợi đọc lại ở mỗi lần kiểm tra (30 giây). Nhịp ngắn lại thì mục đã hẹn được kéo sớm lên; nhịp dài ra thì tính từ lần cào sau. Đổi mức mỗi ngày thì bỏ khoảng chờ của mức cũ.
  - Số đã lưu mà không còn hợp lệ sau khi nâng cấp thì nguồn chạy bằng mặc định và ghi log lỗi.
  - Biến môi trường `SCRAPER_QUEUE_TIKTOK_*` chỉ còn đặt giá trị mặc định cho TikTok; số lưu trên trang admin được ưu tiên.
  - Facebook giữ mặc định 600. 396 kênh và 23 từ khóa đang bật cần khoảng 820 lượt mỗi ngày, nhưng mức cao hơn 600 chưa chạy thử lô nào.
- Bổ sung 27/12/2026 (v0.9.27): **bỏ kiểu nghỉ gấp đôi**, thay cho các mức nghỉ khi lỗi nêu ở trên. Nghỉ lâu dần làm vài lỗi rời rạc thành cả ngày không cào được, và TikTok kẹt chủ yếu vì captcha nên đợi lâu không giúp gì.
  - Mọi khoảng chờ vì lỗi cố định và mặc định không quá 15 phút. Nguồn nghỉ 5 phút sau lô lỗi; bị chặn thì TikTok và Threads nghỉ 5 phút, Facebook và YouTube 15 phút.
  - Mục lỗi (kênh hay từ khóa) thử lại sau 15 phút. Lỗi 3 lần liền (`slow_after_failures`) thì về nhịp cào thường, để kênh đã xóa không chiếm lượt của kênh khác.
  - Bỏ luật ba lô bị chặn thì dừng chờ admin. Lỗi cần chủ tài khoản (đăng nhập, xác minh) vẫn dừng nguồn ngay, trừ captcha của TikTok.
  - Facebook mặc định không còn mức 600 target mỗi ngày. Admin vẫn đặt lại được; mức cao hơn 600 chưa có số đo dài ngày.
  - Bỏ thông số `max_pause_minutes`. Số đã lưu của một thông số không còn dùng thì được bỏ qua, các số khác của nguồn đó vẫn giữ.
- Hạn chế: chỉ một server được chạy hàng đợi. Unique index một run mỗi nguồn vẫn chặn được cào trùng, nhưng hai server có thể mở hai trình duyệt trong cùng làn.

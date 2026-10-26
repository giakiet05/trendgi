# Các dấu vết tự động hóa của bộ cào TikTok

## Trạng thái quan sát

Module TikTok hiện có thể vượt bước xác minh thủ công và tìm thấy liên kết video từ trang tài khoản hoặc trang tìm kiếm. Tuy nhiên, bước mở trang chi tiết video vẫn có lúc nhận HTTP 403. Cùng một URL từng trả HTTP 200 ở một lượt chẩn đoán và HTTP 403 ở lượt sau, vì vậy chưa đủ bằng chứng để quy nguyên nhân cho riêng nhịp thao tác, địa chỉ IP, phiên đăng nhập hay dấu vết trình duyệt.

## Các dấu vết máy móc trong phiên bản hiện tại

- Trình duyệt luôn dùng locale `vi-VN` và viewport `1280x900`.
- Sau khi mở trang discovery, bộ cào luôn chờ đúng 4 giây.
- Con trỏ luôn được đưa tới tọa độ `(800, 650)`, mỗi lần cuộn đúng 1.200 pixel và luôn chờ đúng 2 giây.
- Mỗi video được mở trực tiếp bằng `page.goto()` thay vì đi theo liên kết từ trang discovery.
- Hai lượt mở chi tiết video luôn cách nhau đúng 1 giây.
- Hai target luôn cách nhau đúng 4 giây.
- Giới hạn mặc định 100 video cho một seed và 1.000 video cho một keyword có thể tạo tải lớn trong một poll.
- Lỗi điều hướng trước đây chỉ giữ mã lỗi mạng tổng quát; HTTP 403 không trở thành mã lỗi ổn định để circuit breaker xử lý.

## Giới hạn của biện pháp random

Random thời gian chờ và khoảng cuộn chỉ làm giảm nhịp lặp máy móc. TikTok còn có thể đánh giá tốc độ request, chuỗi điều hướng, trạng thái cookie và session, uy tín địa chỉ IP, dấu vết TLS hoặc dấu vết trình duyệt. Vì vậy không được coi random con trỏ hay delay là bằng chứng đã xử lý được cơ chế chống bot.

Hướng triển khai ưu tiên là controlled jitter có giới hạn, giảm số detail trong mỗi poll, dừng ngay khi nhận HTTP 403 hoặc 429 và ghi telemetry an toàn. Không tự động giải CAPTCHA, không retry dồn dập, không random fingerprint và không xoay proxy hàng loạt.

## Kết quả kiểm chứng ngày 26/10/2026

Live smoke dùng persistent profile, browser có giao diện, controlled jitter và giới hạn ba video. Sau khi người vận hành hoàn thành thanh trượt, discovery tìm đủ ba liên kết của `vtv24news`. Cả ba lần mở trang chi tiết đều thất bại với `ERR_HTTP_RESPONSE_CODE_FAILURE`; không có raw item nào được tạo và source health là `DOWN`.

Kết quả này bác bỏ giả thuyết rằng chỉ cần random nhịp thao tác là đủ xử lý lỗi truy cập. Chromium ném lỗi trước khi Playwright nhận được đối tượng HTTP response, nên circuit breaker phải xem `ERR_HTTP_RESPONSE_CODE_FAILURE` là access denial fatal trong bối cảnh detail navigation đã được chẩn đoán là HTTP 403. Bộ cào dừng toàn poll ở lần đầu gặp lỗi này và không tự retry.

## Thí nghiệm cô lập nguyên nhân

Các case được chạy trên cùng persistent profile và địa chỉ IP, không dùng `vtv24news`:

- Người vận hành click video từ profile `linhbarbie`: thành công.
- Playwright click cùng loại anchor từ DOM: thành công; TikTok chuyển route nội bộ bằng SPA và không tạo document request mới.
- Playwright gọi `page.goto()` trực tiếp tới chính URL video vừa click thành công: thất bại ngay với `ERR_HTTP_RESPONSE_CODE_FAILURE`.
- Sau SPA click, `__UNIVERSAL_DATA_FOR_REHYDRATION__` vẫn là bootstrap data của trang profile và không trở thành detail JSON mới, nên parser detail cũ không thể dùng với cách click.
- Response `GET /api/post/item_list/` khi mở profile đã chứa item đầy đủ của video hiển thị. Item có thể map và validate thành `RawPostEvent` bằng mapper hiện tại.
- Response `GET /api/search/item/full/` khi tìm kiếm cũng chứa item đầy đủ của video hiển thị và map thành `RawPostEvent` hợp lệ.

Kết luận: lỗi block gắn với direct document navigation tới URL detail bằng `page.goto()`, không phải một lệnh cấm tuyệt đối theo IP, browser, session hoặc riêng target `vtv24news`. Collector không cần mở từng trang detail. Hướng sửa là thu item trực tiếp từ response JSON của profile/search trong lúc discovery, sau đó validate và publish; chỉ giữ DOM anchor để đối chiếu identity và provenance khi cần.

## Triển khai response-driven collector ngày 26/10/2026

- Listener response được gắn trước khi điều hướng tới profile hoặc trang tìm kiếm.
- Profile chỉ nhận item từ đúng path `/api/post/item_list/`; search chỉ nhận item từ đúng path `/api/search/item/full/`.
- Payload chỉ được giữ khi có video ID dạng số, `author` và `video`; raw body và query parameter không được ghi log hoặc lưu ra file.
- DOM anchor vẫn quyết định danh sách, thứ tự và provenance. Item response phải khớp video ID trong DOM; mapper tiếp tục kiểm tra tác giả.
- Collector không còn gọi `page.goto()` cho từng video và đã loại bỏ delay giữa các detail request vì các request đó không còn tồn tại.
- HTTP 403 hoặc 429 từ item endpoint mở circuit breaker. Item thiếu hoặc không hợp lệ tạo kết quả `DETAILS_INCOMPLETE` nhưng vẫn giữ các item hợp lệ đã quan sát.
- Cấu hình controlled jitter chỉ còn áp dụng cho lần chờ đầu, thao tác cuộn và khoảng cách giữa các target.

Bộ test offline chạy trong Docker đã pass `59/59`. Các case mới bao phủ payload profile/search lồng nhau, traffic không liên quan, body không đọc được, HTTP 403/429, thiếu một item trong response, sai tác giả và xác nhận collector không điều hướng trực tiếp tới video detail.

Hai live smoke có giao diện sau đó đều hoàn tất sau bước xác minh thủ công:

- Poll `01a176ee-c6fc-77a5-9cbc-c570aaead431` thu đủ `3/3` video từ `@linhbarbie`; cả ba record có `item_surface=profile_item_list_api` và source health `HEALTHY`.
- Poll `01a176f0-3ae4-71b4-ae26-872121167bfc` thu đủ `3/3` video cho keyword `iphone duo`; cả ba record có `item_surface=search_item_full_api` và source health `HEALTHY`.
- Hai JSONL raw có tổng cộng sáu video ID khác nhau. Kafka `raw-tiktok` có end offset `6` sau hai poll; `source-health` có end offset `29`.

Kết quả xác nhận root cause thực dụng của lỗi đang sửa là direct document navigation tới detail, không phải mapper, Kafka hay target `vtv24news`. Response-driven collector tránh đúng request bị chặn và đã tạo artifact live hợp lệ. Kết quả này chưa chứng minh TikTok sẽ không thay đổi endpoint hoặc không yêu cầu xác minh lại.

## Large smoke ngày 26/10/2026

Poll `01a176f2-29fe-7055-8673-d15b19b1a552` chạy kết hợp `@linhbarbie` và keyword `iphone duo`, với giới hạn 25 item cho mỗi target. Poll hoàn tất `HEALTHY` và tạo 50 raw item:

- 25 item từ `profile_item_list_api` và 25 item từ `search_item_full_api`.
- 50 video ID duy nhất; nhánh keyword quan sát 25 tác giả khác nhau.
- Không item nào thiếu metrics hoặc `published_at`.
- Kafka `raw-tiktok` tăng từ end offset `6` lên `56`, đúng 50 message mới; `source-health` tăng từ `29` lên `30`.
- Không xuất hiện HTTP 403/429 và không có detail-document navigation. Profile đạt 25 item sau khoảng 7 giây; toàn combined poll hoàn tất trong khoảng 42 giây, bao gồm controlled delay giữa hai target.

Kết quả chứng minh collector xử lý ổn một lượt lớn hơn các smoke ba item trước đó. Đây vẫn là bounded smoke trên một profile và một keyword, chưa phải load test kéo dài hoặc bằng chứng về độ ổn định qua nhiều địa chỉ IP và nhiều phiên.

## All-seed và seed-to-keyword ngày 26/10/2026

`seeds.json` được mở rộng từ 2 lên 10 tài khoản để phủ tin tức, creator đại chúng, giáo dục, thể thao, ẩm thực, giải trí và làm đẹp. Tám tài khoản mới lấy từ danh sách đề cử Việt Nam do TikTok công bố trong năm 2026; việc thêm seed chỉ tạo tập quan sát, không phải đánh giá độ tin cậy biên tập.

Poll all-seed `01a176f5-4574-7105-88f2-adb3c2ff2f02` dùng trần 100 item cho mỗi seed:

- Hoàn tất `HEALTHY` với 975 raw item và 975 video ID duy nhất.
- `vtv24news` dừng ở 75 item do không có link mới; 9 seed còn lại đều đạt trần 100.
- Cả 10 seed đều truy cập được. Không item nào thiếu metrics hoặc `published_at`.
- TikTok yêu cầu một lần xác minh thủ công trước seed `minhreview99`; poll tiếp tục đúng persistent session sau khi người vận hành hoàn tất thanh trượt.

Phân tích 120 item được xuất bản trong 7 ngày gần nhất cho thấy hai candidate nổi bật:

- `iPhone Duo`: 17 video từ 3 seed độc lập, tổng snapshot khoảng 13,08 triệu views, gần nhất ngày 24/10/2026.
- `BIGBANG`: 5 video từ 2 seed độc lập, tổng snapshot khoảng 3,63 triệu views, gần nhất ngày 25/10/2026.

`iPhone Duo` được chọn vì có số item, số seed độc lập và tổng views cao hơn. Đây là tín hiệu chọn truy vấn, chưa phải kết luận trend của pipeline Processor.

Poll keyword `01a176fb-5c82-715f-bde8-79e09e8ae49d` dùng trần 1.000 item và dừng tự nhiên ở 341 vì không còn link mới:

- Hoàn tất `HEALTHY` với 341 video ID duy nhất từ 286 tác giả.
- 282 item được xuất bản trong 7 ngày gần nhất; 230 caption chứa đúng cụm `iPhone Duo`.
- Tổng snapshot views của 341 kết quả khoảng 269,98 triệu; không item nào thiếu metrics hoặc `published_at`.
- Kafka `raw-tiktok` tăng từ end offset 56 lên 1.372, đúng 975 + 341 message mới. `source-health` tăng từ 30 lên 32, tương ứng hai poll `HEALTHY`.

Hai poll xác nhận giới hạn độc lập 100/1.000 hoạt động đúng. Search không chạm trần 1.000 không có nghĩa TikTok chỉ tồn tại 341 video phù hợp; đó là số kết quả công khai quan sát được trong phiên cho tới khi sáu lần kiểm tra liên tiếp không xuất hiện link mới.

## BrowserRuntime sống theo service ngày 26/10/2026

TikTok API service hiện sở hữu một `PersistentBrowserRuntime` trên dedicated thread. Chromium persistent context, page và filesystem profile lock được tạo khi service startup, giữ nguyên qua nhiều poll độc lập và chỉ đóng khi service shutdown. Seed và keyword vẫn có poll ID, deadline, health, dedup và Kafka publication riêng.

Runtime không dùng idle timeout. Challenge, target failure hoặc poll timeout không đóng browser. Nếu Playwright disconnect thật sự, poll đang chạy thất bại, runtime đóng tài nguyên hỏng và poll kế tiếp mở lại Chromium từ cùng `.session`; poll lỗi không được tự retry.

Live verification dùng một API container và Chromium PID `517144`:

- Poll đầu gặp slider và hết thời gian chờ với `CHALLENGE_REQUIRED`; Chromium PID vẫn là `517144` và page challenge vẫn mở.
- Sau khi người vận hành xác minh thủ công, seed poll `01a17722-2354-7652-8cef-76f8fb3a92c6` hoàn tất 3/3 item, `HEALTHY`.
- Keyword poll độc lập `01a17723-14c1-7460-a548-868e1528da94` chạy sau đó, hoàn tất 3/3 item, `HEALTHY`.
- Chromium PID trước startup poll, sau seed poll và sau keyword poll đều là `517144`; không có browser restart giữa các poll.
- Kafka `raw-tiktok` tăng từ end offset 1.372 lên 1.378, đúng sáu message mới.

Bộ test offline tăng từ 59 lên 62 và pass toàn bộ trong Docker. Regression tests xác nhận cùng page/thread được dùng qua nhiều operation, challenge không đóng context, hai poll seed/keyword độc lập dùng chung runtime page, API startup/shutdown sở hữu browser lifecycle và browser disconnect chỉ được phục hồi ở poll kế tiếp.

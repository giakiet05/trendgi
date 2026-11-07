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

## Search Top và Video khác nhau ngày 04/11/2026

Trong đợt cào keyword, tab Video hiển thị “Không tìm thấy kết quả dành cho…” với HTTP 200 và application code 2483. Nghỉ khoảng 275 giây, thay tab trong cùng context và giải CAPTCHA thủ công chưa làm Video có kết quả trở lại. Cùng browser của scraper, người vận hành tự search cùng keyword ở Top thì có kết quả, nhưng chuyển sang Video lại rỗng. Vì vậy chưa có căn cứ kết luận toàn phiên hoặc toàn bộ search bị rate limit; cần phân biệt surface.

Theo lựa chọn của người vận hành, keyword chuyển sang Top (`/search`) và chỉ lấy item có dữ liệu video từ `/api/search/general/full/`, đối chiếu với link `/video/` trên trang. Bỏ card tài khoản và ảnh; event ghi `discovery_surface=search_top_web`, `item_surface=search_general_full_api`. Thứ tự và độ phủ của Top khác Video, cần giữ nhãn này khi phân tích dataset. Env `TIKTOK_KEYWORD_SEARCH_SURFACE=video` cho phép kiểm tra đường cũ, không tự chuyển surface trong một target.

109 test Docker pass, bao gồm fixture Chromium thực với response Top lồng nhiều loại card, kiểm tra chỉ video được publish và đúng provenance. Đây là kiểm thử cô lập; bằng chứng cào thật được ghi riêng theo poll.

Poll Top `01a1a4e0-8b5c-71c5-a1c7-bde539421983`, giới hạn 3 video/keyword:

- `phòng gym california`: response HTTP 200/code 0 có 15 item, collector lấy 3 video đúng giới hạn. Kafka tăng 8010 → 8013; cả 3 record đúng provenance Top, 3 ảnh trong MinIO được đọc lại và đối chiếu kích thước/SHA-256.
- `giá vàng`: trang có 3 link video, nhưng response general trả HTTP 200/code 203 và collector không chấp nhận item. Bộ lọc status chạy trước parser nên lượt đó chưa xác nhận payload thực sự không có item. Target báo `DETAILS_INCOMPLETE`, không publish record suy đoán. Poll tổng thể `COMPLETED/DEGRADED`, giữ đủ 3 item và ảnh của target còn lại.
- Lượt thử lại riêng `giá vàng`, poll `01a1a4e3-7b94-73e8-99a6-ec79be47cc64`, lặp lại code 203 và 0 item. Kafka giữ offset 8013; poll `COMPLETED/DOWN`. Dừng retry sau hai lần thất bại, chưa thêm workaround.

Đã deploy image Top và giữ cửa sổ Chromium phục vụ xác minh thủ công. Chưa chạy lại toàn bộ keyword. Data dựng sẵn trong HTML hoặc response khác là hướng cần kiểm tra tiếp, chưa được xác nhận hay tích hợp; hiện không kết luận ý nghĩa của code 203.


### Chẩn đoán lại sau khi mở phiên lúc 13:34 ngày 04/11

CAPTCHA được xác minh thủ công. Hai lượt chẩn đoán chỉ đọc trang, không publish Kafka:

- Lượt đầu, request giá vàng không đọc được body và chưa có link; California sau xác minh có 15 candidate trong response general, 12 ID khớp link trên trang.
- Lượt sau dùng California làm đối chứng rồi đến giá vàng trong cùng context: cả hai trả code 0. California có 15 candidate, giá vàng có hai response với 14 và 12 candidate. Mỗi nhóm có 12 ID khớp link trên trang; chưa tái hiện được code 203.
- JSON `__UNIVERSAL_DATA_FOR_REHYDRATION__` được kiểm tra không chứa candidate item; không quan sát thấy `SIGI_STATE` hay `__NEXT_DATA__` cấp item trong hai trang này. Chưa có căn cứ thêm parser hydration hoặc đổi endpoint.

Bổ sung `response_candidate_count` trước khi lọc application code, tách khỏi `response_item_count` là tổng item đã chấp nhận trong target. Counter mới ghi số candidate của response gần nhất; null khi chưa đọc được JSON, 0 khi đã đọc mà không có candidate. Response code khác 0 vẫn bị từ chối. Không ghi raw payload, nội dung bài, cookie hay request URL. Test Docker: 110 TikTok pass; shared 44 pass, 2 integration test không chạy lại. Kết quả này chưa chứng minh nguyên nhân code 203 hay độ ổn định dài hạn.


Lượt xác minh trên image đã cập nhật lúc 13:41–13:42, poll `01a1a54a-9c2d-735c-9bf1-b6e6fa8ae589`: giá vàng 3 video, California 3 video; `COMPLETED/HEALTHY`, 0 target lỗi, 6 item và 6 ảnh stored. Đã đọc lại cả 6 Kafka record, kiểm tra contract/provenance Top và SHA-256/kích thước của cả 6 ảnh trong MinIO. Kafka tăng 8013 → 8019; service tiếp tục chạy healthy. Bằng chứng: `apps/scraper/tiktok/tmp/01a1a54a-9c2d-735c-9bf1-b6e6fa8ae589/verification.json`. Không chạy lại toàn bộ keyword. Code 203 chưa tái hiện, nguyên nhân chưa được xác định; không coi lượt thành công này là bằng chứng đã sửa dứt điểm lỗi đó.


## Thử một keyword với limit 1.000 và kiểm tra đăng nhập

Ngày 04/11/2026, keyword `giá vàng`, poll `01a1a558-c782-71f1-971b-372393fcc9da`: limit 1.000, target budget 3.600 giây, poll budget 4.500 giây; chỉ override command thử nghiệm, không đổi cấu hình đã lưu. Chạy 13:57:01–13:58:46, kết thúc `HEALTHY` với 97 video và 97 ảnh, 0 lỗi ảnh. Kafka tăng 8019 → 8116; toàn bộ 97 record đã kiểm tra contract/provenance và 97 object MinIO được đọc lại, đối chiếu kích thước/SHA-256. Dừng do `NO_NEW_LINKS_OBSERVED`, không phải timeout.

So sánh trường dữ liệu: 97 item Top mới và 100 item Video cũ (schema v2, Kafka offset bắt đầu 5019). Cả hai mẫu đều có caption, ngày đăng, ID/tên tác giả, followers, thumbnail, thời lượng, views/likes/comments/shares/saves ở 100% record. Hashtag có ở 88/97 Top và 85/100 Video; hai mẫu không cùng video hay cùng thời điểm nên không suy ra chênh lệch này do surface. Kết quả cho thấy các trường hệ thống đang lưu không bị hụt trong mẫu Top; chưa chứng minh hai surface có cùng độ phủ hay mọi trường thô giống nhau.

Lượt chẩn đoán chỉ đọc sau poll, cùng profile và cùng keyword:

- Top không đăng nhập: 105 ID video khớp response; cursor lần lượt 12 → 24 → … → 108. Response cuối HTTP 200/code 0, `has_more=0`. Vùng MAIN cuộn tới đáy: scrollTop 11.907, scrollHeight 12.807, viewport 900. Không có trang tiếp theo được cấp trong lượt này; không phải bằng chứng giới hạn cố định 100 cho mọi keyword/phiên. 105 ở đây không được publish, tách khỏi 97 video của poll.
- Video: 0 video, hiển thị màn hình rỗng, endpoint `/api/search/item/full/` trả HTTP 200, 156 byte, code 2483. Probe không ghi nhận thông báo yêu cầu đăng nhập khớp các mẫu text đã kiểm tra; không trình bày câu chữ của nguồn ngoài như thông báo đọc được ở máy này.

Đối chiếu nguồn gốc:

1. [Douyin_TikTok_Download_API v5.1.10](https://github.com/Evil0ctal/Douyin_TikTok_Download_API/releases/tag/v5.1.10) báo cáo từ 02/11/2026 guest post-search bị từ chối với 2483 và thông báo yêu cầu đăng nhập. Đây là ghi nhận của dự án, không phải contract TikTok chính thức.
2. [OpenBiliClaw](https://github.com/whiteguo233/OpenBiliClaw/blob/main/docs/modules/tiktok.md) ghi nhận riêng `/api/search/item/full/` bị hạn chế cho guest và có hỗ trợ kiểm chứng search sau đăng nhập. Môi trường của họ khác máy này; không suy ra hạn mức sau đăng nhập.
3. [opentok](https://github.com/caixax/opentok/blob/main/docs/TIKTOK-API.md) ghi nhận body rỗng cũng có thể do CAPTCHA. Không đồng nhất mọi HTTP 200 rỗng với login hoặc rate limit.
4. [Tiktok-Api](https://github.com/sangzun-han/Tiktok-Api/blob/main/README.md) ghi nhận general-search có thể trả code 203 với kết quả bình thường. Đây là đầu mối rằng bộ lọc mọi code khác 0 của collector có thể bỏ data hợp lệ; chưa tái hiện được payload 203 tại máy này nên chưa đổi chính sách chấp nhận code trong đợt research.

Kết luận hiện tại: bằng chứng nghiêng mạnh về yêu cầu đăng nhập của tab Video; cần đối chứng trước/sau đăng nhập trong cùng profile để xác nhận. Tăng timeout không buộc Top cấp thêm kết quả sau `has_more=0`. Metadata mỗi video và độ phủ tập video là hai vấn đề khác nhau. Đối chứng sau đăng nhập đã được thực hiện, kết quả ở phần tiếp theo.

Bằng chứng runtime nằm trong `apps/scraper/tiktok/tmp/01a1a558-c782-71f1-971b-372393fcc9da/`: `verification.json`, `video-field-baseline.json`, `surface-comparison.json`.


### Đối chứng Video sau đăng nhập, 14:10–14:17 ngày 04/11

Người vận hành xác nhận đã đăng nhập thủ công trong Chromium của scraper. Tạm override `TIKTOK_KEYWORD_SEARCH_SURFACE=video` bằng Compose file ở `/tmp`, giữ cùng profile và cùng keyword `giá vàng`; không sửa `.env`, backend hay config đã lưu. Poll `01a1a565-6815-750b-8613-981dac95d921` dùng limit 1.000, target budget 3.600 giây, poll budget 4.500 giây.

Kết quả thực tế sau 6 phút 18 giây: `COMPLETED/HEALTHY`, 342 video duy nhất, 342 ảnh stored, 0 target lỗi và 0 lỗi ảnh. Kafka tăng 8116 → 8458. Đã đọc lại đủ 342 record, validate contract và provenance `search_video_web`/`search_item_full_api`, đồng thời kiểm tra kích thước/SHA-256 của cả 342 object MinIO. Có một CAPTCHA lúc 14:12:34, người vận hành giải xong lúc 14:12:54; collector giữ nguyên 189 item trước đó và tiếp tục sau khoảng nghỉ phục hồi.

Lượt này dừng vì `NO_NEW_LINKS_OBSERVED`, không phải timeout hay đạt limit; không suy ra TikTok không còn video hoặc có giới hạn cố định 342/350. Response cuối HTTP 200/code 0, capture có tổng 343 candidate, collector thu 342 video đối chiếu được với DOM. Chưa đo `has_more` của lượt Video này, nên không mô tả nguyên nhân dừng như bằng chứng server đã hết kết quả.

Bằng chứng trước/sau đăng nhập: trước đó Video cùng keyword trả 2483 và 0 item; sau đăng nhập Video trả code 0 và thu được 342 item. Đây là bằng chứng mạnh rằng yêu cầu đăng nhập là nguyên nhân của case Video không có kết quả đang điều tra; không khẳng định mọi lỗi rỗng của TikTok đều do đăng nhập. CAPTCHA vẫn có thể xuất hiện khi đã đăng nhập.

So sánh 97 Top trước đăng nhập và 342 Video sau đăng nhập: 83 video chung ID; cả 83 có caption, ngày đăng, ID tác giả và thời lượng giống nhau. Tất cả 342 record Video đều có các trường chính và năm bộ đếm tương tác; hashtag có ở 318 record. Video có 259 ID ngoài tập Top và Top có 14 ID ngoài tập Video. Đây không phải so sánh chỉ thay surface vì trạng thái đăng nhập và thời điểm cũng thay đổi; chưa đo Top sau đăng nhập và không kết luận Video là tập bao trùm Top.

Đã kết thúc thử nghiệm và khôi phục cấu hình Top ban đầu, giữ profile đăng nhập; chưa đổi mặc định lâu dài hay chạy toàn bộ keywords. Bằng chứng: `apps/scraper/tiktok/tmp/01a1a565-6815-750b-8613-981dac95d921/verification.json` và `target-outcomes.jsonl`.

# Ghi chú tích hợp Meta App và Threads API

## 1. Mục đích

Tài liệu này tổng hợp các thông tin cần thiết để thử nghiệm khả năng thu thập bài viết Threads công khai bằng API chính thức của Meta. Phạm vi hiện tại chỉ gồm Threads; không triển khai thu thập Facebook hoặc Instagram.

Mục tiêu của thử nghiệm là trả lời các câu hỏi sau:

- Meta App có thể xác thực và gọi Threads API hay không.
- App có thể đọc bài của chính tài khoản đã cấp quyền hay không.
- App có thể đọc bài từ các tài khoản công khai được chọn trước hay không.
- App có thể tìm bài công khai theo từ khóa hay không.
- Quyền truy cập, phân trang và hạn mức thực tế có phù hợp với lịch thu thập của worker hay không.

## 2. Meta App là gì?

Meta App là hồ sơ định danh của phần mềm trên Meta for Developers. Meta App không phải là API và không tự chứa dữ liệu mạng xã hội. Nó giúp Meta xác định ứng dụng nào đang gọi API, ai quản trị ứng dụng, người dùng nào đã cấp quyền và ứng dụng được phép thực hiện những hành động nào.

Một Meta App quản lý các thành phần chính sau:

- App ID: mã định danh công khai của ứng dụng.
- App Secret: bí mật dùng để chứng minh danh tính ứng dụng ở phía máy chủ.
- Redirect URI: địa chỉ Meta chuyển người dùng về sau khi hoàn tất xác thực.
- Vai trò phát triển: quản trị viên, lập trình viên và tester được phép sử dụng app trong chế độ phát triển.
- Chế độ hoạt động: Development hoặc Live.
- Use case và sản phẩm API: Threads API, Instagram API, Facebook Login, Pages API, Marketing API và các sản phẩm khác.
- Các quyền đã được cấp và trạng thái App Review.

App được tạo cho thử nghiệm này sử dụng use case `Access the Threads API`. Việc bật Threads API không tự động cấp quyền truy cập Facebook hoặc Instagram. Mỗi nền tảng có endpoint, quyền, luồng cấp token, quota và quy trình xét duyệt riêng.

## 3. Quan hệ giữa Meta App, Threads API và access token

Ba khái niệm có vai trò khác nhau:

```text
Meta App
  └── bật use case Threads API
        └── Threads user đồng ý cấp các quyền threads_*
              └── Meta phát hành Threads User Access Token
                    └── app dùng token gọi graph.threads.net
```

- Meta App là danh tính và cấu hình của phần mềm.
- Threads API là tập endpoint dành cho dữ liệu và hành động trên Threads.
- Threads User Access Token đại diện cho quan hệ giữa Meta App, tài khoản Threads đã xác thực và các quyền mà người dùng đã cấp.

Threads User Access Token không phải token dùng chung cho toàn bộ hệ sinh thái Meta. Token được tạo bằng luồng Threads dùng với `https://graph.threads.net` và chỉ có các quyền `threads_*` đã được cấp. Nó không mặc nhiên gọi được Facebook Pages API hoặc Instagram API.

App Access Token được tạo từ App ID và App Secret đại diện cho chính ứng dụng. Nó được dùng cho một số thao tác cấp ứng dụng như kiểm tra token, nhưng không thay thế Threads User Access Token khi đọc dữ liệu hoặc hành động thay mặt người dùng Threads.

## 4. Luồng OAuth của Threads

Luồng xác thực gồm bốn giai đoạn:

```text
Người dùng đăng nhập và cấp quyền
                ↓
        authorization code
                ↓ đổi một lần
       short-lived access token
                ↓ đổi tiếp
        long-lived access token
                ↓
         gọi Threads API
```

### 4.1. Authorization code

App chuyển người dùng đến cửa sổ xác thực của Threads cùng App ID, redirect URI và danh sách quyền cần xin. Sau khi người dùng đồng ý, Meta chuyển trình duyệt về redirect URI và gắn `code` vào query string:

```text
https://example.com/callback?code=<AUTHORIZATION_CODE>
```

Authorization code là mã tạm thời dùng một lần. Nó chưa dùng trực tiếp để gọi endpoint dữ liệu. App phải đổi code lấy short-lived token bằng endpoint:

```http
POST https://graph.threads.net/oauth/access_token
```

Yêu cầu đổi code gồm `client_id`, `client_secret`, `code`, `grant_type=authorization_code` và `redirect_uri`. Redirect URI phải giống chính xác giá trị đã dùng khi mở cửa sổ xác thực.

### 4.2. Short-lived access token

Meta trả về token ngắn hạn và Threads user ID:

```json
{
  "access_token": "<SHORT_LIVED_TOKEN>",
  "user_id": "<THREADS_USER_ID>"
}
```

Token này có thể gọi API nhưng phù hợp chủ yếu cho bước xác minh OAuth hoặc đổi sang long-lived token.

### 4.3. Long-lived access token

Short-lived token được đổi sang long-lived token bằng endpoint:

```http
GET https://graph.threads.net/access_token
    ?grant_type=th_exchange_token
    &client_secret=<APP_SECRET>
    &access_token=<SHORT_LIVED_TOKEN>
```

Phản hồi có dạng:

```json
{
  "access_token": "<LONG_LIVED_TOKEN>",
  "token_type": "bearer",
  "expires_in": 5184000
}
```

Giá trị `5184000` tương đương 60 ngày. Worker chạy định kỳ nên sử dụng long-lived token thay vì short-lived token.

### 4.4. Làm mới token

Long-lived token còn hiệu lực có thể được làm mới bằng:

```http
GET https://graph.threads.net/refresh_access_token
    ?grant_type=th_refresh_token
    &access_token=<LONG_LIVED_TOKEN>
```

Không nên chờ token hết hạn hoàn toàn mới làm mới. Nếu token không còn hợp lệ, người dùng có thể phải thực hiện lại luồng đăng nhập và cấp quyền.

## 5. Quyền truy cập cần quan tâm

Các quyền cụ thể phụ thuộc endpoint và trạng thái App Review. Những quyền liên quan trực tiếp đến thử nghiệm gồm:

| Quyền | Mục đích |
| --- | --- |
| `threads_basic` | Đọc thông tin cơ bản và làm nền cho luồng token |
| `threads_profile_discovery` | Tra cứu profile công khai và bài của profile công khai |
| `threads_keyword_search` | Tìm bài Threads theo từ khóa hoặc thẻ chủ đề |

Các quyền đăng bài, quản lý reply hoặc đọc insights không cần thiết cho mục tiêu thử nghiệm thu thập dữ liệu hiện tại.

Trong chế độ Development hoặc khi chưa được cấp quyền nâng cao, app thường chỉ hoạt động đầy đủ với tài khoản có vai trò trong app hoặc với phạm vi dữ liệu thử nghiệm mà Meta cho phép. Việc `/me` hoạt động không chứng minh rằng app đã được phép đọc mọi profile công khai. Khả năng đọc dữ liệu công khai cần được xác minh bằng token thật và đúng trạng thái App Review.

## 6. Endpoint phục vụ thử nghiệm thu thập

### 6.1. Đọc thông tin tài khoản đã cấp quyền

```http
GET /me
```

Endpoint này được dùng đầu tiên để xác nhận token hợp lệ, đúng Threads user và có quyền cơ bản.

### 6.2. Đọc bài của tài khoản đã cấp quyền

```http
GET /me/threads
```

Endpoint trả danh sách bài của tài khoản đã xác thực. Nó giúp kiểm tra phần gọi API, giải mã JSON và phân trang trước khi thử dữ liệu công khai.

### 6.3. Tra cứu profile công khai

```http
GET /profile_lookup?username=<USERNAME>
```

Endpoint tra cứu theo username chính xác. Đây là tra cứu profile đã biết, không phải công cụ tìm kiếm tài khoản theo nội dung hoặc mô tả.

### 6.4. Đọc bài của profile công khai

```http
GET /profile_posts?username=<USERNAME>&fields=<FIELDS>
```

Endpoint này phù hợp nhất với chiến lược thu thập mục tiêu của đề tài: cấu hình trước danh sách tài khoản công khai có nội dung sôi động, định kỳ lấy bài mới và loại trùng theo ID.

Khả năng truy cập profile công khai phụ thuộc quyền, App Review và các hạn chế hiện hành của Meta. Thử nghiệm phải dùng cả tài khoản Meta mẫu và một số tài khoản mục tiêu thực tế để tránh kết luận sai từ dữ liệu demo.

### 6.5. Tìm bài theo từ khóa

```http
GET /keyword_search
    ?q=<KEYWORD>
    &search_type=RECENT
    &limit=100
```

Các tham số đáng chú ý:

| Tham số | Ý nghĩa |
| --- | --- |
| `q` | Từ khóa cần tìm |
| `search_type` | `TOP` hoặc `RECENT` |
| `search_mode` | `KEYWORD` hoặc `TAG` |
| `media_type` | Lọc bài văn bản, ảnh hoặc video |
| `since`, `until` | Giới hạn thời gian |
| `author_username` | Chỉ lấy bài của username cụ thể |
| `limit` | Mặc định 25, tối đa 100 kết quả |

Nếu app chưa được phê duyệt quyền `threads_keyword_search`, kết quả tìm kiếm có thể chỉ bao gồm bài của chính tài khoản đã xác thực. Một phản hồi HTTP thành công không đồng nghĩa app đã tìm được toàn bộ nội dung công khai.

## 7. Rate limit và quota

Threads API áp dụng nhiều lớp quota độc lập. Giới hạn đăng bài không phải giới hạn đọc dữ liệu.

| Loại quota | Giới hạn công bố | Phạm vi |
| --- | ---: | --- |
| Tổng ngân sách API call | `4.800 × impressions` | Cặp app và tài khoản trong cửa sổ 24 giờ trượt |
| Mức sàn tổng API call | 48.000 call/24 giờ | Meta dùng tối thiểu 10 impressions khi tính công thức |
| Tìm bài theo từ khóa | 2.200 query/24 giờ | Mỗi Threads user, cộng dồn giữa các app |
| Tra cứu profile công khai | 1.000 request/24 giờ | Mỗi Threads user |
| Đăng bài qua API | 250 bài/24 giờ | Mỗi Threads profile |
| Đăng reply | 1.000 reply/24 giờ | Mỗi Threads profile |
| Xóa bài | 100 lần/24 giờ | Mỗi Threads profile |
| Tìm location | 500 query/24 giờ | Mỗi Threads profile |

Các quota dùng cửa sổ trượt, không reset đồng loạt lúc 00:00. Với keyword search, truy vấn lặp lại vẫn tiêu thụ quota; truy vấn không có kết quả không tiêu thụ quota theo tài liệu hiện hành.

Quota đăng bài có thể được kiểm tra bằng:

```http
GET /me/threads_publishing_limit
    ?fields=quota_usage,config,reply_quota_usage,reply_config
```

Đối với tổng ngân sách API call, cần ghi nhận response header `X-Business-Use-Case-Usage`. Các trường cần theo dõi gồm `call_count`, `total_cputime`, `total_time` và `estimated_time_to_regain_access`. Những giá trị phần trăm tiến gần 100 cho biết ứng dụng sắp bị giới hạn.

Không nên hardcode quota vào worker. Worker cần đọc cấu hình quota khi API cung cấp, xử lý HTTP 429, tôn trọng thời gian chờ, áp dụng exponential backoff có giới hạn và tránh retry đồng loạt.

## 8. Đánh giá ban đầu cho Threads worker

Threads API có thể là nguồn chính cho worker nếu thử nghiệm xác nhận ba điều kiện:

1. App được cấp quyền đọc bài từ các profile công khai mục tiêu.
2. Endpoint trả đủ nội dung, mốc thời gian, định danh và phân trang để loại trùng và cập nhật gia tăng.
3. Quota thực tế đáp ứng số tài khoản và chu kỳ thu thập dự kiến.

`profile_posts` là hướng ưu tiên vì phù hợp với chiến lược thu thập danh sách tài khoản biết trước. `keyword_search` có thể bổ sung dữ liệu theo chủ đề nhưng không nên được xem là cơ chế vét toàn bộ cuộc thảo luận: kết quả chịu xếp hạng của Meta, giới hạn số bản ghi và điều kiện App Review.

Ví dụ, nếu theo dõi 100 tài khoản và gọi mỗi 30 phút, worker tạo 4.800 lượt gọi mỗi ngày. Tổng này thấp hơn mức sàn tổng call, nhưng có thể xung đột với quota riêng của nhóm endpoint profile. Vì vậy thử nghiệm phải đo cách `/profile_posts` tác động đến quota thay vì suy luận chỉ từ công thức tổng.

## 9. Kế hoạch thử nghiệm tối thiểu

Thử nghiệm tại `apps/experiments/threads/` nên thực hiện tuần tự:

1. Tạo Meta App với use case `Access the Threads API`.
2. Cấu hình redirect URI và tài khoản có vai trò tester/developer.
3. Xin tối thiểu `threads_basic`; bổ sung quyền discovery và keyword search khi cần.
4. Lấy authorization code, đổi sang short-lived token rồi long-lived token.
5. Gọi `/me` để kiểm tra token và tài khoản.
6. Gọi `/me/threads` để kiểm tra đọc bài của chính tài khoản.
7. Gọi `/profile_lookup` và `/profile_posts` với profile công khai mẫu.
8. Gọi `/profile_posts` với profile mục tiêu thực tế.
9. Gọi `/keyword_search` trước và sau khi có quyền được phê duyệt để so sánh phạm vi kết quả.
10. Ghi nhận status code, error code, header quota, số bản ghi, cursor phân trang và thời gian phản hồi.

Kết quả cần phân biệt rõ:

- Endpoint không được cấp quyền.
- App chỉ có Standard Access hoặc đang ở Development mode.
- Profile không đủ điều kiện trả dữ liệu.
- Không có bài mới.
- Query bị Meta hạn chế nội dung.
- Quota đã cạn hoặc request bị throttling.

## 10. Bảo mật

Các giá trị sau là bí mật và không được commit, ghi log hoặc gửi qua chat:

- App Secret.
- Authorization code.
- Short-lived access token.
- Long-lived access token.

Experiment phải đọc token từ biến môi trường. File `.env` thực tế không được đưa vào Git; repository chỉ được chứa `.env.example` với tên biến và giá trị giả. Log chỉ được ghi trạng thái token, thời điểm hết hạn hoặc fingerprint đã che, không ghi token nguyên văn.

## 11. Nguồn tham khảo chính thức

- [Threads API Overview](https://developers.facebook.com/documentation/threads/overview)
- [Threads API Get Started](https://developers.facebook.com/documentation/threads/get-started)
- [Threads API trên Postman của Meta](https://www.postman.com/meta/threads/collection/dht3nzz/threads-api)
- [Yêu cầu tìm bài Threads](https://www.postman.com/meta/threads/request/m9j4i2x/search-for-threads-posts)
- [Yêu cầu lấy bài của profile công khai](https://www.postman.com/meta/threads/request/34203612-116161fc-75af-4a09-a972-66d6f64ddb10)
- [Yêu cầu kiểm tra publishing quota](https://www.postman.com/meta/threads/request/w3x0n4g/retrieve-publishing-quota-limit)

Thông số API và quota có thể được Meta thay đổi. Trước khi triển khai worker chính thức, cần đối chiếu lại tài liệu, kiểm tra changelog và xác minh bằng response thực tế của app.

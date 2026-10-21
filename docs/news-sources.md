# Danh mục nguồn báo cho tầng thu thập dữ liệu

## 1. Mục đích và phạm vi

Tài liệu này tổng hợp các nguồn báo và trang tin có thể xem xét cho tầng thu thập RSS của hệ thống. Danh sách phục vụ thiết kế và thử nghiệm kỹ thuật, không phải bảng xếp hạng độ uy tín hoặc danh mục pháp lý đầy đủ của cơ quan báo chí Việt Nam.

Bài tổng hợp của MIC Creative được dùng làm nguồn khởi đầu để tìm các tên báo phổ biến. Trạng thái RSS trong tài liệu được kiểm tra trực tiếp trên website của từng nguồn ngày 19/10/2026. Một endpoint hoạt động tại thời điểm kiểm tra không đồng nghĩa nó sẽ ổn định lâu dài; mỗi nguồn vẫn phải có health check và lần chạy mẫu trước khi đưa vào lịch thu thập.

Quy trình tìm và xác minh RSS cho một nguồn gồm:

1. Tìm kiếm chính xác theo mẫu `tên báo + RSS` thay vì chỉ suy đoán các đường dẫn như `/rss` hoặc `/rss/home.rss`.
2. Ưu tiên kết quả thuộc domain chính thức, sau đó kiểm tra đó là RSS của toàn báo, một chuyên trang, nguồn lưu trữ hay trang đã ngừng cập nhật.
3. Mở trang danh mục, lấy các URL feed được chính nguồn công bố và kiểm tra kiểu nội dung phản hồi khi endpoint truy cập được.
4. Chỉ đánh dấu nguồn có RSS khi xác định được publisher, phạm vi nội dung và trạng thái hiện tại. Việc bật lịch thu thập vẫn cần lần chạy mẫu theo mục 7.

## 2. Các quyết định thu thập đã chốt

### 2.1. Xử lý thời gian của Tuổi Trẻ

Tuổi Trẻ sử dụng giờ Việt Nam nhưng `pubDate` trong RSS có thể không ghi timezone. Scraper được phép áp dụng cấu hình nguồn `Asia/Ho_Chi_Minh` cho riêng Tuổi Trẻ, sau đó chuyển kết quả sang UTC để ghi vào `published_at`.

Đây là quy tắc parser theo nguồn đã được xác nhận, không phải default value áp dụng cho mọi dữ liệu thiếu. Hệ thống vẫn phải giữ `pub_date_raw` và ghi rõ nguồn chuyển đổi, chẳng hạn `rss_pub_date_with_source_timezone`, để có thể audit.

### 2.2. Chuẩn hóa HTML entity

Scraper phải giải mã HTML entity trong các field chuẩn hóa như `content.title` và `content.text` trước khi gửi event vào Kafka. Đây là bước sửa biểu diễn ký tự xác định được, không phải làm sạch theo nghiệp vụ hoặc làm mất thông tin.

Giá trị RSS ban đầu vẫn được giữ trong `source_specific.rss.observations`. Ví dụ:

```text
Raw title:   Kinh tế ph&aacute;t triển
Clean title: Kinh tế phát triển
```

Nhờ đó consumer không phải lặp lại cùng một thao tác kỹ thuật và dữ liệu đưa vào embedding không chứa các token như `aacute` hoặc `ograve`.

### 2.3. Không cân bằng nguồn trong scraper

Scraper thu thập toàn bộ item mà các feed đang công bố, sau đó loại trùng theo định danh bài. Scraper không sampling, giới hạn số bài theo báo hoặc loại bài cũ chỉ để làm đều số lượng giữa các nguồn.

Preprocessing chịu trách nhiệm:

- chọn observation window bằng `published_at`;
- loại record không đủ điều kiện cho phép tính cụ thể;
- chuẩn hóa nội dung còn lại;
- nhận diện bài sao chép hoặc bài tương đương về ngữ nghĩa;
- tạo tập dữ liệu đầu vào cho clustering.

Số bài của một báo lớn hơn chưa đủ để kết luận nguồn đó chi phối kết quả. Ảnh hưởng còn phụ thuộc topic, thời gian, mật độ cụm, độ trùng nội dung và thuật toán sử dụng. Phân bố theo nguồn cần được quan sát ở bước preprocessing và đánh giá mô hình, không được sửa trước bằng cách làm mất raw data.

### 2.4. Loại các nguồn đã chuyển dữ liệu sang Tuổi Trẻ

Từ ngày 01/07/2026, Tuổi Trẻ tiếp nhận và vận hành hệ thống dữ liệu của Người Lao Động, Pháp Luật TP.HCM, Phụ Nữ TP.HCM, Tạp chí Du lịch TP.HCM, Tạp chí Khoa học Phổ thông, Tạp chí Giáo dục TP.HCM và Tạp chí Kinh tế Sài Gòn.

Các nguồn này không được cấu hình thành publisher active độc lập. Những namespace như `/nld/` và `/plo/` trên domain Tuổi Trẻ là dữ liệu lịch sử; scraper chỉ thu thập RSS chính của Tuổi Trẻ. Bài cũ trước thời điểm chuyển đổi không còn thuộc observation window hiện tại và không được dùng để tăng số channel độc lập.

## 3. Các nguồn đã xác minh RSS

Các trạng thái dưới đây chỉ xác nhận khả năng truy cập kỹ thuật tại ngày kiểm tra.

| Nguồn | Phạm vi nội dung | Website | RSS đã xác minh | Trạng thái và lưu ý |
| --- | --- | --- | --- | --- |
| VnExpress | Tin tức tổng hợp | https://vnexpress.net/ | https://vnexpress.net/rss | Đã chạy experiment; phát hiện 22 feed từ trang danh mục. |
| Tuổi Trẻ | Tin tức tổng hợp | https://tuoitre.vn/ | https://tuoitre.vn/rss.htm | Đã chạy experiment; phát hiện 19 feed; parser cần timezone `Asia/Ho_Chi_Minh`. |
| Thanh Niên | Tin tức tổng hợp | https://thanhnien.vn/ | https://thanhnien.vn/rss.html | Đã chạy experiment; phát hiện 167 feed, trong đó 3 feed trả HTTP 404 tại lần kiểm tra. |
| Dân Trí | Tin tức tổng hợp | https://dantri.com.vn/ | https://dantri.com.vn/rss.htm | Có trang danh mục RSS công khai với nhiều feed chuyên mục. |
| Tiền Phong | Tin tức tổng hợp | https://tienphong.vn/ | https://tienphong.vn/rss/home.rss | Feed trang chủ trả XML; trang `rss.html` tồn tại nhưng cần adapter discovery riêng. |
| Nhân Dân | Chính trị, thời sự và xã hội | https://nhandan.vn/ | https://nhandan.vn/rss/home.rss | Feed trực tiếp hoạt động; phản hồi có nén gzip. |
| Quân đội nhân dân | Chính trị, quốc phòng và an ninh | https://www.qdnd.vn/ | https://www.qdnd.vn/rss | Có trang danh mục RSS chính thức với feed trang chủ và nhiều feed chuyên mục; client tự động có thể cần xử lý hành vi redirect riêng. |
| VietnamPlus | Tin tức tổng hợp của Thông tấn xã Việt Nam | https://www.vietnamplus.vn/ | https://www.vietnamplus.vn/rss/home.rss | Feed trực tiếp hoạt động; phản hồi có nén gzip. |
| VietNamNet | Tin tức tổng hợp | https://vietnamnet.vn/ | https://vietnamnet.vn/home.rss | Feed trang chủ hiện hành trả XML. Trang danh mục trên `vnn.vietnamnet.vn` thuộc hệ thống cũ và không được dùng để phát hiện feed hiện tại. |
| Infonet | Đời sống, thị trường và xã hội | https://infonet.vietnamnet.vn/ | https://infonet.vietnamnet.vn/rss | Chuyên trang của Báo điện tử VietNamNet; có 8 feed công khai. Không xem đây là RSS của toàn bộ VietNamNet. |
| Bnews | Kinh tế và chính sách | https://bnews.vn/ | https://bnews.vn/rss.html | Có trang danh mục RSS công khai. |
| VnEconomy | Kinh tế, tài chính và doanh nghiệp | https://vneconomy.vn/ | https://vneconomy.vn/rss.html | Có trang danh mục RSS chính thức với nhiều feed chuyên mục. |
| VOV | Tin tức tổng hợp và phát thanh | https://vov.vn/ | https://vov.vn/rss/ | Endpoint trả RSS XML trực tiếp. |
| VTV | Tin tức tổng hợp và truyền hình | https://vtv.vn/ | https://vtv.vn/rss.htm | Có trang danh mục với nhiều feed chuyên mục. |
| Sức khỏe và Đời sống | Y tế và sức khỏe | https://suckhoedoisong.vn/ | https://suckhoedoisong.vn/rss | Endpoint trả RSS XML trực tiếp. |
| Báo Công Thương | Kinh tế, công nghiệp và thương mại | https://congthuong.vn/ | https://congthuong.vn/rss | Có trang danh mục với nhiều feed chuyên mục. |
| Hà Nội Mới | Tin tức tổng hợp và khu vực Hà Nội | https://hanoimoi.vn/ | https://hanoimoi.vn/rss | Có trang danh mục RSS; URL feed không nhất thiết kết thúc bằng `.rss`. |
| Sài Gòn Giải Phóng | Tin tức tổng hợp và khu vực phía Nam | https://www.sggp.org.vn/ | https://www.sggp.org.vn/rss/home.rss | Feed trực tiếp hoạt động; phản hồi có nén gzip. |
| Công an Nhân dân | An ninh, pháp luật và thời sự | https://cand.vn/ | https://cand.vn/rss/home.rss | Feed trực tiếp hoạt động; domain cũ `cand.com.vn` chuyển sang `cand.vn`; phản hồi có nén gzip. |
| Giáo dục và Thời đại | Giáo dục và xã hội | https://giaoducthoidai.vn/ | https://giaoducthoidai.vn/rss/home.rss | Feed trực tiếp hoạt động; phản hồi có nén gzip. |
| Báo Đầu Tư | Đầu tư, doanh nghiệp và kinh tế | https://baodautu.vn/ | https://baodautu.vn/rssMain.html | Trang danh mục RSS chính thức liệt kê các feed hiện hành. Endpoint cũ `/rss/home.rss` vẫn trả XML nhưng không còn bài. |
| CafeF | Tài chính, chứng khoán và doanh nghiệp | https://cafef.vn/ | https://cafef.vn/index.rss | Trang danh mục RSS hoạt động và liệt kê nhiều feed. |
| Soha | Tin tức tổng hợp và đời sống | https://soha.vn/ | https://soha.vn/index.rss | Trang danh mục RSS hoạt động và liệt kê nhiều feed. |
| Kenh14 | Giới trẻ, giải trí và đời sống | https://kenh14.vn/ | https://kenh14.vn/rss/home.rss | Feed trang chủ trả RSS XML; nên phân loại là nguồn đời sống và giải trí thay vì nguồn báo tổng hợp cốt lõi. |
| Người Đưa Tin Pháp Luật / Đời sống & Pháp luật | Pháp luật, xã hội và đời sống | https://www.nguoiduatin.vn/ | https://www.nguoiduatin.vn/rss.html | Trang RSS hiện hành công bố nhiều feed; footer xác định nội dung thuộc Người Đưa Tin Pháp Luật và Đời sống & Pháp luật. Cần chốt một `source_id` ổn định cho quan hệ này. |
| Viet Nam News | Tin tức Việt Nam bằng tiếng Anh | https://vietnamnews.vn/ | https://vietnamnews.vn/rss | Có trang RSS công khai; chỉ nên thêm khi pipeline chấp nhận nội dung tiếng Anh. |

## 4. Kết quả xác minh lại các nguồn còn lại

Các nguồn dưới đây đã được tìm lại theo mẫu `tên báo + RSS` nhưng chưa có RSS tin tức hiện hành đủ điều kiện đưa vào lịch thu thập.

| Nguồn | Website | Kết quả xác minh | Quyết định hiện tại |
| --- | --- | --- | --- |
| Lao Động | https://laodong.vn/ | Không tìm thấy trang RSS chính thức đang hoạt động; `/rss` và `/rss/home.rss` không trả feed RSS hợp lệ. | Chưa thêm; khảo sát sitemap hoặc nguồn dữ liệu công khai khác. |
| ZNews | https://znews.vn/ | Không tìm thấy trang RSS chính thức hiện hành; các URL RSS cũ trả 404. | Chưa thêm; khảo sát sitemap hoặc nguồn dữ liệu công khai khác. |
| Báo Điện tử Chính phủ | https://baochinhphu.vn/ | Không tìm thấy RSS tin tức hiện hành. `congbao.chinhphu.vn/rss` là dữ liệu Công báo và văn bản pháp luật, không phải RSS của Báo Điện tử Chính phủ. | Chưa thêm nguồn tin; chỉ cấu hình Công báo thành nguồn riêng nếu phạm vi nghiên cứu cần văn bản pháp luật. |
| Dân Việt | https://danviet.vn/ | Không tìm thấy trang RSS chính thức hiện hành; các URL RSS đã thử không trả feed sử dụng được. | Chưa thêm; khảo sát sitemap hoặc nguồn dữ liệu công khai khác. |

## 5. Đề xuất thứ tự mở rộng collector

Thứ tự này dựa trên độ phủ nội dung, khả năng truy cập RSS và công sức tích hợp, không phải xếp hạng độ uy tín.

### Giai đoạn 1: nguồn tổng hợp có RSS rõ ràng

- Dân Trí
- Tiền Phong
- Nhân Dân
- VietnamPlus
- VietNamNet
- VOV
- VTV

Nhóm này bổ sung thêm publisher độc lập và tăng độ phủ thời sự, chính trị, xã hội bên cạnh VnExpress, Tuổi Trẻ và Thanh Niên.

### Giai đoạn 2: nguồn chuyên ngành và khu vực

- Bnews
- VnEconomy
- Sức khỏe và Đời sống
- Báo Công Thương
- Giáo dục và Thời đại
- Báo Đầu Tư
- Hà Nội Mới
- Sài Gòn Giải Phóng
- Công an Nhân dân
- Người Đưa Tin Pháp Luật / Đời sống & Pháp luật

Nhóm này giúp topic chuyên ngành có đủ mật độ để hình thành cluster, đồng thời giảm phụ thuộc vào các báo tổng hợp.

### Giai đoạn 3: nguồn bổ sung cần chính sách rõ ràng

- CafeF
- Soha
- Kenh14
- Viet Nam News
- Infonet
- Quân đội nhân dân

Trước khi thêm nhóm này cần chốt loại nguồn, ngôn ngữ, identity publisher và cách xử lý redirect hoặc chuyên trang.

### Giai đoạn 4: nguồn chưa xác minh RSS

Các nguồn trong mục 4 chỉ được thêm sau khi endpoint được kiểm tra bằng một lần chạy mẫu. Không suy đoán URL RSS từ cấu trúc của báo khác.

## 6. Cấu hình cần lưu cho mỗi nguồn

Mỗi publisher nên có cấu hình riêng thay vì chỉ lưu một URL:

| Field | Mục đích |
| --- | --- |
| `source_id` | Định danh ổn định của publisher. |
| `publisher_name` | Tên hiển thị. |
| `source_type` | Báo tổng hợp, báo chuyên ngành, cơ quan thông tấn, phát thanh, truyền hình hoặc trang tin. |
| `site_url` | Website chính thức. |
| `rss_index_url` | Trang dùng để phát hiện danh sách feed, nếu có. |
| `feed_urls` | Danh sách feed cấu hình trực tiếp khi không có trang discovery đáng tin cậy. |
| `timezone_policy` | Cách xử lý timestamp thiếu timezone của riêng nguồn; mặc định là không suy đoán. |
| `language` | Ngôn ngữ dự kiến của nguồn. |
| `parser_profile` | Các khác biệt như gzip, khoảng trắng trước XML hoặc HTML entity. |
| `active` | Cho phép tạm dừng nguồn mà không xóa cấu hình. |
| `last_verified_at` | Thời điểm gần nhất endpoint và schema được kiểm tra. |

## 7. Tiêu chí đưa một nguồn vào lịch thu thập

Một nguồn chỉ được bật chính thức khi lần chạy mẫu xác nhận được:

1. Endpoint thuộc website chính thức hoặc redirect đã được giải thích.
2. Feed trả dữ liệu ổn định và có định danh bài đủ tin cậy.
3. URL bài được chuẩn hóa về đúng publisher.
4. `published_at` có timezone hoặc có quy tắc nguồn đã được xác nhận.
5. Tiêu đề và tóm tắt được giải mã đúng Unicode và HTML entity.
6. Raw value được giữ trong `source_specific` để audit.
7. Bài xuất hiện ở nhiều feed không bị đếm thành nhiều item.
8. Điều khoản RSS cho phép phạm vi sử dụng của thí nghiệm.

## 8. Nguồn tham khảo

- MIC Creative, danh sách 12 trang báo phổ biến: https://miccreative.vn/cac-trang-bao-chinh-thong/
- Danh sách cơ quan báo chí Trung ương trên cổng Bộ Khoa học và Công nghệ: https://mst.gov.vn/danh-sach-cac-co-quan-bao-chi-trung-uong-197133433.htm
- VnExpress RSS: https://vnexpress.net/rss
- Tuổi Trẻ RSS: https://tuoitre.vn/rss.htm
- Thanh Niên RSS: https://thanhnien.vn/rss.html
- Dân Trí RSS: https://dantri.com.vn/rss.htm
- Bnews RSS: https://bnews.vn/rss.html
- VTV RSS: https://vtv.vn/rss.htm
- Viet Nam News RSS: https://vietnamnews.vn/rss
- Soha RSS: https://soha.vn/index.rss
- Infonet RSS: https://infonet.vietnamnet.vn/rss
- Quân đội nhân dân RSS: https://www.qdnd.vn/rss
- VnEconomy RSS: https://vneconomy.vn/rss.html
- Người Đưa Tin Pháp Luật RSS: https://www.nguoiduatin.vn/rss.html
- VietNamNet RSS hiện hành: https://vietnamnet.vn/home.rss
- VietNamNet RSS cũ: https://vnn.vietnamnet.vn/rss/
- Công báo Chính phủ RSS: https://congbao.chinhphu.vn/rss
- Thông báo Tuổi Trẻ tiếp nhận dữ liệu của 7 cơ quan báo chí: https://tuoitre.vn/bao-tuoi-tre-tiep-nhan-va-quan-ly-he-thong-du-lieu-cua-7-co-quan-bao-chi-100260630134733226.htm
- Thông báo kết thúc hoạt động của Báo Pháp Luật TP.HCM: https://plo.vn/36-nam-cung-ban-doc-tu-day-khep-lai-post913390.html

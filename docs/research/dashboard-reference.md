# Đối chiếu dashboard với SocialTrend

> Historical research/design note, preserved during the 2026-12-08 documentation consolidation. Its dated observations and proposals are not current runtime defaults. Use the [documentation index](../../README.md) for implementation guides.

Khảo sát ngày 01/11/2026 từ [bảng xếp hạng công khai của SocialTrend](https://socialtrend.younetmedia.com/hot-topic-ranking?dateLabel=24+gi%E1%BB%9D+tr%C6%B0%E1%BB%9Bc&rankedBy=buzz&rollOutSortBy=buzz&selectedOption=all&view=bar). Trang chạy bằng JavaScript; đã đọc trực tiếp bằng browser. Phần phân tích chi tiết yêu cầu đăng nhập và chưa được khảo sát. Không suy đoán công thức nội bộ từ tên chỉ số.

| Trên bảng xếp hạng SocialTrend | Socitrend hiện có | Khác biệt cần giữ rõ |
| --- | --- | --- |
| Tổng lượng thảo luận; xếp hạng theo thảo luận | Số item trong từng cửa sổ quan sát | Cùng quan tâm đến quy mô hoạt động, nhưng số item thu được không mặc nhiên bằng lượng thảo luận của SocialTrend. Phạm vi nguồn và đơn vị đếm khác nhau. |
| Tổng lượng tương tác; tùy chọn xếp hạng theo tương tác | Views, likes, comments, shares ở item và evidence | Chưa có tổng tương tác cấp Topic/Trend được chốt. Không cộng views vào engagement hay tự suy ra tổng trong frontend. Khi làm Processor cần chốt cách chọn snapshot, chống đếm lặp và xử lý metrics thiếu. |
| Chỉ số cảm xúc | Tỷ lệ positive/neutral/negative khi có analysis | Tỷ lệ phân bố không tương đương một sentiment index. Chưa kiểm chứng công thức của SocialTrend; không quy đổi hoặc sao chép. |
| Uptrend/Downtrend | Lifecycle của Trend và hướng hoạt động của Topic | Có cùng nhu cầu theo dõi biến động, nhưng lifecycle không phải thay đổi thứ hạng. Frontend chỉ hiển thị kết quả do provider cung cấp. |
| Khoảng thời gian rõ ràng, biểu đồ so sánh và danh sách xếp hạng | Bộ lọc thời gian/nguồn, bảng Trend, timeline và phân bố nguồn | Học cách đặt tên chỉ số và phạm vi ngay cạnh số liệu, giúp người đọc biết đang so sánh những gì. |
| Thương hiệu đang bắt trend | Chưa có entity hoặc luồng tương ứng | Ngoài MVP hiện tại; không thêm dữ liệu thương hiệu chỉ để giống giao diện tham khảo. |

Socitrend còn nhấn mạnh tác giả độc lập, coverage, dữ liệu thiếu, Topic và từng đợt Trend. Các mục này không thấy trên danh sách công khai đã khảo sát; chưa thể kết luận SocialTrend không có trong phần phân tích chi tiết.

## Áp dụng trong đợt chỉnh UI

- Đổi thương hiệu thành Socitrend; toàn bộ nhãn, form, lỗi và điều hướng dùng tiếng Anh. Nội dung bài viết, tên Topic/Trend, keyword và dữ liệu người dùng nhập giữ nguyên ngôn ngữ gốc.
- Các thao tác dùng nút có nhãn như `Manage`, `View details`, `Edit`, `Enable`, `Disable`, `Previous`, `Next`; bỏ nút điều hướng chỉ có mũi tên xéo.
- Dùng màu xanh cho thao tác chính, màu trạng thái có ý nghĩa và màu phân biệt nguồn/chuỗi dữ liệu. Giữ bố cục gọn, không bổ sung quote hoặc khối quảng bá.
- Dùng SVG nền tảng từ Simple Icons cho Threads, TikTok, YouTube; RSS dùng biểu tượng RSS. Không thêm package icon mới.
- Chưa thay đổi contract, schema, thuật toán, định nghĩa TrendScore hoặc nguồn live/demo. Chế độ giao diện tiếng Việt để sau.

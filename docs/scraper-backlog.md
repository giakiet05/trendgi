# Việc tồn đọng của scraper

> Ghi ngày 13/11/2026 từ phân tích bộ dữ liệu 66.817 observation (stack dataset). Chưa triển khai mục nào; để sau khi release MVP v0.1.

## Nguyên tắc

Phải tách hai loại bài "không mong muốn":

- **Lỗi của cách cào:** cào ra thứ không được hỏi, ví dụ kết quả search bị độn hoặc bài quá cũ. Loại này sửa ở scraper.
- **Nhiễu thật của mạng xã hội:** bài từ seed như `#theanh28` hay `mznews`, tán gẫu, shop đăng đúng chủ đề. Loại này giữ nguyên để dữ liệu phản ánh thực tế. Preprocessing và Processing xử lý phần này ([processing-backlog.md](processing-backlog.md)).

Scraper vẫn không chứa logic phát hiện chủ đề hay trend. So khớp với query của chính nó không tính là logic chủ đề.

## 1. Threads keyword search độn bài lạc đề

**Bằng chứng:**

- Threads expanded có 18.866 observation, chiếm 28% dữ liệu.
- Đo bằng regex chủ đề của query, tỉ lệ bài đúng chủ đề ở 20% kết quả đầu là 80%, ở 20% kết quả cuối còn 55%. YouTube (order=date) giảm từ 91% xuống 81%; TikTok (tab Top) giảm từ 88% xuống 78%.
- Các query cụ thể (20% đầu → 20% cuối):

  | Query | 20% đầu | 20% cuối |
  |---|---|---|
  | "đêm diễn bigbang" | 96% | 1% |
  | "california fitness đóng cửa" | 73% | 4% |
  | "olympia năm thứ 26" | 80% | 0% |

- Query "halloween việt nam" chỉ 2% đúng trên cả 1.000 bài.
- Ví dụ lạc đề: "bigbang hà nội" trả về 302 bài của các shop "hoa tuoi ha noi".

**Nguyên nhân:** `THREADS_KEYWORD_LIMIT=1000` cùng với tab `recent` bắt scraper cuộn cho đủ số bài, kể cả khi đã hết bài liên quan.

**Đề xuất:**

- Dừng khi liên tiếp N thẻ (khoảng 30) không chứa từ chính của query. Ghi lý do dừng `RELEVANCE_EXHAUSTED`, cùng nhóm với `ITEM_LIMIT_REACHED` và `NO_NEW_POSTS_OBSERVED`.
- Chạy thử tab `top` thay cho `recent` trên cùng bộ query để so độ liên quan và độ phủ theo thời gian.
- Kiểm chứng: đo lại bảng độ liên quan theo thứ hạng như trên.

## 2. Seed cào cả bài cũ

**Bằng chứng:** tỉ lệ bài đăng trước lúc cào hơn 30 ngày là:

| Nguồn | Tỉ lệ bài cũ hơn 30 ngày |
|---|---|
| Threads seed | 70% |
| YouTube seed | 50% |
| News | 45% |
| TikTok seed | 26% |
| Threads expanded | 34% |
| TikTok expanded | 14% |
| YouTube expanded | 11% |

Processing chỉ dùng cửa sổ 7 ngày, và `max_item_age` là 30 ngày.

**Nguyên nhân:** scraper không có giới hạn độ tuổi bài, nên cuộn profile ngược về các bài từ 2010–2024.

**Đề xuất:**

- Thêm tùy chọn `since` cho mỗi poll (mặc định theo `max_item_age`). Khi cuộn profile seed gặp bài cũ hơn mốc thì ngừng.
- YouTube search dùng `publishedAfter`.
- Bài cũ không cào nữa, thay vì cào về rồi bỏ. Cách này tiết kiệm budget và giảm rủi ro bị rate limit.

## 3. (Cân nhắc) Ghi thứ hạng trong kết quả search

Thêm field tùy chọn `discovery.rank`, là vị trí của item trong kết quả search hoặc profile của lần cào. Có field này thì Processing có thể dùng thứ hạng khi lọc độ liên quan, và luận văn có thể phân tích độ liên quan theo thứ hạng mà không phải suy từ `collected_at`.

Việc này đổi contract `RawPostEvent` (`packages/contracts`) và validator, nên cần cân nhắc cùng các consumer.

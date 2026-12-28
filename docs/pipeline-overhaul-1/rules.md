# Toàn bộ luật của hệ thống

> 28/12/2026, theo code v0.9.30. Mỗi luật một câu. Lý do và số đo nằm ở file của từng bước. Số nào có dấu ⚙ thì chỉnh được trên trang cấu hình.

## Bảy con số cần nhớ

| Số | Là gì |
|---|---|
| **7 ngày** ⚙ | Cửa sổ phân tích: bài cũ hơn không được dùng |
| **100 bài** ⚙ | Cụm nhỏ nhất |
| **30 bài** ⚙ | Số bài LLM đọc khi chấm cụm hoặc soát topic |
| **70%** ⚙ | LLM phải chắc từ mức này mới tính là "có" |
| **40 bài, 10 kênh, 3 nguồn** ⚙ | Mở trend, đếm trong 24 giờ |
| **Dưới 20 bài, 8 run liền** ⚙ | Đóng trend |
| **Hơn một nửa / dưới một phần ba** | Topic đạt / topic sai, tính trên số bài đúng chuyện gốc |

## Một câu cho mỗi khái niệm

- **Cụm**: nhóm bài giống nhau trong một run. Run sau gom lại từ đầu.
- **Topic**: một chuyện, sống qua nhiều run, không bao giờ đổi sang chuyện khác. Một sự kiện lớn là một topic.
- **Mảng nội dung**: một phần của topic lớn, như một đội trong mùa giải. Không phải topic con, không có trend riêng.
- **Trend**: khoảng thời gian topic đang nóng. Một topic có thể có nhiều trend.

## 1. Lấy bài vào

| Bước | Luật |
|---|---|
| `SEAL_INPUT` | Chốt danh sách bài và mốc giờ của run, để chạy lại ra cùng kết quả |
| `STORE_OBSERVATIONS` | Bỏ bài thiếu giờ đăng, bài đã quá 7 ngày lúc cào, bài của bot, bài trả lời trên Threads |
| `EXTRACT_OCR` | Đang tắt |
| `BUILD_DOCUMENTS` | Bỏ bài dưới 6 từ hoặc dưới 24 ký tự |

## 2. Gom cụm

| Bước | Luật |
|---|---|
| `SELECT_DOCUMENTS` | Lấy mọi bài đăng trong 7 ngày, không giới hạn mỗi nguồn |
| `EMBED_DOCUMENTS` | Đổi bài thành vector bằng e5-large; bài không đổi thì dùng lại |
| `FILTER_OFF_QUERY` | Bài chỉ tìm thấy nhờ từ khóa mà giống từ khóa dưới 0,21 ⚙ thì bỏ |
| `CLUSTER_DOCUMENTS` | Trừ tâm, UMAP 5 chiều ⚙, HDBSCAN cụm từ 100 bài ⚙ |

## 3. Nối cụm vào topic: `MATCH_TOPICS`

Ba phần chạy nối tiếp: xét cụm chính, gom lại bài sót, xét cụm vừa gom. Cả hai lần xét dùng cùng một luật.

Xét từng cụm, **dừng ở dòng đầu tiên đúng**:

| # | Nếu | Thì |
|---|---|---|
| 1 | Dưới 30% ⚙ bài có chữ tiếng Việt | Bỏ qua cụm |
| 2 | Cùng chuyện với một trong 3 topic ⚙ gần nhất | Nối vào topic đó |
| 3 | Không phải một chuyện, cũng không phải dịp có tên | Bỏ qua cụm |
| 4 | Phần lớn là quảng cáo | Bỏ qua cụm |
| 5 | Từ 50% ⚙ số bài của cụm đang thuộc một topic cũ, và LLM cho cùng chuyện từ 40% ⚙ (khóa mềm) | Nối vào topic đó |
| 6 | Cùng chuyện với topic bị gỡ trong 7 ngày qua, và chung từ 30% ⚙ số bài | Đưa topic đó ra soát lại, không tạo topic mới |
| 7 | Còn lại | Tạo topic mới |

- **Dịp có tên**: có tên riêng, có bắt đầu và kết thúc, tuần bình thường không có. "Halloween 2026" được, "tin bóng đá" không.
- **Cùng chuyện**: thứ diễn ra bên trong một sự kiện có tên thì tính, thứ chỉ ăn theo sự kiện thì không. Hệ quả của một sự việc thì tính.
- **Bài ngoài mọi cụm** không thuộc topic nào và không được đếm.
- **Gom lại phần bị bỏ** ⚙: gom thêm một lần các bài ngoài cụm và cụm không phải một chuyện, cụm từ 40 bài ⚙. Chỉ hỏi LLM về cụm đủ nóng để mở trend hoặc giữ 25% ⚙ số bài của topic cũ.
- **LLM lỗi**: chỉ nối khi 70% ⚙ bài của cụm từng thuộc topic và cụm giữ 25% ⚙ bài của topic. Không đạt thì để run sau.

## 4. Soát topic: `REVIEW_TOPICS`

**Mọi topic, mọi run**, kể cả topic vừa tạo. LLM xét từng bài trong 30 bài mẫu: có đúng chuyện gốc không? Code đếm.

| Trả lời | Topic chưa từng đạt | Topic đã từng đạt |
|---|---|---|
| Hơn một nửa | Đạt | Đạt |
| Một phần ba tới một nửa | Theo dõi | Theo dõi |
| Dưới một phần ba | Gỡ ngay | Gỡ nếu hai run liền |

- **Đạt** mới được mở trend.
- **Theo dõi** thì chưa mở trend mới. Trend đang mở vẫn chạy.
- **Bị gỡ** thì đóng trend. Trong 7 ngày, cụm cùng chuyện mà đạt thì topic quay lại với ID và tên cũ.
- **Gộp**: hai topic giống nhau từ 0,70 ⚙ hoặc chung từ 30% ⚙ số bài thì hỏi LLM. Cùng một chuyện, hoặc cái này nằm trong cái kia, thì gộp. Giữ topic rộng hơn; không rõ bên nào rộng hơn thì giữ topic ra đời trước.
- **Một topic nhận được nhiều topic trong một run**, nhưng topic vừa nhận thêm thì chưa bị gộp tiếp.
- **Không đụng** topic người dùng đã sửa tay, và topic dưới 10 bài trong run.

## 5. Viết nội dung: `ANALYZE_TOPICS`

| Phần | Luật |
|---|---|
| Tên, đối tượng, lĩnh vực | Viết một lần rồi khóa. Chỉ người dùng đổi được tên và lĩnh vực |
| Mô tả gốc | Phải rộng bằng tên. Hẹp hơn thì LLM viết lại, chỉ lúc topic vừa được đặt tên hoặc vừa nhận topic khác gộp vào |
| Tên | Sự kiện có tên thì lấy tên cả sự kiện, kèm năm hoặc mùa. Sự việc thì viết như người ta kể: "Binance bị hack". Không nêu giai đoạn, kết quả |
| Tóm tắt | 3 câu, khoảng 70 từ |
| Đọc gì | 3 bài gần tâm và tối đa 15 bài chưa từng đọc. Bài đã đọc chỉ dùng cho tóm tắt |
| Diễn biến | Chỉ nối thêm, tối đa 5 mục mỗi ngày; ngày đã đủ thì bước ngoặt mới thay mục phụ cũ nhất |
| Lọc diễn biến | LLM chấm từng mục mới: đã kể rồi hoặc chỉ là nhận định, chắc từ 70% ⚙ thì bỏ |
| Gợi ý hành động | Đúng 5 hành động cho marketing, 5 cho quản lý dư luận |
| Bài tiêu biểu | Tối đa 3 bài mỗi nền tảng, LLM chọn trong 10 bài nhiều tương tác nhất |
| Khi nào viết lại | Bài chung với lần viết trước dưới 70%, hoặc có người yêu cầu, hoặc đổi model hay prompt |

Topic chưa được LLM xác nhận là một chuyện thì chưa viết gì.

**Gộp trùng tên** ⚙, ngay sau khi topic mới có tên:

- So với tên mọi topic còn cụm trong 7 ngày. Chỉ xét cặp có ít nhất một topic mới.
- Trùng nguyên tên thì gộp luôn. Tên gần giống thì LLM đọc bài, chắc từ 70% ⚙ mới gộp.
- Topic người dùng đã sửa tay thì không gộp, chỉ ghi lại.

**Chia mảng** ⚙, chỉ với sự kiện lớn:

- Topic từ 200 bài ⚙, và quá nửa trong 3 lượt hỏi nói đây là sự kiện có tên. Một sự việc thì không chia.
- Từ 2 tới 8 mảng ⚙. Tên mảng khóa sau lần đặt đầu.
- LLM xếp từng bài một lần. "Khác" vượt 20% ⚙ thì hỏi thêm mảng.
- Mảng từ 10 bài ⚙ mới có tóm tắt và hiện cho người đọc.

## 6. Mở trend: `DETECT_TRENDS`

Topic chưa có trend mở thì phải qua **cả ba**:

1. **Đủ nóng**: 40 bài, 10 kênh, 3 nguồn trong 24 giờ.
2. **Đủ sạch**: đạt ở lần soát gần nhất.
3. **Không nghi trùng**: topic vừa sinh trong run mà giống một topic cũ (đủ mức để đem so cặp ở mục 4) thì đợi run sau so xong. Không giống ai thì mở luôn. Tắt gộp topic hoặc tắt LLM thì bỏ điều kiện này.

Trend cũ không mở lại. Topic nóng lại thì mở trend mới.

## 7. Theo dõi trend: `UPDATE_TRENDS`

| Nhãn | Khi nào |
|---|---|
| Đang giảm | Dưới 20 bài ⚙ trong 24 giờ, hoặc giảm từ 10% ⚙ so với 24 giờ trước. Áp dụng ngay từ run đầu |
| Mới nổi | 4 run đầu ⚙, khi không rơi vào dòng trên |
| Đang tăng | Từ run thứ 5, tăng từ 10% ⚙. Đổi ít hơn thì giữ nhãn cũ |
| Kết thúc | Dưới 20 bài ở 8 run liền, hoặc topic bị ẩn, bị gỡ, bị gộp |

**Thứ hạng** = 50% số bài 24 giờ + 25% lượt tương tác + 25% số bài 7 ngày, mỗi phần tính theo logarit so với trend lớn nhất đang mở. Topic được ghim đứng đầu. Thứ hạng không ảnh hưởng tới mở hay đóng trend.

## 8. Khi có thứ hỏng

| Chuyện gì | Hệ thống làm gì |
|---|---|
| Nguồn 12 giờ ⚙ không cào được, hoặc còn dưới 30% ⚙ lượng thường ngày | Coi là sập: không đếm run nguội, ngưỡng 40 bài giảm 5 ⚙ mỗi nguồn, thấp nhất 30 ⚙ |
| Nguồn im quá 7 ngày ⚙ | Coi như đã bỏ, không chờ nữa |
| Kiểm mô tả, gộp trùng tên hoặc chia mảng lỗi | Giữ như cũ, run sau làm tiếp. Không làm hỏng run |
| Một lời gọi LLM lỗi | Giữ nguyên hiện trạng, run sau hỏi lại. Topic chưa được soát thì chưa mở trend |
| Bài viết thiếu việc lớn hoặc thiếu đề xuất | Viết lại tối đa 2 lần, vẫn thiếu thì lấy bản ít lỗi nhất |
| Tắt hẳn LLM | Nối bằng bài trùng, không gỡ, không gộp, không chia mảng. Mở trend phải thêm điều kiện tăng 1,5 lần ⚙ so với 3 ngày trước |

## 9. Quyền của người dùng

- Ẩn, đổi tên, đổi lĩnh vực, sửa hoặc xóa diễn biến, khôi phục hoặc bỏ trend: máy không gỡ và không gộp topic đó nữa.
- Diễn biến đã sửa hoặc xóa thì bản gốc không tự quay lại, và hoàn tác được.
- Bỏ một trend thì topic không mở trend mới trong 7 ngày.
- Trang công khai: topic lĩnh vực **Drama luôn chờ duyệt**. Trend rủi ro cao thì theo quy tắc đang chọn.

## Topic nghỉ

24 giờ không có cụm thì `DORMANT`, thêm 7 ngày thì `ARCHIVED`. Chỉ để hiển thị; chuyện quay lại thì topic hoạt động tiếp.

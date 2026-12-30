# 4. Làm sạch và ghép văn bản (`BUILD_DOCUMENTS`)

> **Bước 4 biến mỗi bài thành một đoạn văn bản sạch, để các bước sau so đúng nội dung chứ không so link, chữ ký kênh hay hashtag rác.**

**Tóm tắt.** Mỗi bài thành một đoạn văn bản sạch gồm tiêu đề, nội dung và hashtag. Phần lặp lại ở mọi bài của kênh được bỏ, vì nó làm các bài khác chuyện trông giống nhau.

## 1. Input, output

| | |
|---|---|
| **Input** | Các bài vừa lưu ở [bước 2](02-store-observations.md) |
| **Output** | Mỗi bài dùng được có một văn bản sạch |
| **Ghi vào** | `item_documents` |
| **LLM** | Không |

### JSON mẫu

**Input**, nội dung ở lần cào mới nhất của bài:

```json
{
  "content_item_id": "b774583b…",
  "source": "youtube",
  "content": {
    "title": "U17 Italy đấu Tây Ban Nha: Chung kết World Cup lịch sử, đội thắng lần đầu lên ngôi",
    "text": "Nguồn ảnh: https://dantri.com.vn/…\nU17 Italy và U17 Tây Ban Nha gặp nhau trong trận chung kết…\nNguồn: https://dantri.com.vn/…",
    "tags": ["giaitri", "tintuc", "vanhoa"]
  }
}
```

**Output**, một dòng `item_documents`:

```json
{
  "_id": "37093c8c…",
  "content_item_id": "b774583b…",
  "observation_id": "01a27681…",
  "preprocessing_version": "v3",
  "analysis_text": "U17 Italy đấu Tây Ban Nha: Chung kết World Cup lịch sử, đội thắng lần đầu lên ngôi\nU17 Italy và U17 Tây Ban Nha gặp nhau trong trận chung kết U17 World Cup 2026. Cả hai đều chưa từng vô địch giải đấu, nên đội chiến thắng sẽ lần đầu đăng quang.",
  "char_length": 243,
  "parts": { "hashtags": [], "transcript": null, "ocr": null }
}
```

Từ đây các bước sau chỉ đọc `analysis_text`, không đọc lại bản gốc.

## 2. Ví dụ thật

Một video YouTube về U-17 World Cup, từ 507 ký tự còn 243:

| Trước | Sau |
|---|---|
| U17 Italy đấu Tây Ban Nha: Chung kết World Cup lịch sử, đội thắng lần đầu lên ngôi | Giữ |
| Nguồn ảnh: https://dantri.com.vn/the-thao/… | **Bỏ** |
| U17 Italy và U17 Tây Ban Nha gặp nhau trong trận chung kết U17 World Cup 2026. Cả hai đều chưa từng vô địch giải đấu… | Giữ |
| Nguồn: https://dantri.com.vn/the-thao/… | **Bỏ** |
| Hashtag: giaitri, tintuc, vanhoa | **Bỏ** |

## 3. Cách chạy

![Làm sạch và ghép văn bản](images/04-build-documents.png)

- **Ô 1.** Kênh nào cũng có hashtag dán vào mọi bài, ví dụ tên kênh. Giữ lại thì các bài của cùng kênh tụ thành cụm dù nói chuyện khác nhau. Chỉ đếm trên 500 bài mới nhất của kênh, mỗi bài một lần.
- **Ô 2.** Bài cào nhiều lần thì lấy nội dung ở lần mới nhất.
- **Ô 4.** Mỗi bài được cào nhiều lần nhưng nội dung ít khi đổi, nên phần lớn chỉ cần giữ bản cũ.
- **Mongo mất kết nối** thì bước này chờ rồi thử lại, giãn dần. Quá 10 phút mới báo hỏng. Làm lại không sinh văn bản trùng, vì văn bản được ghi đè theo mã bài.

### `analysis_text` ghép từ đâu

Ghép theo đúng thứ tự này, mỗi phần xuống một dòng:

| Thứ tự | Lấy từ | Tối đa |
|---|---|---|
| 1 | `content.title` | 300 ký tự |
| 2 | `content.text` | 1.000 ký tự |
| 3 | `content.transcript`, lời nói trong video | 600 ký tự |
| 4 | Chữ trong ảnh, từ [bước 3](03-extract-ocr.md) | 400 ký tự |
| 5 | `content.tags`, viết thành `#hashtag` | 200 ký tự |

- Cả bài tối đa **1.450 ký tự**. Hết chỗ thì phần sau bị cắt, cắt ở khoảng trắng để không đứt chữ.
- Phần nào trống thì bỏ qua. Hai phần giống hệt nhau chỉ giữ một. Hashtag đã có trong nội dung thì không thêm lại.
- Trên prod, lời nói và chữ trong ảnh đang tắt, nên thực tế là tiêu đề, nội dung và hashtag.
- Tên kênh, giờ đăng và lượt tương tác không được ghép vào.

### Dòng nào bị bỏ

Chỉ áp cho **mô tả video YouTube**, vì mô tả hay có đoạn giới thiệu kênh. Code xét từng dòng, bỏ dòng dài **tối đa 160 ký tự** và có ít nhất một dấu hiệu:

| Dấu hiệu | Ví dụ |
|---|---|
| Link, tên miền, email | `https://…`, `dantri.com.vn` |
| Số điện thoại | 0912 345 678 |
| Kêu gọi theo dõi | "đăng ký", "bấm chuông", "like và share" |
| Nơi liên hệ | "Facebook", "Zalo", "hotline", "liên hệ" |

Trong ví dụ trên, dòng "Nguồn ảnh" bị bỏ vì có link, không phải vì code hiểu chữ "Nguồn ảnh". Dòng dài hơn 160 ký tự được giữ, vì có thể là nội dung thật chỉ nhắc tới Facebook.

### Hashtag nào bị bỏ

Áp cho mọi nguồn:

- **Hashtag câu view:** danh sách cố định như `#fyp`, `#xuhuong`, `#viral`, `#shorts`.
- **Hashtag quen tay của kênh:** có trong ít nhất 50% số bài của kênh, và kênh phải có từ 5 bài. Trong ví dụ trên, `giaitri`, `tintuc`, `vanhoa` bị bỏ vì lý do này.

### Bài nào bị bỏ hẳn

Xét sau khi đã làm sạch:

- Không còn chữ nào, ngắn hơn 24 ký tự, hoặc ít hơn 6 từ. Link, `@tên` và số không tính là từ.
- Bài trả lời người khác trên Threads.
- Bài của bot Meta AI trên Threads.

### Vì sao là 1.450 ký tự

Model vector chỉ đọc được **512 token**, phần dư bị cắt mất.

- Câu hướng dẫn gửi kèm chiếm 21 token, còn 491 token cho bài.
- Đo trên 3.000 bài: trung bình 3,6 ký tự một token. Nhóm 10% bài tốn token nhất chỉ được 2,9 ký tự trở xuống.
- Tính theo 3,6 thì chứa được khoảng 1.770 ký tự, theo 2,9 thì khoảng 1.420. Chọn 1.450 nên gần như mọi bài đều vừa.

Tự cắt trước thì quyết được giữ phần nào. Để model cắt thì nó luôn bỏ phần cuối, dù phần đầu có thể là mô tả dài dòng.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh được |
|---|---|---|
| 24 ký tự, 6 từ | Ngắn hơn thì không đủ nghĩa để so | Không |
| 1.450 ký tự | Độ dài tối đa đưa vào model vector | Không |
| 50%, 5 bài | Khi nào một hashtag là quen tay | Không |
| 500 bài | Số bài mới nhất của mỗi kênh đem ra đếm hashtag | Có |
| 10 phút | Chờ Mongo lâu nhất trước khi báo hỏng | Có |

Số không chỉnh được là hằng số trong code, đổi thì phải xử lý lại bài cũ.

## 5. Vì sao làm vậy

- **Bài quá ngắn gây nhiễu.** "Hay quá" giống với mọi chuyện. Trên bộ 66k, tính cả bot và bài trả lời thì bị loại 2.078 trên 24.045 bài (8,6%).
- **Chỉ đếm 500 bài mỗi kênh.** Trước v0.9.31, bước này đọc lại mọi bài cũ của kênh, càng nhiều dữ liệu càng nặng. Thử trên 12 run: số bản ghi phải đọc giảm 91%, chỉ 0,32% văn bản bị khác ([số đo](../../../experiments/channel-hashtag-limit/REPORT.md)).
- **Không tách từ tiếng Việt.** Model vector đọc thẳng văn bản thường. Tách từ chỉ cần khi đếm từ khóa, mà pipeline không đếm.
- **Không lọc theo lượt tương tác,** dù đề cương có nhắc. Bài vừa đăng luôn ít tương tác, lọc thì phát hiện trend chậm đi. Báo thì không có số này.

## 6. Giới hạn

- Luật bỏ dòng có thể bỏ nhầm: một dòng ngắn như "Facebook sập toàn cầu" trong mô tả YouTube cũng bị bỏ. Tiêu đề không bị luật này đụng tới.
- Có bài vẫn sót địa chỉ tòa soạn hoặc đường kẻ trang trí, vì luật chỉ bắt được mẫu quen.
- Lời nói trong video và chữ trong ảnh không được dùng khi scraper không lấy.

## 7. Hội đồng có thể hỏi

**Sao không tách từ, bỏ từ dừng như xử lý tiếng Việt thông thường?** Các bước đó dành cho cách đếm từ. Model e5 học trên câu đầy đủ, cắt bớt từ thì mất nghĩa.

**Bỏ hashtag có mất thông tin không?** Chỉ bỏ hashtag chung và hashtag kênh nào cũng dán. Hashtag nói về sự kiện vẫn giữ.

## Code

- [build_documents.py](../../../apps/processor/src/trend_processor/steps/build_documents.py)
- [cleaning.py](../../../apps/processor/src/trend_processor/preprocessing/cleaning.py): luật làm sạch
- [mongo_wait.py](../../../apps/processor/src/trend_processor/steps/mongo_wait.py): chờ Mongo
- [compose.py](../../../apps/processor/src/trend_processor/preprocessing/compose.py): cách ghép

---

**Tiếp theo:** [Bước 5. Chọn bài để phân tích](05-select-documents.md)

# 5. TikTok

> **Scraper TikTok mở trang như người xem, nghe dữ liệu mà trang tự tải về, và tự giải captcha xoay hình khi bị hỏi.**

**Tóm tắt.** Khi cuộn một kênh, trang TikTok tự gọi về danh sách video dạng JSON. Scraper bắt lấy JSON đó, nên có đủ số liệu mà không phải mở từng video. Khó nhất là captcha, cứ khoảng 10 phút bị hỏi một lần.

## 1. Input, output

| | |
|---|---|
| **Input** | Kênh, từ khóa |
| **Output** | Video kèm xem, thích, bình luận, chia sẻ, lưu |
| **Ghi vào** | `raw-tiktok` |
| **LLM** | Không |

### JSON mẫu

Một video thật của Báo Tiền Phong:

```json
{
  "source": "tiktok",
  "external_id": "7723408400364604724",
  "published_at": "2026-12-26T00:49:15Z",
  "collected_at": "2026-12-27T02:57:39Z",
  "content": {
    "text": "Tin nhanh sáng 26-12- Triệt phá đường dây vay lãi nặng qua 54 ứng dụng, lãi tới 45_ mỗi tuần",
    "duration_seconds": 113
  },
  "author": { "username": "baotienphong.official", "followers": 1800000, "verified": true },
  "metrics": { "views": 2820, "likes": 107, "comments": 0, "shares": 3, "saves": 3 },
  "discovery": { "scope": "seed", "target": "baotienphong.official" }
}
```

## 2. Ví dụ thật

Captcha tới theo đồng hồ, không theo số trang đã mở. Đếm từ log 24 tới 26/12/2026:

| Từ lần captcha trước | Số lần bị hỏi |
|---|---:|
| Chưa tới 10 phút | 0 trên 1.148 mục |
| Đã quá 10 phút | 93 trên 100 mục |

Nên nghỉ lâu hơn giữa hai mục **không** bớt captcha. Nó chỉ làm mỗi 10 phút cào được ít mục hơn.

## 3. Cách chạy

![TikTok](images/05-tiktok.png)

- **Ô 4.** Có JSON thì đối chiếu thêm với link video đang hiện trên trang. Quá nửa số link thiếu dữ liệu thì mục đó báo lỗi.
- **Ô 6.** "Đủ" là đã đọc tới bài cũ hơn khoảng cần lấy, hoặc đủ số video tối đa.
- **Ô 8.** Hai mục liền nhau đều bị 429 thì cũng nghỉ kiểu này, dù mục đó đã đủ bài.
- **3 mục liền nhau hỏng đáng ngờ** thì nghỉ 5 tới 10 phút, mở tab mới, thử lại. Vẫn hỏng thì bỏ các từ khóa còn lại của lô, kênh vẫn chạy tiếp. Kênh đã xóa hoặc riêng tư không bị tính vào chuỗi này.

### Giải captcha

Captcha của TikTok là một đĩa tròn bị xoay lệch, phải kéo thanh trượt cho khớp với vòng ngoài.

![Giải captcha](images/05-captcha.png)

- **Ô 4.** Không dùng AI. Đĩa trong và vòng ngoài vốn là một bức ảnh, nên ở góc đúng thì màu hai bên đường cắt liền nhau. Code lấy màu quanh mép ở 360 góc, tính độ lệch, chọn góc lệch ít nhất.
- **Ô 5.** Góc tốt nhất phải lệch dưới 80% mức lệch ở giữa của 360 góc. Không thì coi như không chắc, đổi hình khác.
- **Ô 6.** Phép tính chạy ngay trong trình duyệt, không gửi ảnh đi đâu.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh ở đâu |
|---|---|---|
| 20 tới 30 giây | Quãng nghỉ trung bình giữa hai mục. Mỗi lần lệch thêm tối đa 30% | Trang scraper |
| × 1,5 và × 0,95 | Nghỉ dài ra sau lô bị chặn, ngắn lại sau lô sạch | Trang scraper |
| 3 lần, thêm 1 lần tải lại trang | Số lần thử captcha, tổng cộng 6 | Biến môi trường, trang scraper |
| Khoảng 1 phút, khoảng 2 phút | Nghỉ khi bị 429 | Biến môi trường |
| 5 phút | Nguồn nghỉ sau lô bị chặn | Trang scraper |

## 5. Vì sao làm vậy

- **Nghỉ 20 giây là mức đã đo** ([báo cáo](../../../experiments/tiktok-fewer-challenges/REPORT.md)):

| | Trước | Sau: nghỉ 20 giây, giữ bài khi gặp 429 |
|---|---:|---:|
| Mục mỗi giờ | 79 | 135 |
| Captcha trên 100 mục | 6,9 | 4,7 |

- **Nghỉ 10 giây thì thua.** Bị 429 nhiều hơn, thời gian nghỉ phạt ăn hết phần lời.
- **Tự giải trong trình duyệt** thay vì thuê dịch vụ. Dịch vụ đã thử trả góc sai cho đúng loại hình này, còn cách so mép thì được TikTok chấp nhận.
- **Không mở từng video** vì JSON danh sách đã có đủ số. Trong lần đo trên, 100% bài có đủ tương tác.

## 6. Giới hạn

- **Chỉ giải được loại xoay hình.** TikTok đổi sang ghép mảnh hay chọn hình thì phải thuê dịch vụ, hoặc mục đó lỗi.
- **Chưa đo tỷ lệ giải đúng** của bản hiện tại trên prod.
- **Không lấy bài ảnh,** chỉ lấy video.
- **Chỉ đọc chữ mô tả.** Nội dung nói trong video không được đọc, trừ khi bật lấy phụ đề có sẵn.
- **Bảng ở mục 5 đo trong khoảng 1 tới 2 giờ,** và đổi hai thứ cùng lúc nên không tách được phần của từng thứ. Mốc 10 phút là quan sát, TikTok đổi lúc nào không biết.

## 7. Hội đồng có thể hỏi

**Tự giải captcha có ổn về đạo đức không?** Đây là điểm phải nhận thẳng. Captcha là cách TikTok nói không muốn máy vào, và vượt nó là trái điều khoản. Đề tài chỉ đọc nội dung công khai, nhịp chậm, không đăng nhập, không tạo tương tác giả. Sản phẩm thương mại thì phải đi đường có giấy phép.

**Sao không gọi thẳng API ẩn của TikTok cho nhanh?** Mỗi lời gọi phải kèm chữ ký do code của trang tạo ra, và chữ ký đổi thường xuyên. Để trang tự gọi thì không phải chạy theo.

## Code

- [collector.py](../../../apps/scraper/tiktok/src/tiktok_scraper/collector.py): mở trang, cuộn, bắt JSON
- [captcha.py](../../../apps/scraper/tiktok/src/tiktok_scraper/captcha.py): giải captcha
- [service.py](../../../apps/scraper/tiktok/src/tiktok_scraper/service.py): nghỉ, thử lại
- Quyết định gốc: [ADR-0023](../../adr/0023-tiktok-automated-captcha-handling.md)

---

**Tiếp theo:** [6. YouTube](06-youtube.md)

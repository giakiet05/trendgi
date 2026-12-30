# 9. Khi có lỗi

> **Lỗi của một mục chỉ làm hỏng mục đó, lỗi của một nguồn chỉ làm nghỉ nguồn đó, và không lỗi thông thường nào bắt chờ quá 15 phút.**

**Tóm tắt.** Cào là phần hay hỏng nhất hệ thống, vì phụ thuộc vào trang của người khác. Nên hệ thống coi lỗi là chuyện thường: ghi lại, nghỉ ngắn, thử lại.

## Hỏng gì thì sao

| Hỏng | Hệ thống làm gì |
|---|---|
| Một kênh hoặc từ khóa lỗi | Thử lại sau 15 phút. Lỗi 3 lần liền thì về nhịp thường, để kênh đã xóa không chiếm chỗ |
| Cả lượt cào lỗi | Nguồn nghỉ 5 phút |
| TikTok hoặc Threads chặn | Nguồn nghỉ 5 phút |
| Facebook hoặc YouTube chặn | Nguồn nghỉ 15 phút |
| Chỉ tìm kiếm bị chặn | Từ khóa nghỉ, kênh vẫn chạy. Riêng chính Facebook từ chối thì cả nguồn nghỉ |
| DuckDuckGo từ chối | Từ khóa Facebook nghỉ 1 giờ, lần sau gấp đôi, tối đa 6 giờ. Page và Group vẫn chạy |
| Captcha TikTok không qua | Mục đó lỗi. 3 mục liền thì nghỉ 5 tới 10 phút rồi thử lại |
| Tài khoản Threads bị đòi xác minh | **Dừng hẳn nguồn,** chờ admin |
| Scraper khởi động lại giữa chừng | Lượt đó ghi `UNKNOWN`. Bài đã gửi vẫn còn, mục chưa cào được xếp lại sau 15 phút |
| Kafka không nhận | Lượt cào báo lỗi. Mốc "đã cào tới đâu" không nhích, lần sau đọc lại |
| Server khởi động lại | Đọc lại lượt đang chạy từ database và hỏi thăm tiếp |

DuckDuckGo là chỗ duy nhất còn nghỉ gấp đôi, vì nó nằm bên trong scraper Facebook.

## Nguồn chết thì pipeline biết không

Có. Sau mỗi lượt, scraper gửi sức khỏe vào `source-health`:

| Mức | Nghĩa là |
|---|---|
| `HEALTHY` | Mọi mục đều xong |
| `DEGRADED` | Có mục lỗi, nhưng vẫn ra bài |
| `DOWN` | Không ra được gì |

Pipeline dùng giờ cào thành công gần nhất của từng nguồn để [không cho trend kết thúc oan](../pipeline/13-update-trends.md#khi-một-nguồn-bị-sập): trend hết bài vì nguồn sập khác với trend nguội thật.

## Vì sao không nghỉ gấp đôi

Cách thường gặp là nghỉ 5, 10, 20, 40 phút. Hệ thống từng làm vậy, và vài lỗi rời rạc cộng lại thành cả ngày không cào. TikTok kẹt chủ yếu vì captcha, mà captcha thì chờ lâu không giúp gì. Từ v0.9.27, mọi khoảng chờ của hàng đợi là cố định.

## Giới hạn

- **Nghỉ ngắn thì gõ cửa nhiều hơn.** Nguồn chặn thật sự lâu dài thì 15 phút một lần vẫn có thể bị coi là quấy rầy. Chưa gặp nên chưa đo.
- **Dừng vì tài khoản cần có người.** Admin không để ý thì nguồn đứng yên.
- **Bài Facebook trôi mất trong lúc nghỉ** thì không lấy lại được. Nguồn khác đọc lùi được tới 7 ngày.

## Hội đồng có thể hỏi

**Ba nguồn cùng chết thì trend có sai không?** Trend mới cần 3 nguồn, nên còn 2 nguồn thì không mở được trend mới. Trend đang mở thì được giữ, không bị đóng oan. Hệ thống đứng yên chứ không ra kết quả sai.

**Làm sao biết một nguồn âm thầm thiếu bài?** Nhìn sức khỏe nguồn và số bài mỗi lượt trên trang admin. Trường hợp trang vẫn mở được nhưng trả thiếu bài thì chưa có cách tự phát hiện chắc chắn.

## Code

- [queue_policy.go](../../../apps/server/internal/scraper/service/queue_policy.go): lỗi nào thì nghỉ, lỗi nào thì dừng
- [run_service.go](../../../apps/server/internal/scraper/service/run_service.go): mất liên lạc với scraper
- [outcomes.py](../../../apps/scraper/shared/src/scraper_shared/outcomes.py): giữ kết quả khi hỏng giữa chừng

---

**Quay lại:** [Tổng quan scraper](00-overview.md)

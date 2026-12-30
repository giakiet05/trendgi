# 8. Từ khóa sống và chết thế nào

> **Pipeline tìm ra một chuyện, LLM đề xuất từ khóa về chuyện đó, scraper đi tìm thêm bài, rồi từ khóa tự hết hạn.**

**Tóm tắt.** Kênh chỉ cho thấy những gì kênh đó đăng. Từ khóa giúp vươn ra ngoài danh sách kênh, nhưng để mặc thì càng ngày càng nhiều và càng lạc. Nên từ khóa phải được duyệt, có trần, và có hạn.

## 1. Input, output

| | |
|---|---|
| **Input** | Từ khóa LLM đề xuất ở [bước 11](../pipeline/11-analyze-topics.md), hoặc admin tự gõ |
| **Output** | Từ khóa đang chạy trên các nguồn đã chọn |
| **Ghi vào** | `keyword_proposals`, `scraper_keywords` |
| **LLM** | Viết và chấm điểm, ở pipeline |

## 2. Hai loại từ khóa

| | Từ topic | Admin tự thêm |
|---|---|---|
| Ví dụ | `phúc thẩm di sản vũ linh` | `giá vàng` |
| Theo dõi | Một chuyện cụ thể | Một chủ đề lâu dài |
| Hết hạn | Sau 24 giờ | Không, trừ khi đặt |
| Tính vào trần 30 | Có | Không |
| Tự dừng khi không ra bài | Có | Không |

Cột "từ topic" và "admin tự thêm" là luật. Hai ví dụ lấy từ từ khóa đã cào trên máy local ngày 26/12/2026, xếp vào cột theo dạng của chúng.

## 3. Cách chạy

![Từ khóa](images/08-keywords.png)

- **Ô 2.** Admin bấm duyệt, hoặc máy tự duyệt nếu bật. Máy chỉ nhận từ khóa được LLM đồng ý và chấm từ 80 điểm, điểm cao trước.
- **Ô 3.** Một từ khóa chạy trên bốn nguồn vẫn tính là một. Mỗi topic tối đa 3 từ khóa, thêm cái thứ tư thì cái cũ nhất nhường chỗ.
- **Ô 5.** Chấm bằng kết quả của pipeline: bài do từ khóa mang về có được xếp vào **đúng topic đã sinh ra nó** không.
- **Ô 6.** "Topic nguội" là 24 giờ không có bài mới, cộng thêm 24 giờ chờ.

Server quét các luật hết hạn 15 phút một lần.

## 4. Các con số

| Số | Ý nghĩa | Chỉnh ở đâu |
|---|---|---|
| 30 và 3 | Trần cả hệ thống, trần mỗi topic | Trang đề xuất từ khóa |
| 80 điểm | Mức để máy tự duyệt | Trang đề xuất từ khóa |
| 24 giờ | Đề xuất chờ duyệt lâu nhất | Trang đề xuất từ khóa |
| 24 giờ | Từ khóa từ topic sống bao lâu | Trang đề xuất từ khóa |
| 4 lần | Số lần liền không ra bài thì dừng | Trang đề xuất từ khóa |
| 7 ngày | Giữ trong kho rồi xóa | Trang đề xuất từ khóa |

## 5. Vì sao làm vậy

- **Hết hạn sau 24 giờ** vì chuyện trên mạng nguội nhanh. Chuyện còn nóng thì pipeline đề xuất lại.
- **Có trần** vì mỗi từ khóa chiếm chỗ của kênh trong lô, và YouTube chỉ cho 100 lượt tìm mỗi ngày.
- **Chấm bằng đúng topic,** không chấm bằng số bài tìm được. Từ khóa chung chung nào cũng ra nhiều bài.

## 6. Giới hạn

- **Hết 30 chỗ thì máy ngừng duyệt,** kể cả khi có từ khóa điểm cao hơn đang chờ. Nó không thay từ khóa kém của topic khác.
- **Luật 4 lần rỗng ít khi kịp chạy.** Từ khóa được tìm 6 giờ một lần và chỉ sống 24 giờ, nên lần thứ tư rơi vào khoảng giờ 18, gần lúc hết hạn. Muốn nó có tác dụng thì phải giảm số lần, hoặc cho từ khóa sống lâu hơn.
- **YouTube chỉ kịp tìm từ khóa loại này một, hai lần,** vì nhịp mặc định cho từ khóa mới là 1 ngày.
- **Facebook gần như không ra bài** từ từ khóa, xem [phần 3](03-facebook.md#6-giới-hạn).

## 7. Hội đồng có thể hỏi

**Tìm thêm bài về chuyện đang có thì có tự thổi phồng trend không?** Có nguy cơ: tìm thấy chuyện, cào thêm về nó, nên nó càng nhiều bài. Ba thứ hãm lại:

- Từ khóa có hạn và có trần.
- [Bước 7](../pipeline/07-filter-off-query.md) loại bài lạc từ khóa.
- Mở trend đòi 10 kênh và 3 nguồn khác nhau, không chỉ đếm bài.

Nhưng chưa có thử nghiệm so sánh bật và tắt từ khóa, nên chưa nói được ảnh hưởng là bao nhiêu.

**Sao không để LLM tự chạy hết?** Được, có công tắc tự duyệt. Mặc định tắt để admin nhìn trước.

## Code

- [auto_approve.go](../../../apps/server/internal/proposal/service/auto_approve.go): máy tự duyệt
- [caps.go](../../../apps/server/internal/proposal/service/caps.go): hai mức trần
- [sweep.go](../../../apps/server/internal/proposal/service/sweep.go): chấm và cho hết hạn
- Quyết định gốc: [ADR-0014](../../adr/0014-keyword-proposals-from-topics.md), [ADR-0033](../../adr/0033-keyword-and-proposal-expiry.md), [ADR-0041](../../adr/0041-llm-auto-approve-keywords.md)

---

**Tiếp theo:** [9. Khi có lỗi](09-failures.md)

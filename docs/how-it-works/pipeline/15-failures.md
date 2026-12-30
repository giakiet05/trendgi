# Khi có thứ hỏng

> **Khi có lỗi, pipeline chạy lại từ đúng bước bị hỏng thay vì làm lại từ đầu.**

**Tóm tắt.** Server giao từng bước và ghi lại trạng thái. Một bước hỏng thì chạy lại từ đúng bước đó. Lỗi nhỏ như một lời gọi LLM hỏng thì không làm hỏng cả run.

![Khi có lỗi](images/15-failures.png)

## Hỏng gì thì sao

| Hỏng | Hệ thống làm gì |
|---|---|
| Một bước báo lỗi | Run dừng, giữ các bước đã xong. Bấm chạy lại thì tiếp từ bước hỏng |
| Mongo mất kết nối | [`BUILD_DOCUMENTS`](04-build-documents.md) chờ tối đa 10 phút, có lại thì chạy tiếp. Các bước khác chưa có cơ chế này, báo lỗi như dòng trên |
| Modal (GPU) lỗi | Vector đã nhận được lưu rồi, chạy lại chỉ làm phần thiếu |
| Một lời gọi LLM lỗi | Tự thử lại vài lần. Vẫn lỗi thì giữ nguyên hiện trạng, run sau hỏi lại |
| Kiểm mô tả của topic mới lỗi | Giữ mô tả cũ, topic vẫn dùng được |
| Tìm topic trùng tên lỗi | Tên giống hệt vẫn gộp. Phần còn lại run sau so lại |
| Chia mảng lỗi | Chỉ ghi log, run vẫn xong. Mảng giữ như cũ, run sau làm tiếp |
| Tắt hẳn LLM | Vẫn nối topic và mở trend bằng luật đếm bài. Không gỡ, không gộp, không viết nội dung, không chia mảng |
| Một nguồn cào sập | [Nương tay](13-update-trends.md#khi-một-nguồn-bị-sập): không cho trend kết thúc oan |
| Tới giờ mà run trước chưa xong | Đợi run trước xong rồi mới chạy |
| Server tắt qua vài giờ hẹn | Chỉ chạy lượt gần nhất, không chạy bù từng lượt |

## Vì sao chạy lại được

- **Đầu vào đã chốt** ở [bước 1](01-seal-input.md): cùng khoảng bài, cùng mốc thời gian.
- **Mã của topic mới tính từ mã run và số cụm,** nên chạy lại không sinh topic thứ hai.
- **Trước khi ghi lại, topic được trả về trạng thái trước run,** nên không bị cộng hai lần. Lần gộp, mô tả đã mở rộng và mảng của run đó cũng được trả lại.
- **Câu trả lời của LLM được lưu đệm.** Đầu vào giống hệt thì dùng lại, không tốn tiền lần nữa.

## Giới hạn

- **Run hỏng phải có người bấm chạy lại.** Không bấm thì run theo lịch kế tiếp đọc luôn cả phần bài còn thiếu.
- Chỉ có một máy chạy pipeline. Máy đó hỏng thì phải đợi.
- Chi tiết của run (danh sách bài, cụm) tự xóa sau 7 ngày, trừ run được ghim.

## Hội đồng có thể hỏi

**LLM trả lời mỗi lần một khác, sao gọi là chạy lại ra cùng kết quả?** Phần gom cụm và đếm bài thì ra đúng như cũ. Phần LLM dùng lại câu trả lời đã lưu khi đầu vào không đổi. Lời gọi nào chưa kịp lưu thì có thể khác.

## Code

- [service.go](../../../apps/server/internal/pipeline/service/service.go): giao bước, chạy lại, lịch
- [mongo_wait.py](../../../apps/processor/src/trend_processor/steps/mongo_wait.py): chờ Mongo
- [llm_cache.py](../../../apps/processor/src/trend_processor/processing/llm_cache.py): bộ nhớ đệm

---

**Tiếp theo:** [Dữ liệu lưu ở đâu](data-model.md)

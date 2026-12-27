# Prompt danh tính có luật cụ thể và ví dụ: đạt

Ngày chạy: 27/12/2026, `deepseek/deepseek-v4.1-flash`. Cách làm và tiêu chí: [README](README.md). Prompt: [prompt.py](prompt.py). Mọi câu trả lời: [results/answers.json](results/answers.json).

**Kết luận: đạt cả ba tiêu chí trên nửa giữ kín.** Tên dính giai đoạn giảm từ 31 xuống 2 trên 68 topic.

## Kết quả trên nửa giữ kín

| Lỗi | Prompt cũ | Prompt mới | Tiêu chí |
|---|---:|---:|---|
| Tên dính giai đoạn hoặc một phần | 31/68 | **2/68** | Giảm ít nhất một nửa: đạt |
| `matter` dính giai đoạn | 34/68 | **0/68** | Không đặt tiêu chí |
| Tên quá rộng | 1/68 | 1/68 | Không tăng quá 1: đạt |
| Sai hoặc coi lời buộc tội là thật | 0/68 | 1/68 | Không tăng quá 1: đạt, sát mức |

- Chỉ tính topic đầu tiên của mỗi câu chuyện (49): tên dính giai đoạn 23 xuống 2.
- Một câu chuyện có nhiều topic (14 chuyện) thì mọi topic ra đúng một tên: 3 chuyện lên 8 chuyện.
- Độ dài tên ở giữa: 41 ký tự xuống 33.

Bốn tên còn lỗi của prompt mới:

| Tên | Lỗi |
|---|---|
| Giáng sinh 2026 tại Nhà thờ Đức Bà Sài Gòn | Chỉ là một phần |
| Bitcoin lao dốc về vùng 40.000 USD | Dính mức giá lúc đó |
| LPBank V.League 1 2026/27 | Lấy cả mùa giải dù prompt cấm. Prompt cũ cũng vậy |
| Hà Nội đào vỉa hè cuối năm để kịp giải ngân | Viết nghi vấn như sự thật |

## Khác lần thử trước ở đâu

[writer-prompt](../writer-prompt/REPORT.md) thêm một câu dặn chung và một ví dụ, không đạt (3 xuống 3 trên 10). Lần này có thứ tự chọn chuyện, danh sách từ cấm và 17 ví dụ đúng, sai kèm lý do.

## Giới hạn

- **Chấm chưa thật sự mù.** Tên đã trộn A, B, nhưng `matter` của prompt mới có văn phong riêng ("gồm…") nên dễ đoán. Người chấm cũng là người viết prompt.
- Người chấm đã đọc tên cũ của một phần nửa giữ kín trước khi viết prompt.
- Lỗi "sai" chủ yếu chấm qua câu chữ và dò từ, chưa đọc lại đủ 18 bài của từng topic.
- Mỗi topic chỉ viết một lượt. Trên nửa để chỉnh, kết quả có đổi giữa các lượt.
- **Chưa chạy trong pipeline.** Chưa biết tên rộng hơn làm bước nối, soát và gộp thay đổi thế nào.
- 7 trên 68 topic đổi lĩnh vực so với prompt cũ dù luật chọn lĩnh vực không đổi. Đáng để ý: "Tăng Duy Tân cầu hôn Bích Phương" đổi từ DRAMA sang ENTERTAINMENT ở 2 trên 3 topic, trong khi luật ghi đời tư người nổi tiếng là DRAMA.

## Đưa vào pipeline

Prompt trong `topic_writer.py` (`topic-writer-v6`) khớp từng dòng với bản đã thử, trừ một chỗ: luật Drama thêm ví dụ "hẹn hò, cầu hôn, ly hôn, cãi nhau". Thử lại 22 topic: cả 4 cụm "Tăng Duy Tân cầu hôn Bích Phương" về DRAMA. Vẫn có lúc lọt: một lượt ra "Trương Ngọc Ánh bị truy tố chiếm đoạt tài sản".

Cùng bản này có rào cắt câu tiếng Anh: thử trên 37.024 câu đã lưu thì cắt đúng 2 câu tiếng Anh thật, không cắt nhầm câu nào.

## Chi phí

202 lời gọi trả phí: 1,36 triệu token vào, 0,28 triệu token ra. API không trả về số tiền.

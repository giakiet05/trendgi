# Đáp án lưng chừng ở lời gọi 1: không đạt, giữ luật đang chạy

Chấm ngày 27/12/2026 trên câu trả lời đã lưu của Jev, 0 đồng. Tiêu chí commit trước khi chấm ([README](README.md)).

| Tiêu chí | Kết quả | |
|---|---|---|
| 1. Prod lấy lại ít nhất một phần ba số lần nối đúng bị mất | 6 trên 38 (80 lên 86, Gemma 118) | **Không đạt** |
| 2. Bộ 66k lấy lại ít nhất một nửa số run bị mất | 50 trên 61 | Đạt |
| 3. Cụm nối sai tăng tối đa 2 | Tăng 3 (Vũ Linh 1, Quán Nhà Haha 2) | **Không đạt** |
| 4. Không nối nhầm cụm từng thành topic mới | 0 trên 38 | Đạt |

- Phần lấy lại ở bộ 66k gần như nằm trọn ở một chuyện: hiến tạng, 8 lên 52 run. Nhận luật này là chỉnh cho khớp đúng một chuyện.
- Ở prod, phần lớn lần nối bị mất không phải đáp án lưng chừng nên luật không chạm tới.

**Quyết định:** không đưa vào pipeline, không thử biến thể khác. Rủi ro Jev tách chuyện cũ thành topic mới vẫn còn. Lời gọi 6 có thể gộp lại ở run sau; đợt backtest đếm riêng số topic của chuyện hiến tạng và Mr Pips.

Chạy lại: `python3 score.py <experiments/topic-questions> <thư mục câu trả lời>`.

# 1. Chốt đầu vào (`SEAL_INPUT`)

**Tóm tắt.** Scraper vẫn đẩy bài vào Kafka trong lúc pipeline chạy. Bước này chốt run sẽ đọc từ bản ghi nào tới bản ghi nào, và lấy "bây giờ" là lúc nào. Nhờ vậy chạy lại vẫn ra cùng kết quả.

## 1. Vào và ra

| | |
|---|---|
| **Nhận** | Số bản ghi Kafka đang giữ, chỗ dừng của run trước, giờ cào thành công của từng nguồn |
| **Trả** | Khoảng bản ghi phải đọc, mốc thời gian T, tình trạng từng nguồn |
| **Ghi vào** | `pipeline_runs` (server lưu) |
| **LLM** | Không |

## 2. Ví dụ (minh họa)

Run trước dừng ở bản ghi 1.000 của nguồn TikTok. Run này bắt đầu lúc 11:00, Kafka đang có tới bản ghi 1.250.

- Run này đọc bản ghi 1.000 tới 1.249, và T = 11:00.
- Lúc 11:01 scraper đẩy thêm bản ghi 1.250. Run này không đọc, run sau mới đọc.
- Bước 6 lỗi, 13:00 mới bấm chạy lại. Run vẫn dùng đúng khoảng cũ và T = 11:00, không phải 13:00.

## 3. Cách chạy

![Chốt đầu vào](images/01-seal-input.png)

- **Ô 2.** Chỗ đọc chỉ tiến khi cả run **hoàn tất**. Run hỏng thì run sau đọc lại đoạn đó, bước 2 bỏ qua bài đã lưu nên không bị trùng.
- **Ô 3.** Lần chạy đầu tiên cũng đọc từ bản ghi cũ nhất, nhưng không cảnh báo.
- **Ô 4.** Ghi ngay ở đây để chạy lại vẫn thấy đúng tình trạng lúc đó, dù nguồn đã sống lại.

Có ba loại run:

| Loại | Đọc Kafka | Dùng khi |
|---|---|---|
| Thu thập (`INGEST`) | Có | Chạy hằng ngày theo lịch |
| Xử lý lại (`REPROCESS`) | Không, lấy bài đã lưu | Đổi luật làm sạch |
| Đánh giá (`EVALUATE`) | Không, T là một mốc quá khứ | Thử nghiệm, backtest |

## 4. Các con số

| Số | Ý nghĩa | Chỉnh ở đâu |
|---|---|---|
| 6 giờ | Khoảng cách giữa hai run | Trang lịch chạy |
| 14 ngày | Kafka giữ bài bao lâu | Cấu hình Kafka |

## 5. Vì sao làm vậy

- **Không chốt thì mỗi bước thấy một tập bài khác nhau**, và lỗi nào cũng khó tìm lại nguyên nhân.
- **Có Kafka ở giữa** nên scraper và pipeline không phải chờ nhau. Pipeline nghỉ một ngày thì bài vẫn nằm đó.

## 6. Giới hạn

- Pipeline nghỉ quá 14 ngày thì mất bài. Hệ thống đếm và báo số bài đã mất.
- Tự tay xóa rồi tạo lại Kafka topic có thể sót bài mà không báo, phải đặt lại chỗ đọc bằng tay.

## 7. Hội đồng có thể hỏi

**Sao không xử lý từng bài ngay khi tới (streaming)?** Gom cụm cần nhìn cả 7 ngày bài cùng lúc. Chạy 6 giờ một lần là đủ để theo trend tính bằng ngày.

**Hai run chạy chồng nhau thì sao?** Không thể. Server chỉ cho một run hoạt động tại một thời điểm.

## Code

- [seal_input.py](../../../apps/processor/src/trend_processor/steps/seal_input.py)
- [run.go](../../../apps/server/internal/pipeline/model/run.go): loại run, thứ tự bước, trạng thái

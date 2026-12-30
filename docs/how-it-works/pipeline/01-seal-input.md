# 1. Chốt đầu vào (`SEAL_INPUT`)

> **Bước 1 chốt mốc thời gian và khoảng offset cho cả run, để các bước không bị lệch dữ liệu, cả lúc đang chạy lẫn khi retry/resume.**

**Bối cảnh.** Scraper và pipeline chạy độc lập với nhau:

- **Scraper** cào suốt ngày, có bài nào thì đẩy vào Kafka bài đó.
- **Kafka** giống một hàng chờ. Mỗi lần cào được một bài là thêm một **bản ghi** vào cuối hàng, đánh số tăng dần. Số đó gọi là offset. Mỗi nguồn có một hàng riêng.
- **Pipeline** cứ 6 giờ chạy một lần, lấy những bài mới vào hàng từ lần trước.

Vấn đề: một run mất khoảng 20 tới 30 phút, và trong lúc đó bài mới vẫn vào hàng. Không vạch ra điểm dừng thì không biết bài nào thuộc run này, bài nào để run sau.

## 1. Input, output

| | |
|---|---|
| **Input** | Số bản ghi Kafka đang giữ, chỗ dừng của run trước, giờ cào thành công của từng nguồn |
| **Output** | Khoảng bản ghi phải đọc, mốc thời gian T, tình trạng từng nguồn |
| **Ghi vào** | `pipeline_runs` (server lưu) |
| **LLM** | Không |

### JSON mẫu

Run thật trên prod, 11:00 ngày 15/12/2026, được kể lại ở [mục 2](#2-ví-dụ-thật). Chỉ giữ 2 trong 5 nguồn.

**Input**, chỗ dừng của run trước:

```json
{
  "kind": "INGEST",
  "previous_offsets": [
    { "topic": "raw-tiktok", "partition": 0, "start_offset": 42353, "end_offset": 44169 },
    { "topic": "raw-youtube", "partition": 0, "start_offset": 62209, "end_offset": 63836 }
  ]
}
```

**Output:**

```json
{
  "offsets": [
    { "topic": "raw-tiktok", "partition": 0, "start_offset": 44169, "end_offset": 45796 },
    { "topic": "raw-youtube", "partition": 0, "start_offset": 63836, "end_offset": 65298 }
  ],
  "evaluated_at": "2026-12-15T04:00:11.779Z"
}
```

- `start_offset` là bản ghi đầu tiên phải đọc. `end_offset` là chỗ dừng, **không** đọc bản ghi mang số này.
- `start_offset` mới bằng đúng `end_offset` cũ, nên không sót và không đọc trùng.
- `evaluated_at` là mốc T.
- Bản hiện tại còn có `source_last_success`, giờ cào thành công gần nhất của từng nguồn. Run này chạy trước khi có trường đó.

## 2. Ví dụ thật

Hàng TikTok trên prod, sáng 15/12/2026, giờ Việt Nam:

| Giờ | Chuyện gì xảy ra | Hàng TikTok |
|---|---|---|
| 05:00 | Run trước chốt đầu vào | Đọc tới bản ghi 44.168, chỗ dừng là 44.169 |
| 09:01 | Scraper cào một bài về Giám đốc Ngoại vụ HEINEKEN Việt Nam | Bản ghi này mang số 44.169 |
| 10:09 | Scraper cào một bài về vụ 3 nữ cán bộ xã ở Thanh Hóa | Bản ghi này mang số 45.795 |
| **11:00** | **Run này chốt đầu vào** | **Đọc 44.169 tới 45.795, tức 1.627 bản ghi. T = 11:00** |
| 11:30 | Run này xong | Chỗ dừng mới là 45.796 |

Bốn nguồn kia cũng được chốt cùng lúc theo cách này. Tổng cộng run đọc 8.706 bản ghi.

**Hai tình huống cho thấy vì sao phải chốt** (giả định, vẫn trên run này):

| Tình huống | Có chốt | Không chốt |
|---|---|---|
| 11:05, run đang chạy thì scraper đẩy thêm bản ghi 45.796 | Để dành cho run 17:00 | Bước lưu bài chưa thấy, bước sau lại thấy. Các bước làm trên những tập bài khác nhau |
| Bước 6 hỏng, 13:00 mới bấm chạy lại | Vẫn đúng 1.627 bản ghi đó, T vẫn là 11:00 | T thành 13:00. "24 giờ qua" bị dời đi 2 tiếng, số đếm của trend khác lần chạy đầu |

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

---

**Tiếp theo:** [Bước 2. Lưu bài vào database](02-store-observations.md)

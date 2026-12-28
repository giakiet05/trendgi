# 5. Chọn bài để phân tích (`SELECT_DOCUMENTS`)

**Tóm tắt.** Lấy mọi bài đăng trong 7 ngày trước mốc T rồi chốt thành một danh sách. Mọi bước sau và mọi lần chạy lại đều dùng đúng danh sách này.

## 1. Vào và ra

| | |
|---|---|
| **Nhận** | Văn bản sạch từ [bước 4](04-build-documents.md) |
| **Trả** | Danh sách bài của run |
| **Ghi vào** | `run_documents` |
| **LLM** | Không |

## 2. Ví dụ thật

Run 06:00 ngày 15/12/2026 lấy 53.204 bài:

| Facebook | Báo | YouTube | TikTok | Threads |
|---:|---:|---:|---:|---:|
| 16.601 | 15.168 | 8.460 | 8.262 | 4.713 |

## 3. Cách chạy

![Chọn bài](images/05-select-documents.png)

## 4. Các con số

| Số | Ý nghĩa | Chỉnh được |
|---|---|---|
| 7 ngày | Cửa sổ phân tích | Có, từ 2 tới 14 ngày |

## 5. Vì sao làm vậy

- **7 ngày** đủ dài để thấy cả một chuyện và so hôm nay với những ngày trước, đủ ngắn để không lẫn chuyện cũ.
- **Không giới hạn mỗi nguồn.** Nếu mỗi nguồn chỉ được chiếm 35%, một nguồn sập sẽ kéo số đếm của nguồn khác xuống theo, và trend trông như đang giảm. Chuyện một nguồn áp đảo để [bước mở trend](12-detect-trends.md) lo, vì nó đòi ít nhất 3 nguồn.

## 6. Giới hạn

- Chuyện kéo dài hơn 7 ngày thì bài cũ rơi ra khỏi cửa sổ. Topic vẫn còn, chỉ có số đếm là của 7 ngày gần nhất.

## 7. Hội đồng có thể hỏi

**Facebook và báo chiếm 60%, có lệch không?** Có lệch về số bài. Vì vậy trend không chỉ dựa vào số bài mà còn cần 10 kênh và 3 nguồn khác nhau.

## Code

- [select_documents.py](../../../apps/processor/src/trend_processor/steps/select_documents.py)

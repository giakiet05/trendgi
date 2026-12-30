# 5. Chọn bài để phân tích (`SELECT_DOCUMENTS`)

> **Bước 5 chốt danh sách bài trong 7 ngày trước mốc T, để mọi bước sau phân tích trên cùng một tập bài.**

**Tóm tắt.** Lấy mọi bài đăng trong 7 ngày trước mốc T rồi chốt thành một danh sách. Mọi bước sau và mọi lần chạy lại đều dùng đúng danh sách này.

## 1. Input, output

| | |
|---|---|
| **Input** | Văn bản sạch từ [bước 4](04-build-documents.md) |
| **Output** | Danh sách bài của run |
| **Ghi vào** | `run_documents` |
| **LLM** | Không |

### JSON mẫu

**Input**, mốc T và tham số của run:

```json
{
  "kind": "EVALUATE",
  "evaluated_at": "2026-12-14T23:00:00Z",
  "parameters": { "cluster_window_hours": 168, "discovery_scope": "all" }
}
```

**Output**, mỗi bài được chọn là một dòng `run_documents`:

```json
{
  "run_id": "01a2b408…",
  "document_id": "37093c8c…",
  "source": "youtube",
  "channel": "youtube:UCCyu20O…",
  "published_at": "2026-12-13T12:18:26Z"
}
```

23:00 giờ UTC là 06:00 ngày 15/12 giờ Việt Nam. Bước 7, 8, 9 điền thêm vào chính dòng này.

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

---

**Tiếp theo:** [Bước 6. Đổi văn bản thành vector](06-embed-documents.md)

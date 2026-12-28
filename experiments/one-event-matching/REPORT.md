# Kết quả thử nối cụm với khóa mềm và tên đã gộp

Ngày 28/12/2026. Tiêu chí ở [README](README.md), viết trước mỗi lần gọi LLM.

**Phần nối cụm đạt cả hai tiêu chí, nhưng tiêu chí một chỉ vừa chạm mốc. Phần tóm tắt mảng chưa đạt: sai 3/27, mốc là 5%.**

## 1. Nối cụm

| Tiêu chí | Mốc | Kết quả | |
|---|---|---|---|
| Cụm từng đẻ topic trùng về đúng topic | 64/80 | **64/80** | Đạt, vừa chạm |
| Nối nhầm cụm chuyện mới | tối đa 3/70 | **1/70** | Đạt |

### 80 cụm từng đẻ topic trùng

| Bây giờ ra sao | Không khóa mềm | Có khóa mềm |
|---|---:|---:|
| Về đúng topic | 44 | 64 |
| Vào một topic khác của cùng sự kiện | 9 | 9 |
| Bị loại vì không phải một chuyện | 5 | 5 |
| Lại đẻ topic mới | 22 | **2** |

- 9 cụm "topic khác" đều là hai sự kiện có sẵn vài topic trùng: Giáng sinh 2026 (8) và Đại hội Thể thao toàn quốc (1). Đây là phần việc của bước gộp.
- Khóa mềm cứu 20 cụm. Không có nó thì trượt tiêu chí.

### 70 cụm chuyện mới

17 cụm được nối, 3 trong đó do khóa mềm. Đọc tay bài mẫu từng cụm:

| Nối vào | Số cụm | Đúng? |
|---|---:|---|
| Giáng sinh 2026 | 10 | Đúng, luật 5 |
| Đại hội Thể thao toàn quốc | 2 | Đúng, luật 5 |
| Vụ Jensen Huang | 2 | Đúng, luật 4 lấy chính vụ này làm ví dụ |
| V-League 2026/27 | 1 | Đúng |
| Đan Thy qua đời | 1 | Đúng |
| Nắng nóng bất thường ở miền Bắc | 1 | **Nhầm**: cụm nói về đợt không khí lạnh ngay sau đó |

Cụm nối nhầm được LLM cho 0,90, không liên quan tới khóa mềm.

### Hai nhóm canh

- Từng nối đúng: 79/80 vẫn đúng, 1 cụm bị loại.
- Từng bị loại: 78/80 vẫn bị loại. Một cụm gồm nhiều vụ án mạng bị khóa mềm kéo vào "Vụ án mạng tại Đồng Nai", đây là nối sai. Một cụm sinh topic mới.

### Ba ca từng nối sai

| Ca | Bây giờ |
|---|---|
| Vũ Linh | Không nối nữa, xác suất 0,34 |
| Quán Nhà Haha, run 53 | Không nối nữa, bị loại vì không phải một chuyện |
| Quán Nhà Haha, run 52 | **Vẫn nối**, xác suất 0,59 |

Đọc 30 bài mẫu của ca còn lại: khoảng 18 bài nói về Quán Nhà Haha, phần còn lại là quán ăn và món ăn. Topic được chọn là đúng chương trình, nhưng cụm mang theo khoảng 40% bài lạc. Khóa mềm không sửa được cụm lẫn.

### Dòng "Also covers"

Chưa thấy tác dụng rõ. Ở 55 lần topic đúng có dòng này, xác suất chỉ tăng trung bình 0,03, không cụm nào vượt ngưỡng nhờ nó. Nó cũng không gây hại. Giữ lại vì gần như không tốn gì, nhưng không được kể là lý do đạt.

## 2. Prompt tóm tắt mảng

| Tiêu chí | Mốc | Lần một, `v1` | Lần hai, `v2`, bài chưa đọc |
|---|---|---|---|
| Có chi tiết sai hoặc không có trong bài | tối đa 5% | 6/43 (14%) | **3/27 (11%)**, chưa đạt |
| Nói một chuyện cụ thể | từ 85% | 38/43 (88%) | 27/27 |
| Không bỏ sót, không nhắc tới bài đăng | 0 | 1 | 0 |
| Dài quá 45 từ, không đặt tiêu chí | | 9/43 | 0/27 |

- **Lỗi lần một:** nhồi hai, ba chuyện vào một câu rồi gán nhầm người. Ví dụ ghi GS Jeffrey I. Gordon đoạt Giải Chính của VinFuture, trong khi ông đoạt Giải Đặc biệt.
- **Đã sửa:** mỗi tóm tắt chỉ kể một chuyện, và mỗi bài đưa vào có ngày đăng.
- **Lỗi còn lại:** cả ba đều do LLM đoán từ tiêu đề cụt. Hai lỗi ở giải Liên Quân AIC 2026, ví dụ "Sai lầm đáng tiếc khiến nỗ lực của Bầy Sói đổ bể" bị viết thành "BME thua". Một lỗi ở gian hàng OCOP.

Chạy `v2` trên đúng bài của lần một thì cả 6 lỗi cũ đều hết, nhưng có 1 lỗi mới: gán cú gối bay cho tên câu lạc bộ thay vì võ sĩ. Số này chỉ để so, không dùng để kết luận.

Trượt hai lần nên dừng, không sửa tiếp. **Kiệt cho qua ngày 28/12/2026** ở mức 3/27, mốc 5% giữ nguyên trong báo cáo. Code đang dùng `v2` vì hơn `v1` ở cả ba tiêu chí.

## 3. Giới hạn

- Chấm từng cụm rời. Chưa biết cả dây chuyền nhiều run ra sao, phần đó chỉ backtest trả lời được.
- Mức 64 đã biết trước từ câu trả lời của đợt 1, và chỉ cần lệch một cụm là trượt.
- 8 ca của chuỗi `overhaul3-*` dùng tên topic cũ, chưa viết lại bằng prompt mới.
- Tóm tắt lần hai dùng cùng 10 topic, chỉ khác bài. Giáng sinh và Ngoại hạng Anh không có bài trong database lab nên chưa thử.
- Người chấm là Claude, cũng là người viết prompt và luật.

## 4. Chi phí

318 cụm tốn 1,46 triệu token Jev. Ba lượt tóm tắt tốn 94 nghìn token vào và 9 nghìn token ra của DeepSeek. Ước tính dưới 0,1 USD.

## 5. Chạy lại

`score.py` chạy được ngay trên `results/`, không gọi LLM:

```bash
PYTHONPATH=apps/processor/src:packages/contracts/src python3 experiments/one-event-matching/score.py experiments/one-event-matching/results/jobs.json experiments/one-event-matching/results/answers.jsonl --rows
```

`results/summaries.jsonl` giữ mọi tóm tắt, câu sai có thêm trường `wrong`. Bài gốc không nằm trong repo.

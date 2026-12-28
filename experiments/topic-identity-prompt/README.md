# Thử prompt danh tính có luật cụ thể và ví dụ

**Câu hỏi:** thay lời dặn chung ("viết bền") bằng luật cụ thể và bảng ví dụ thì tên và `matter` có hết dính vào một giai đoạn không, mà không bị quá rộng?

Lần thử trước ([writer-prompt](../writer-prompt/REPORT.md)) thêm một câu dặn chung với một ví dụ và **không đạt**.

## Luật Kiệt chốt

- Một sự kiện chỉ có một topic. Bóng chuyền, pickleball, MMA tại Đại hội Thể thao đều là topic Đại hội Thể thao.
- Danh tính chứa cái chung, không chứa cái riêng.
- Không có giai đoạn (bán kết, tập 5, khai mạc). **Năm thì phải giữ:** "Giáng sinh 2026" là đúng.

## Data

179 topic của chuỗi backtest `v0924-prod`, dựng lại đúng đầu vào lúc topic mới sinh. Các topic từng bị gộp với nhau tính là một câu chuyện: 98 câu chuyện, chia đôi bằng SHA-256.

- **49 câu chuyện để chỉnh prompt** (`dev`).
- **49 câu chuyện giữ kín** (`test`), chỉ chạy một lần sau khi chốt prompt. Mỗi câu chuyện lấy tối đa 3 topic đầu tiên.

Người chấm đã đọc tên cũ của một phần nửa giữ kín khi bàn về lỗi này, nên nó không kín hoàn toàn. Prompt không dùng sự kiện nào trong bộ thử làm ví dụ.

## Cách chấm

Cùng đầu vào, prompt đang chạy (`topic-writer-v5`) và prompt mới, mỗi bên một lượt, `deepseek/deepseek-v4.1-flash`. Người chấm là Claude, đọc tên, `matter` và bài nguồn. Bốn lỗi:

- **`stage`**: tên dính một giai đoạn, một bước, một kết quả hoặc một phần của sự kiện lớn hơn có tên.
- **`matter_stage`**: như trên, cho `matter`.
- **`broad`**: tên không cho biết là chuyện nào (chỉ là một người, công ty, lĩnh vực, giải cả năm).
- **`wrong`**: tên hoặc `matter` có chi tiết trái với bài, hoặc coi lời buộc tội là sự thật.

## Đạt khi, trên nửa giữ kín

1. Số tên `stage` giảm ít nhất một nửa.
2. `broad` không tăng quá 1.
3. `wrong` không tăng quá 1.

## Chạy lại

`set.json` có nguyên văn bài cào nên nằm ngoài repo (`$WORK`). `running.json` gồm `instructions` và `schema` của `topic_writer.py`.

```bash
docker exec -i overhaul-processor-1 python - < export_set.py > "$WORK/set.json"
```

```bash
python3 build_jobs.py "$WORK" test new | docker exec -i overhaul-processor-1 python -c "$(cat run_writer.py)" > "$WORK/ans-test-new-a.jsonl"
```

```bash
python3 blind.py "$WORK"
```

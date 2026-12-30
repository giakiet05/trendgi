# RAM của các bước nặng trong processor (30/12/2026)

**Kết quả:** bản mới dùng ít RAM hơn ở mọi phép đo, kết quả giống hệt bản cũ ở mọi cặp đã so. Mức 150.000 bài **chưa đo**.

Cũ là v0.9.32 (`e45b974e`), mới là nhánh `feat/v0.9.33-system-load`. RAM là mức cao nhất của riêng tiến trình Python, không tính Spark.

| Bước | Số bài | Cũ (MB) | Mới (MB) | Kết quả giống hệt |
|---|---:|---:|---:|---|
| Nạp vector | 20.000 | 305 | 225 | Có |
| Nạp vector | 40.000 | 547 | 385 | Có |
| Lọc bài lạc đề | 20.000 | 696 | 224 | Có |
| Lọc bài lạc đề | 40.000 | 1.328 | 386 | Có |
| Lọc bài lạc đề | 95.000 | chưa đo | 828 | Chưa so với bản cũ |
| Gom cụm | 20.000 | 1.171 | 1.093 (trước khi dùng chung bảng vector) | Có |
| Gom cụm | 40.000 | 1.549 | 1.256 | Có |
| Gom cụm | 95.000 | chưa đo | 2.031 | Chưa so với bản cũ |

- Gom cụm 95.000 bài mất 186 giây, trong đó UMAP 170 giây. Ở 40.000 bài, cũ 102 giây và mới 105 giây.
- **Ước tính, chưa đo:** gom cụm 150.000 bài khoảng 2.800 MB, tính theo đà tăng từ 40.000 lên 95.000 bài.
- **RAM còn giữ sau khi gom cụm:** 378 MB sau khi nạp thư viện, 615 tới 620 MB sau khi gom cụm. Gom thêm hai lần nữa vẫn 620 MB, nên không phải rò rỉ.

## Giới hạn

- Dữ liệu giả lập: 60 chuyện, một phần ba số bài không thuộc chuyện nào, vector 1.024 chiều. MongoDB được thay bằng hàm sinh vector, nên không tính thời gian đọc thật.
- Đo từng bước trong tiến trình riêng, chưa đo cả lượt.
- Chạy trên máy x86, giới hạn 6 CPU. Prod là ARM, 1,2 CPU.

## Chạy lại

Từ gốc repo, image dựng bằng `docker build -f apps/processor/Dockerfile -t trendgi-processor:v0933 .`. Bản cũ lấy bằng `git archive e45b974e apps/processor/src | tar -x -C <thư mục>`, rồi thay đường dẫn gắn vào `/src`.

```bash
docker run --rm --memory 2600m --memory-swap 2600m --cpus 6 -e PYTHONPATH=/src:/x -v $PWD/apps/processor/src:/src:ro -v $PWD/experiments/processor-memory:/x:ro --entrypoint python trendgi-processor:v0933 -W ignore /x/measure.py cluster 95000
```

Bước chọn được: `idle`, `load`, `filter`, `cluster`. Phần RAM còn giữ: thay bằng `/x/residue.py 5000 20000 5000`.

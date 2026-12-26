# ADR-0045: Trần tỷ lệ nguồn ở SELECT_DOCUMENTS

> Status: Superseded by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)<br>
> Date: 2026-12-05<br>
> Liên quan: [báo cáo lab](../../experiments/source-share-cap/REPORT.md)

## Bối cảnh

Run prod 14:00 VN ngày 05/12/2026 có news chiếm 59% document đầu vào clustering, TikTok chỉ 1%. Lệch nguồn không đến từ việc đếm trùng, vì processor đã dedup theo item. Nó đến từ việc báo đăng nhiều bài hơn hẳn, cộng với các scraper mạng xã hội bị hạn chế (captcha TikTok, limit Facebook). Clustering vì vậy bị news chi phối, và trend nghiêng về những gì báo viết. Nhóm cân nhắc ba hướng:

- **A**: giảm news ngay ở khâu cào. Cách này mất dữ liệu thật.
- **B**: giới hạn tỷ lệ mỗi nguồn ở SELECT_DOCUMENTS.
- **C**: cân trọng số theo nguồn khi chấm trend. Cách này đụng nhiều chỗ và phải backtest lại toàn bộ.

## Quyết định

Chọn **B**, bật trên prod ở mức **50%**.

1. Processing config có thêm `source_max_share` (số trong [0,2, 1]). SELECT_DOCUMENTS hạ các nguồn lớn nhất về cùng một mức trần (water-filling) sao cho không nguồn nào vượt `max_share` của tổng document được giữ. Nếu `max_share` nhỏ hơn 1/k (k là số nguồn) thì nâng lên 1/k. Giá trị `1` hoặc để trống nghĩa là tắt. Áp dụng cho cả recipe mặc định và recipe compose. Run ghi thêm counter `documents_capped_<source>`.
2. Item bị bỏ được chọn theo `sha256(seed:content_item_id)`, không lấy mẫu ngẫu nhiên lại mỗi run. Nhờ đó item đã giữ ở một run vẫn được giữ ở các run sau còn chứa nó, và topic không bị xáo trộn chỉ vì lấy mẫu.
3. Server seed giá trị từ `PROCESSING_SOURCE_MAX_SHARE` (compose: `0.5`). Config đã lưu từ trước chưa có field này cũng nhận giá trị env (`withEnvironment`). Sau đó chỉnh trên form Processing config.
4. Không dùng luật chọn của plan v0.8 3.3 cho thay đổi này. Lab trên bộ 66k (news 44%) cho thấy trần 35% làm % kỳ vọng đạt giảm từ 83,33 xuống 78,57 và 76,19. Nhưng bộ nhãn được gán trên dữ liệu nghiêng về news, và sự kiện nhỏ trong bộ nhãn chủ yếu được nhận ra qua bài báo. Điểm giảm vì thế đo độ khớp với bộ nhãn lệch news, không đo được bias nguồn mà quyết định này nhắm tới.

## Hệ quả

- Trên prod ngày 05/12, trần 50% cắt khoảng 2,6k bài news (31%). News chỉ còn ngang tổng các nguồn khác.
- Bài bị cắt không tính vào evidence và volume của trend. Sự kiện chỉ có trên báo sẽ yếu đi, ca nhỏ như ECCO có thể không lên được trend. Đó là cái giá được chấp nhận để đổi lấy cân bằng nguồn.
- Trần không thêm bài mạng xã hội. Đa dạng nguồn thật vẫn phụ thuộc vào scraper.
- Backtest series đọc config từ Mongo, nên các series mới cũng chạy với trần. So với series cũ thì phải tính thêm thay đổi này.
- Theo dõi thành phần nguồn của các trend sau khi bật. Có thể hạ trần xuống 45% hoặc bỏ hẳn qua form mà không cần deploy.

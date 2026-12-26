# Kết quả backtest v0.9.24

> Tiêu chí ở [README.md](README.md), commit trước khi chạy. Không đổi luật, tham số hay tiêu chí sau khi thấy số.

**Dùng được cho báo cáo khóa luận, nhưng chưa phải tốt hơn về mọi mặt.** Ba trong bốn tiêu chí đạt. Tiêu chí trend lẫn nằm đúng ở mức cho phép, đọc chặt hơn một chút là hụt. Đổi lại có thêm lỗi mới: trend trùng, sống khoảng một run rồi mới được gộp. Lỗi này đã sửa sau backtest, xem [bên dưới](#sửa-sau-backtest).

## Bốn tiêu chí

| # | Số đo | Lần trước | Lần này | Đạt khi | Kết luận |
|---|---|---:|---:|---|---|
| 1 | Trend lẫn chuyện, prod | 12 (đã sửa, trước ghi 11) | 8, đọc chặt là 9 | Tối đa 8 | Sát mức, không chắc |
| 2 | Topic thừa, prod | 10 | 4, tính cả ca còn tranh cãi là 5 | Tối đa 5 | Đạt |
| 3 | Kỳ vọng, 66k | 57/70 | 55/71 | Từ 52/70 | Đạt |
| 4 | Sự kiện lớn có trend, 66k | 11/12 | 12/12 | Từ 10/12 | Đạt |

France unrest, Halloween, iPhone Duo và hiến tạng đều còn trend, không chuyện nào rớt.

**Về tiêu chí 1:** lần đọc đầu ra 7. Đọc lại thì trend cứu người trước mũi tàu hỏa có 9/14 bài nói chuyện khác, nên thành 8. Chuỗi cũ có trend y hệt, bốc trúng đúng 14 bài đó và cũng từng ghi là sạch, nên mốc cũ đúng ra là 12. Trend nắng nóng miền Bắc còn sát ranh: 8/14 bài nói về đợt lạnh hoặc El Nino. Tính nó là lẫn thì thành 9 và hụt.

## Số báo kèm

| | Lần trước | Lần này |
|---|---:|---:|
| Prod: trend mở ra | 46 | 64 |
| Prod: chuyện có trend sạch | 33 (đã sửa, trước ghi 34) | 40 |
| Prod: trend trùng, sau đó tự gộp | 1 | 14 |
| Prod: topic tạo ra / lần gộp topic | 104 / 5 | 179 / 81 |
| 66k: trend mở ra | 15 | 23 |
| 66k: trend trùng, sau đó tự gộp | 0 | 7 |
| 66k: trend sai | 2 | 2 |
| 66k: ARI, mọi bài | 0,864 | 0,807 |
| 66k: ARI, chỉ tính bài được giữ | 0,932 | 0,878 |
| 66k: topic của hiến tạng / Mr Pips | 1 / 1 | 1 / 1 |

- **Thời gian mỗi run:** prod 0,8–2,2 phút (giữa 1,6), 66k 0,5–1,2 phút (giữa 0,8). Vector có sẵn, không phải embed.
- **Token:** prod 26,3 triệu vào, 2,09 triệu ra. 66k 9,99 triệu vào, 0,71 triệu ra.
- **Tiền LLM:** tối đa khoảng 1,9 USD cho prod và 0,6 USD cho 66k theo giá niêm yết. Đây là mức trần: bước phân tích dùng cả hai model mà số token không tách, nên tính hết theo giá model đắt hơn.
- **Lỗi kỹ thuật:** không run nào lỗi hay phải chạy lại. Một topic ở run 57 của 66k nhận bài phân tích không đủ.

## Những gì tệ hơn

1. **Trend trùng.** Jev không nối cụm vào topic cũ thì cụm thành topic mới, và topic mới mở trend ngay trong run đó. Run sau mới so cặp và gộp. Ở prod, 13 trong 14 trend trùng sống đúng một run, tức khoảng 6 tiếng trên trang thật. Bảy trend là Đại hội Thể thao.
2. **Cùng một topic bị tạo rồi gộp lại nhiều lần.** Trong 81 lần gộp ở prod, 26 lần liên quan Đại hội Thể thao, 15 lần Nhà thờ Đức Bà, 8 lần "Lời thề non sông". Số topic thừa thấp là nhờ bước gộp dọn, không phải nhờ nối đúng ngay từ đầu.
3. **Gộp quá rộng.** Topic "Bóng chuyền tại Đại hội" nuốt cả các topic nói về toàn Đại hội, nên tên hẹp hơn nội dung. "Nhà thờ Đức Bà" nuốt vài topic Giáng sinh chung. Một lần gộp sai rõ: "tạm hoãn xuất cảnh vì nợ thuế" với "mạo danh thông tin cá nhân để lập doanh nghiệp". Mới chỉ đọc tên các cặp, chưa đọc bài.
4. **Gom được ít bài hơn ở 66k.** Vụ Mr Pips giảm từ 60% xuống 18% số bài, trend đóng ở run 51. Binance giảm từ 94% xuống 61%, iPhone Duo từ 93% xuống 84%. Bù lại Binance, Quán Nhà Haha và vụ trốn trại A2 ít lẫn hơn.
5. **Bốn chuyện sạch lần trước giờ không có trend sạch:** Meta lỗi (có topic, 64 bài, nhưng bước soát để ở mức theo dõi nên không mở trend), TECHFEST và PlayLeague (không thành topic), Giáng sinh (trend bị lẫn).

## Giới hạn

- Cả hai bộ data đều đã xem khi tìm lỗi và chọn luật, nên kết quả này **chưa chứng minh** pipeline chạy tốt trên data mới.
- Đổi cả model lẫn luật cùng lúc, không tách được phần nào do đâu.
- Chuỗi này chạy với Jev và DeepSeek. Prod đang dùng model khác, câu hỏi nối topic mới chưa đo với model đó.
- Một người đọc, biết chuỗi nào mới, và đã đếm sai một ca ở cả hai lần đọc. Chênh một hai trend không nói lên gì.
- Mỗi bộ chạy một lần. Đổi seed có thể làm lệch khoảng 5/70 kỳ vọng, nên 55/71 so với 57/70 coi như ngang nhau.
- Gói câu hỏi mới nguyên gói không đạt khi thử offline. Phần so cặp và câu nối topic mới được tách ra dùng sau khi đã thấy kết quả thử.

## Sửa sau backtest

> Làm **sau** khi thấy kết quả. Mọi số ở trên là của bản **chưa** có phần sửa này. Không chạy lại backtest.

Topic vừa sinh mà giống một topic cũ thì phải đợi run sau so cặp xong mới được mở trend. "Giống" dùng đúng hai ngưỡng chọn cặp đang có, không thêm ngưỡng hay lời gọi LLM. Topic mới không giống ai vẫn mở ngay.

Chạy luật này trên các trend đã lưu, xét những trend mở đúng lúc topic ra đời:

| Chuỗi | Trend trùng phải đợi | Trend khác bị trễ một run | Trend khác mở ngay |
|---|---:|---:|---:|
| `overhaul3-prod` | không có | 3 | 20 |
| `v0924-prod` | 14/14 | 5 | 33 |
| `overhaul3-regroup` | không có | 2 | 4 |
| `v0924-66k` | 7/7 | 1 | 10 |

- Một trong 5 trend bị trễ của `v0924-prod` là Đại hội Thể thao ở run cuối, thật ra cũng là trùng.
- Phép đếm dùng vector trung bình cuối chuỗi của topic, không phải lúc đó, nên số bị trễ có thể lệch một hai. Trend trùng thì chắc: cặp nào cũng chung ít nhất 76% số bài, trong khi ngưỡng là 30%.
- Hai chuỗi này chính là nơi thấy lỗi, nên con số chỉ cho biết luật chặn đúng lỗi đã thấy.
- Topic trùng vẫn được tạo ra rồi gộp ở run sau. Phần sửa này chỉ ngăn nó thành trend. Các mục 2 tới 5 ở trên còn nguyên.

## File

- [results/v0924-prod-reading.json](results/v0924-prod-reading.json): kết luận từng trend prod, chỉ có ID và số đếm, không có nội dung bài.
- [v0924-66k.json](../ground-truth/sets/benchmark-66k-v2/reports/v0924-66k.json) và [bản chỉ tính bài được giữ](../ground-truth/sets/benchmark-66k-v2/reports/v0924-66k-kept.json): điểm 66k. So với `overhaul3-regroup.json` cùng thư mục, đã chấm lại bằng cùng bộ chấm và ra đúng số cũ.

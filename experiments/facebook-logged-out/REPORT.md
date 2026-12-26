# Facebook không đăng nhập: đo và sửa (26/12/2026)

**Tạm được, chưa chứng minh chạy bền.** Bài nào cào được cũng gần như đủ thích, bình luận, chia sẻ (99,8%). Đã sửa lỗi làm mất khoảng 9% số bài và thêm bước mở lại bài đang tăng nhanh. Chưa chạy 24 giờ, và số kênh mỗi giờ an toàn mới chỉ đo trong khoảng nửa giờ.

## Số đo trước khi sửa

Stack 3090, bản cũ, không đăng nhập, từ 08:18 ngày 26/12/2026. Bốn lô đầu gồm 100 mục trong 0,48 giờ.

| Chỉ số | Giá trị |
|---|---:|
| Bài có đủ ba chỉ số | 516/517 (99,8%) |
| Bài mỗi Page (trung bình) | 6,1 |
| Bài mỗi từ khóa (trung bình) | 0,8; 12/20 từ khóa không có bài |
| Giây mỗi Page, tính cả nghỉ (trung vị / p90) | 12,2 / 18,9 |
| Tốc độ khi chỉ chạy Facebook | 209 mục/giờ |
| Dấu hiệu bị chặn | 0 |
| Bài đã tải về nhưng không đọc | 57 (9,3%), trên 14/72 lượt |
| Bài nhìn thấy nhưng bỏ vì cũ hơn lần cào trước | 114 |

Một lượt Page mất khoảng 8 giây: mở trang 1 giây, chờ 2–3 giây, còn lại là 2–3 lần cuộn. Không có bước nào thừa đáng kể.

**Kênh chỉ xem được khi đăng nhập:** 80 seed đã thử không đăng nhập, 4 seed hỏng, cả 4 cũng chưa từng cào được khi đăng nhập. Tới giờ chỉ biết một kênh thuộc loại này là `truyenhinhfptplayofficial`.

## Đã sửa

1. **Mất bài.** `self.bodies.append(response.body())` lấy danh sách trước khi tải nội dung; vòng cuộn thay danh sách trong lúc đó nên bài rơi vào danh sách cũ. Nay tải xong mới lấy danh sách, và chờ tối đa 2 giây cho response cuối.
2. **Giữ mọi bài nhìn thấy** trong 168 giờ. Trước đây ledger cắt còn khoảng 24 giờ, tuy lượt cào đã thấy bài đó rồi.
3. **Mã lỗi riêng:** `NOT_PUBLIC` và `LOGIN_REQUIRED` chỉ làm hỏng một kênh. Trước đây một kênh chuyển tới trang login làm server dừng cả nguồn cho tới khi admin mở lại. Ba kênh liền nhau bị chuyển tới login thì báo `FACEBOOK_THROTTLED`.
4. **Bị chặn thì chậm lại:** sau lượt bị chặn, khoảng nghỉ giữa các kênh gấp đôi (tối đa 8 lần), mỗi lượt sạch giảm 20%. HTTP 429 nay dùng mã `FACEBOOK_THROTTLED` để server nghỉ 45 phút; mã cũ chỉ được nghỉ 5 phút.
5. **DuckDuckGo từ chối** chỉ dừng từ khóa (1 giờ, rồi 2, 4, 6), không dừng Page và Group.
6. **Mở lại bài đang tăng nhanh:** bài 24–48 giờ tuổi, lần cuối thấy khi dưới 12 giờ tuổi, tối đa 5 bài mỗi lượt và 50 bài mỗi 24 giờ.

**Không phân biệt được** kênh cần đăng nhập với kênh không tồn tại: Facebook trả cùng một trang, cùng các khóa JSON. `saigontimes.vn` bị Facebook ẩn tại Việt Nam theo yêu cầu của Bộ Công an, cũng báo `NOT_PUBLIC`; không tìm cách vượt.

## Sau khi sửa

Cùng 10 kênh, chọn từ những lượt bị mất bài nên mức tăng ở đây cao hơn mức chung:

| | Bản cũ (stack) | Bản mới (probe) |
|---|---:|---:|
| Bài đọc được | 57 | 78 |
| Bài gửi đi | 41 | 67 |
| Có đủ ba chỉ số | | 67/67 |

Hai lần đo cách nhau dưới một giờ nên feed có thể đổi chút ít. Theo dõi từng response ở 2 kênh sau đó: đọc đủ 39/39 bài.

Mở lại link thật, so với lần thấy trước:

| Bài | Trước | Sau |
|---|---:|---:|
| Page `theanh28` | 914 | 11.907 |
| Group `groupyeubep` | 420 | 1.093 |
| Video `www.hanoionline.vn` | 39 | 36, mất số chia sẻ |

Vì vậy video và reel không được mở lại. Chúng chiếm khoảng 28% số bài.

## `posts_per_day`

Vẫn đúng khi tường đăng nhập cắt sớm. Phát lại 328 lượt cào đủ một ngày, chỉ giữ 8 bài đầu, rồi so với số thật:

| Kênh | Số lượt | Lệch dưới 2 lần |
|---|---:|---:|
| Dưới 8 bài/ngày | 126 | 100% |
| 8–20 bài/ngày | 123 | 94% |
| Từ 20 bài/ngày | 79 | 82% |

Không lượt nào ở trên có bài ghim làm sai số, và 18 lượt probe với cửa sổ 168 giờ cũng không. Rủi ro còn lại: bài ghim 1–7 ngày tuổi khiến lượt cào trông như đã thấy đủ một ngày, nên số bài/ngày bị tính thấp. Chưa gặp nên chưa sửa `scraper_shared`.

## Tương tác bị sót bao nhiêu

Đường tăng dựng từ 23.826 cặp quan sát liền nhau của prod: 6 giờ tuổi có 48% tương tác cuối cùng, 12 giờ 64%, 24 giờ 86%.

Mô phỏng trên 167 kênh, 10–13/12/2026, mỗi lượt thấy 9 bài:

| Nhịp cào | Lượt/ngày | Mở lại/ngày | Bài thấy được | Tương tác ghi được của bài đã thấy | Riêng 5% bài nóng nhất |
|---|---:|---:|---:|---:|---:|
| Server hiện tại (6/12/24 giờ) | 248 | 0 | 60% | 44% | 43% |
| Server hiện tại | 248 | 50 | 60% | 68% | 81% |
| Theo số bài nhìn thấy (3–24 giờ) | 391 | 0 | 81% | 44% | 43% |
| Theo số bài nhìn thấy | 391 | 46 | 81% | 63% | 75% |

Mô phỏng cho mở lại mọi bài; thực tế bỏ video và reel nên lợi ích thấp hơn.

## Số kênh mỗi giờ

- **Đã thấy:** 209 mục/giờ trong 0,48 giờ, cộng khoảng 47 lượt probe cùng IP, không có dấu hiệu chặn. Đây không phải mức an toàn cho cả ngày.
- **Sức chứa của làn chung với Threads:** ước khoảng 70 mục/giờ (25 mục Facebook mất 7 phút, một lô Threads 13 phút), tức khoảng 1.700 mục/ngày.
- **Cần:** 424 seed đã biết nhịp cần 529 lượt/ngày với luật hiện tại, 742 nếu đổi nhịp.

**Đề nghị cho hàng đợi (server):** với Facebook không đăng nhập, dùng `24 × 9 × 0,8 / posts_per_day` giờ, giới hạn 3–24 giờ. Số bài thấy được tăng từ 60% lên 81% trong mô phỏng. Phần này thuộc `apps/server` nên chưa sửa ở đây.

## Chưa chứng minh

- Chạy 24 giờ không bị dừng, và số kênh mỗi giờ an toàn.
- `LOGIN_REQUIRED`, nhịp chậm lại và nghỉ tìm kiếm mới chỉ qua unit test; chưa gặp ngoài thật.
- Sổ mở lại chạy qua nhiều ngày trên stack: mới test bằng unit test, mô phỏng và 3 link thật.
- Từ khóa cho rất ít bài. Chưa thử cách khác.

## Test

Docker, image `trendgi-facebook-scraper:queue`, mount source của nhánh, không mạng: Facebook 118 đạt, Chrome với trang giả 9 đạt, shared 140 chạy, đạt, 3 bỏ qua. Test mất bài đều hỏng khi gỡ bản sửa. Ruff sạch.

## Đo lại

```bash
docker logs deploy-facebook-scraper-1 > scraper.log 2>&1
```

```bash
docker exec deploy-kafka-1 /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic raw-facebook --partition 0 --offset 8804 --timeout-ms 10000 > events.jsonl
```

```bash
python3 experiments/facebook-logged-out/measure.py scraper.log events.jsonl --since 2026-12-26T01:18
```

`--since` nhận giờ UTC; đổi thành lúc deploy bản mới. `probe.py` cào tối đa 10 kênh mà không gửi Kafka. `simulate.py` cần `numpy` nên chạy trong image processor.

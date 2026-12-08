# ADR-0020: System mode và backtest có namespace trên database chính

> Status: Accepted<br>
> Date: 2026-11-23<br>
> Liên quan: v0.4.0-plan.md (local reference: `docs/plans/v0.4.0-plan.md`) đợt 4 và mục 3.6, [ADR-0018](0018-topic-matching-by-shared-items.md), [ADR-0019](0019-trend-lifecycle-v2.md)

## Bối cảnh

- **Muốn xem kết quả trên UI phải nhờ người khác chạy lệnh.** Từ v0.3, mọi thay đổi thuật toán (khớp topic, lifecycle) đều được kiểm chứng bằng chuỗi lab chạy lệnh trên máy dev. Muốn xem kết quả trên giao diện chính thì phải có người chạy lệnh giúp. Kiệt cần tự bấm trên UI để:
  1. Đặt lại vị trí đọc Kafka.
  2. Chạy lại chuỗi đánh giá ở các mốc thời gian trong quá khứ (backtest).
- **Backtest ghi đè lên dữ liệu live.** Backtest ghi topic và trend vào database. Chạy trên database chính thì kết quả trộn với topic và trend live, vì trang người dùng đọc mọi topic.
- **Server chặn đánh giá ngược thời gian.** Server từ chối một lần EVALUATE sớm hơn lần gần nhất (`ErrEvaluationOutOfOrder`). Một chuỗi ở quá khứ vì vậy không chạy được sau các run live.
- **Một số tính năng chỉ nên có lúc phát triển.** Backtest là ví dụ: không nên bật trên một deployment vận hành thật.

## Quyết định

1. **System mode `dev | production`.**
   - Server đọc `APP_MODE`. Không đặt thì là `production`, nên tính năng dev mặc định tắt.
   - Biến này tách khỏi `APP_ENV`, vốn chỉ mô tả môi trường chạy và mặc định là `development`.
   - `GET /api/v1/system/info` trả về mode.
   - Middleware `DevOnly` trả 403 `DEV_MODE_REQUIRED` cho route dev khi ở production. Dashboard chỉ ẩn nút, server mới là chỗ chặn thật.
   - Homeserver chạy `dev` trong giai đoạn làm luận văn.
2. **Backtest có namespace, chạy trên database chính** (chỉ ở dev).
   - Một chuỗi gồm: tên, mốc bắt đầu, mốc kết thúc, bước. Tracker của server tạo lần lượt từng run EVALUATE, mỗi lúc một run. Run INGEST theo lịch vẫn tự chờ.
   - Cập nhật 03/12/2026: khi tạo chuỗi, server chốt toàn bộ Processing config sau khi áp dụng override, kèm revision và danh sách thay đổi. Mọi run, kể cả sau pause/restart, dùng snapshot đó; đổi config live không đổi chuỗi đang chạy. Chuỗi cũ chưa có snapshot được chốt một lần khi tiếp tục, ưu tiên config của run trước trong chuỗi.
   - `analysis_mode`: `none` không gọi LLM; `topics_only` phân tích topic nhưng không viết phân tích trend; `full` phân tích cả hai. API cũ không truyền mode giữ hành vi `full`; form tạo chuỗi mới mặc định `none`.
   - `data_sources` chọn tập nguồn (bỏ trống trường là tất cả; danh sách rỗng không hợp lệ), `discovery_scope` chọn `all` hoặc `seed_only`. Bộ lọc áp dụng trước embedding/clustering và dùng cùng tập data để tính baseline, tỷ trọng và độ phủ nguồn. Một item xuất hiện qua cả seed và keyword vẫn thuộc `seed_only` nếu có observation seed trong corpus đã lưu.
   - Mỗi run mang `topic_namespace = <tên chuỗi>`. Processor đã tách topic và trend theo namespace từ ADR-0018 và ADR-0019.
   - **Thứ tự thời gian:** luật "không đánh giá ngược thời gian" chỉ so trong cùng namespace.
   - **Analytics:** lọc theo namespace. Live là `null`, chuỗi phải gọi `?namespace=` và chỉ gọi được ở dev.
   - **Chọn namespace thay vì database riêng:** chuỗi dùng lại tài liệu và embedding đã có, không phải sao chép dữ liệu. Topic và trend vẫn tách bạch nhờ namespace.
3. **Đặt lại vị trí đọc Kafka** (có ở cả hai mode).
   - Server lưu một điểm đọc ghi đè (`kafka_offset_resets`). Điểm này được dùng thay cho end offset của run INGEST gần nhất, nếu nó được tạo sau khi run đó kết thúc.
   - Worker quy đổi một thời điểm, hoặc "từ đầu" / "mới nhất", ra offset từng partition bằng `offsets_for_times`.
   - Không sửa run cũ. Đọc lại không sinh dữ liệu trùng nhờ index `uq_kafka_coordinates`.
   - Bị chặn khi đang có run INGEST.

## Hệ quả

- **UI:** Kiệt tự tạo chuỗi backtest ở Processing → Backtests rồi xem kết quả ở trang Trends với "Data: Backtest …". Không cần lệnh lab.
- **Database chính có thêm topic, trend và run của các chuỗi.** Trang chính không thấy chúng, nhờ bộ lọc namespace. Chưa có chức năng xóa chuỗi; khi cần sẽ làm sau (YAGNI).
- **Chi phí:** chọn `none` để thử clustering và trend detection không gọi LLM; embedding vẫn có thể gọi encoder khi thiếu vector. Chọn `topics_only` nếu cần giữ đánh giá topic phục vụ detection nhưng không cần phân tích trend.
- **Ý nghĩa kết quả:** `none` bỏ qua cả analysis topic đã lưu và các điều kiện scope/chất lượng do LLM cung cấp; đây là phép so sánh không dùng LLM, có thể cho kết quả trend khác `full`. Quyết định thủ công của người dùng vẫn có hiệu lực.
- **Giới hạn tái lập:** snapshot chốt tham số Processing, không sao chép corpus hay đóng băng image/runtime của worker. Backtest tiếp tục dùng `published_at` trên corpus đã lưu, kể cả bài backfill thu sau mốc đánh giá; bộ lọc seed không chuyển thành mô phỏng data đã biết ở thời điểm lịch sử. Cần giữ cùng dataset và phiên bản triển khai khi so sánh các chuỗi.
- **Chuỗi dài làm INGEST theo lịch chờ lâu hơn,** vì chỉ một run chạy cùng lúc. Có thể tạm dừng chuỗi.
- **Deployment production thật** (không đặt `APP_MODE`) không có backtest, kể cả khi gọi API trực tiếp.
- **Đổi số ADR:** ADR về `run_logs` trong plan v0.5 lùi sang 0021.

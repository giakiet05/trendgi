# Báo cáo đợt đại tu pipeline

24/12/2026, nhánh `refactor/pipeline-overhaul-1`, chỉ commit local, chưa push. Đề bài: [goal.md](goal.md).

## Tóm tắt

- **Phần code đã xong** ở processor, server, trang admin, trang public và trang tài liệu; mọi test đều qua.
- **Chất lượng chưa đạt mục tiêu.** Chuỗi chính 59 run đạt 65,2% kỳ vọng, cần 75,4%. Bù lại không có trend sai nào.
- **Chuỗi chính chạy bằng Qwen**, còn prod dùng `gpt-6-luna`. Trên cùng 8 run, `gpt-6-luna` tốt hơn. Chưa có số 59 run của nó.
- **Chưa nên đưa lên prod** trước khi quyết hai việc đầu ở mục dưới.

## Việc Kiệt cần quyết

1. **Chạy lại 59 run bằng `gpt-6-luna`?** Tốn khoảng 0,7–0,9 USD, vượt trần của đợt này nên chưa chạy. Nên làm trước, vì đây mới là số của model prod.
2. **Có đổi luật nối topic không?** Hiện một lần LLM chấm hơi thấp là topic mất bài hoặc sinh ra bản trùng: trên dữ liệu prod, 4 trong 26 trend là bản trùng. Đề xuất: cụm trùng ≥ 70% bài của cụm và ≥ 25% bài của topic đã xác nhận thì nối luôn. Luật này sửa được các ca trên nhưng cũng nối nhầm vài cặp, nên phải đo rồi mới chốt.
3. **Duyệt nhãn** 58 cụm và 29 cụm dùng để thử prompt. Số ở phần prompt chỉ là tạm cho tới lúc đó.

## Kết quả đo

| Chuỗi | Run | LLM | Kỳ vọng đạt | Sự kiện lớn có trend | Trend sai | ARI |
|---|---:|---|---:|---:|---:|---:|
| Mốc v0.9.14, Valley Carve | 59 | `gpt-6-luna` | 82,6% | 10/12 | 3/16 | 0,844 |
| Mốc v0.9.14, HDBSCAN | 59 | tắt | 75,4% | 10/12 | 11/27 | 0,652 |
| B, không LLM | 59 | tắt | 66,2% | 12/12 | 49/84 | 0,649 |
| **C, chuỗi chính** | 59 | Qwen | **65,2%** | **7/12** | **0/10** | **0,478** |
| A | 8 | `gpt-6-luna` | 67,6% | – | 0/9 | 0,648 |
| A2 | 8 | Qwen | 60,0% | – | 0/6 | 0,496 |
| E, dữ liệu prod | 10/28 | `gpt-6-luna` | không có nhãn | – | đọc tay: 26 trend đều thật, 4 bản trùng | – |

Nguyên nhân bỏ sót, tốc độ, dung lượng và cách đo: [báo cáo thí nghiệm](../../experiments/pipeline-overhaul/REPORT.md).

## Đã làm

- **Processor:** 12 bước mới. Topic giữ danh tính, tên và lĩnh vực; trend chỉ còn là số liệu. LLM tắt hoặc lỗi thì pipeline vẫn chạy.
- **Database:** bỏ `trend_observations`, `trend_analyses` và `content_items.topic_membership`. Chi tiết run thật tự xóa sau 7 ngày, ghim được run cần giữ. Bảng gán bài nhỏ đi 15 lần trên cùng 59 run không LLM.
- **Server:** API mới và lệnh chuyển dữ liệu cũ (`MIGRATE_TOPIC_MODEL`). Lệnh này đã chạy thử trên bản sao (102 topic, 16 trend); chạy lần hai không đổi gì.
- **Trang admin và public:** đổi theo cấu trúc mới, dịch đủ hai thứ tiếng. Cả 5 chuỗi mở xem được; số trend đang mở khớp database ở từng chuỗi.
- **Tài liệu:** [ADR-0056](../adr/0056-topic-centred-pipeline.md), `docs/00`, `docs/05`, trang tài liệu và ảnh chụp.

Lỗi tìm ra khi xem giao diện với dữ liệu thật, đã sửa:

- Trang **Public site** và khung công khai trên trang topic đọc dữ liệu thật thay vì chuỗi backtest đang chọn.
- Trang run làm tròn tham số, 0,25 hiện thành 0,3.
- Trend về 0 bài vẫn ghi "đang tăng".

## Test

Chạy trên code cuối:

| Phần | Kết quả |
|---|---|
| Processor | 242 unit, 31 tích hợp, ruff sạch |
| Server | 34 gói qua, có MongoDB và Redis thật; `go vet` sạch |
| Trang admin | 285 unit; 41 e2e qua, 3 bỏ qua vì cần scraper thật; typecheck, lint, build sạch |
| Trang public | 17 test, build sạch |
| Trang tài liệu | 13 test, 59 trang mỗi thứ tiếng, build sạch |
| Bộ chấm | 24 test |

## Chi phí

- **OpenAI:** khoảng 0,90 USD trên trần 1 USD, tính từ số token, chưa đối chiếu hóa đơn.
- **Modal:** 13,16 USD cho cả tháng 12 trên trần 15 USD, gồm khoảng 7 USD có từ trước. Nằm trong mức miễn phí nên hóa đơn là 0.
- App `trend-llm` đã tắt; `trend-embed` và `trend-ocr` không bị đụng tới.

## Khác kế hoạch hoặc chưa xong

- **Chuỗi E** chỉ xong 10 trên 28 run và dùng `gpt-6-luna` thay cho Qwen, vì hết tiền. Trên trang Backtests nó ghi 11/28 và "Đã hủy": lượt thứ 11 bị hủy ở bước cuối.
- **Chuỗi D** (dự phòng khi phải sửa code) không chạy: kết quả C là do model và luật, không phải lỗi code.
- **Prompt có hai chỗ không đạt:** `gpt-6-luna` nối nhầm 4/114 (cho phép 3), Qwen phân lĩnh vực đúng 83,7% (cần 91,5%). Phần viết chỉ thử được 19 topic thay vì 60.
- **Chưa đo RAM từng bước** so với bản cũ.
- **Spark:** giữ phần trừ tâm và tìm bài gần nhau để dùng khi dữ liệu quá một máy; pipeline hiện chưa gọi tới.

Cần biết khi dùng:

- Chuỗi B không có gì trên trang public. Đúng thiết kế: topic chưa được LLM xác nhận thì phải chờ duyệt.
- Trên trang public, "tổng bài viết" là cả đời topic, còn số theo nền tảng là của lần chạy gần nhất, nên hai số có thể lệch.
- Link xuất dữ liệu cũ dùng tham số đã bỏ sẽ trả lỗi 400.
- Một số script cũ trong `experiments/` gọi code đã xóa nên không chạy lại được trên nhánh này; kết quả của chúng vẫn còn.

## Tự chạy thử

Stack đang chạy sẵn, LLM đang tắt để không tốn tiền. Khởi động lại khi cần:

```bash
docker compose -p overhaul -f experiments/pipeline-overhaul/compose.yaml --env-file ~/.config/trendgi/overhaul.env up -d
```

- Trang admin: <http://127.0.0.1:3091/admin/processing/backtests>, bấm **Xem kết quả** ở chuỗi muốn xem.
- Trang public: <http://127.0.0.1:4322>, chọn chuỗi ở ô cạnh chữ DEV. Nên xem `overhaul-e-prod`.

Test:

```bash
make -C apps/processor test
```

```bash
make -C apps/processor test-integration
```

## Phụ lục: test và code đã bỏ

Chỉ bỏ khi hành vi tương ứng đã chốt bỏ.

- **Processor, unit:** `backtest`, `clustering_strategies`, `detection_backtest`, `detection`, `drift_lab`, `graph_clustering`, `guard_descriptions`, `keywords`, `lab`, `lab_view`, `lifecycle_backtest`, `lifecycle_v2`, `merge_guard`, `naming_rules`, `promote`, `rematch`, `source_balance`, `spark_clustering`, `sticky`, `story_drift`, `story_fragments`, `topic_analysis`, `topic_archived`, `topic_drift`, `trend_analysis`, `trend_naming`, `keyword_review`, `llm_cache`, `backtest_config`, `identity_continuity`, `item_owners`, `phase2_fixes`.
- **Processor, tích hợp:** `lab`, `identity_drift`, `topic_matching`, `trend_lifecycle`, `trend_processing`, `backtest_config`.
- **Processor, code:** các công cụ lab, promote và backtest cũ; bước `evaluate_trends`, `analyze_trends`; Valley Carve và phần Spark của nó; `detection`, `lifecycle`, `signals`, `story_fragments`, `source_balance`, `keywords`, `topic_analysis`, `trend_analysis`, `keyword_review`, `naming_rules`. Thư viện bỏ: `bertopic`, `igraph`, `leidenalg`, `pyyaml`, `underthesea`.
- **Server:** test về vòng đời cũ, gộp và tách, Valley Carve, tỷ lệ nguồn, `absorbed`, sóng trend, phân tích trend, trọng số điểm, phân loại do người sửa. Test tên topic được thay; test giữ tên trend cũ chuyển vào lệnh chuyển dữ liệu; test thông báo đổi kỳ vọng sang mở và đóng trend.
- **Trang admin:** `dynamics`, `on-story`, `score`, `waves`, `story-timeline`, `development`, `guidance`, `topic-drift`, `remote-list`; các ca về loại Event/General/Noise, TrendScore, Valley Carve, snapshot.
- **Trang public:** test dạng đường biểu đồ, `share_24h`, `smoothed`. **Trang tài liệu:** 35 hình tương tác cũ mỗi thứ tiếng.

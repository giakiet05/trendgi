# Bổ sung transcript vào JSONL đã export

Script `backfill.py` dùng ID/URL video trong JSONL để lấy phụ đề có sẵn bằng module transcript production. Không tìm kiếm lại seed/keyword, không cào lại metadata bài, không kết nối Kafka/MongoDB/MinIO, không tải video/audio. Vẫn cần request HTML/player và text phụ đề nếu chưa có cache.

Input giữ nguyên. Output là dataset dẫn xuất để thử nghiệm: giữ số dòng, thứ tự, `event_id`, caption, metrics, discovery và tham chiếu ảnh; chỉ bổ sung `content.transcript`. `observed_at` của transcript là thời điểm bổ sung, không thay `collected_at` cũ. Không dùng file dẫn xuất để phát lại event đã thay đổi dưới cùng `event_id` vào Kafka.

## Chạy bằng Docker

Chạy tại thư mục gốc repository. Image TikTok hiện có đủ runtime; source của hai adapter được mount chỉ đọc. Không cài dependency mới. Container chỉ có network bridge thông thường, không vào network backend.

```bash
docker run --rm --network bridge --read-only --cpus 1 --memory 256m \
  --tmpfs /tmp:rw,size=32m,mode=1777 \
  --user "$(id -u):$(id -g)" \
  -v "$PWD:/repo:ro" \
  -v "$PWD/experiments/transcripts/output:/repo/experiments/transcripts/output" \
  -w /repo/experiments/transcripts \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/repo/packages/contracts/src:/repo/apps/scraper/shared/src:/repo/apps/scraper/tiktok/src:/repo/apps/scraper/youtube/src \
  -e TRANSCRIPT_BACKFILL_DELAY_SECONDS=3 \
  --entrypoint python deploy-tiktok-scraper backfill.py \
  --input /repo/experiments/bertopic/data/kafka-dataset-20261104T133331Z/raw-posts.jsonl \
  --output-dir /repo/experiments/transcripts/output/dataset-with-transcripts \
  --dry-run
```

`--dry-run` chỉ validate, đếm và hash input; không gọi nền tảng hay tạo output. Bỏ flag này để chạy bổ sung. Có thể thêm `--max-videos 10` để thử ít video trước; flag chỉ giới hạn phần lấy phụ đề, không cắt bớt dòng trong output.

Các option:

| Option | Ý nghĩa |
| --- | --- |
| `--input FILE [FILE ...]` | Một file tổng hoặc các file theo nguồn; tên file phải khác nhau. Không cần đưa cả file tổng và bản theo nguồn nếu không muốn output lặp dữ liệu giữa các file. |
| `--output-dir DIR` | Thư mục output mới; tuyệt đối không trùng đường dẫn input. |
| `--sources youtube tiktok` | Nguồn cần bổ sung, mặc định cả hai. Threads/News được chép nguyên. |
| `--max-videos N` | Trần video duy nhất được thử mới trong lần chạy; `0` chỉ dựng output từ cache/data có sẵn. |
| `--resume` | Chạy tiếp cùng input/output/config, tái sử dụng cache đã commit. |
| `--retry-failed` | Thử lại kết quả `FAILED` một lần/video trong lần chạy này. |
| `--tiktok-browser` | Đọc metadata bằng profile Chromium của scraper; hiện/ẩn cửa sổ theo `TIKTOK_HEADLESS`. |

Các biến `TIKTOK_TRANSCRIPT_*` và `YOUTUBE_TRANSCRIPT_*` giống scraper; truyền bằng Docker `-e` khi cần đổi. `TRANSCRIPT_BACKFILL_DELAY_SECONDS` mặc định 3 giây, phải hữu hạn và không âm. Không đọc file `.env`. Chế độ HTTP mặc định không kế thừa session Chromium.

### TikTok dùng browser

`--tiktok-browser` dùng lại `PersistentBrowserRuntime` và profile lock của scraper. Phải tạm dừng scraper TikTok khi không có poll đang chạy trước khi dùng chung profile; không chạy hai browser cùng profile. Bật lại scraper sau khi job đóng browser. Không chỉnh backend hoặc cào lại seed/keyword.

Thêm các mount/env sau vào lệnh Docker, dùng `--memory 2g --memory-swap 3g`, tmpfs `/tmp` lên `128m`, thêm `--shm-size 256m` và `--tiktok-browser` vào CLI. Container read-only cần tmpfs cho cache Chromium; UID/GID dưới đây theo user `scraper` của image:

```bash
--tmpfs /home/scraper:rw,size=32m,uid=1000,gid=1000,mode=700 \
-v "$PWD/apps/scraper/tiktok/.session:/app/session" \
-v /tmp/.X11-unix:/tmp/.X11-unix:ro \
-v "$XAUTHORITY:/app/.Xauthority:ro" \
-e DISPLAY="$DISPLAY" -e XAUTHORITY=/app/.Xauthority \
-e TIKTOK_HEADLESS=false -e TIKTOK_DISABLE_GPU=true \
-e TIKTOK_CHALLENGE_WAIT_SECONDS=600 \
-e TRANSCRIPT_BACKFILL_BROWSER_PAGE_BATCH_SIZE=10
```

Browser chỉ mở đúng URL video đã có trong JSONL. Request audio/video bị chặn; ảnh CAPTCHA vẫn được tải để người dùng thao tác. Không lưu video/audio hay cookie vào output. Phụ đề tiếp tục đi qua HTTP client giới hạn kích thước sẵn có. Log `manual_verification_required` báo cần kéo; chờ tối đa thời gian cấu hình, không tự giải CAPTCHA. Thời gian chờ được cộng vào budget transcript của chế độ browser. Nếu cần đăng nhập hoặc không xác minh kịp, job lưu lỗi và ngừng nguồn như cũ.

Để không hiện cửa sổ, vẫn dùng `--tiktok-browser` nhưng đặt `TIKTOK_HEADLESS=true` và `TIKTOK_CHALLENGE_WAIT_SECONDS=0`. Giữ mount profile, tmpfs `/home/scraper` và giới hạn bộ nhớ; bỏ mount X11/Xauthority cùng các biến `DISPLAY`, `XAUTHORITY`. Headless không chờ người kéo, không mở cửa sổ dự phòng: CAPTCHA/login/rate limit làm lưu lỗi rồi dừng nguồn. Deadline chỉ cộng thời gian browser, không cộng thời gian chờ người dùng. Hai chế độ có fingerprint riêng; không sửa manifest cũ để ép resume qua chế độ khác.

`TRANSCRIPT_BACKFILL_BROWSER_PAGE_BATCH_SIZE` là số video tối đa giữa hai lần thay tab để giải phóng bộ nhớ renderer, mặc định 20, phải là số nguyên dương. Ví dụ trên dùng 10. Chỉ thay tab sau khi kiểm tra/xử lý CAPTCHA trên tab cũ; giữ nguyên context/profile. Khi TikTok bị ngừng, đóng browser ngay để giải phóng RAM trong khi YouTube tiếp tục. Bộ nhớ Docker, nhịp thay tab và delay là cấu hình vận hành, không thay fingerprint nội dung phụ đề; có thể đổi chúng rồi resume cùng cache. Giới hạn 1 GB đã ghi nhận OOM ở lượt chạy dài; 2 GB là mức thử tiếp, vẫn cần theo dõi RSS/OOM, không phải cam kết đủ cho mọi trang.

Browser mode có fingerprint riêng. Khi chuyển từ output HTTP cũ, dùng JSONL dẫn xuất cũ làm input, chọn output directory mới và `--retry-failed`; transcript thành công đã có được tái sử dụng. Đừng đổi mode rồi resume một manifest không khớp.

## Output và chạy tiếp

Trong thư mục output có:

- JSONL cùng tên từng input: đầy đủ các observation gốc, thêm transcript lấy được hoặc kết quả lỗi đã thử.
- `cache.sqlite3`: một kết quả cho mỗi `(source, external_id, cấu hình)`, commit sau từng video.
- `manifest.json`: fingerprint input và cấu hình để ngăn resume nhầm dataset.
- `summary.json`: số dòng, số video duy nhất, kết quả từng nguồn, phần lỗi/chưa thử và số lần thử mới.

Chạy lại cùng lệnh với `--resume` để tiếp tục. Kết quả đã cache không được request lại; thêm `--retry-failed` nếu muốn thử lại phần lỗi. `SKIPPED` do nguồn bị ngừng không được cache như một lần thử hoàn tất. Đổi input, nguồn được chọn hoặc cấu hình thì dùng output directory mới; snapshot cũ được giữ để tránh trộn kết quả không tương thích.

Mỗi output directory chỉ có một job được chạy. Ctrl+C giữ các kết quả đã commit. File JSONL chỉ thay bản dẫn xuất sau khi ghi xong và kiểm tra lại hash input; `.partial` sau gián đoạn được dựng lại khi resume. Không sửa/xóa input hoặc dữ liệu Kafka.

Mã thoát 0 chỉ nói script đã hoàn thành lượt xử lý. `summary.status=COMPLETE` yêu cầu không còn video lỗi/chưa thử; `PARTIAL` cho biết vẫn còn phần chưa hoàn tất. Không có field transcript trên dòng chưa thử; đừng coi là video không có phụ đề. `NO_TRACKS_OBSERVED`/`LANGUAGE_UNAVAILABLE` vẫn chỉ là kết quả quan sát.

TikTok HTTP có thể gặp challenge/rate limit và không có cửa sổ CAPTCHA; dùng browser mode nếu cần xác minh thủ công. Policy production ngừng phần transcript của nguồn khi cần; nguồn còn lại tiếp tục. YouTube xác nhận riêng tư được ghi `VIDEO_PRIVATE`, không ngừng nguồn; player yêu cầu login chưa rõ nguyên nhân là `VIDEO_LOGIN_REQUIRED`, chỉ ngừng khi đạt ngưỡng lỗi liên tiếp. HTTP 401/403/429 hoặc challenge vẫn ngừng ngay. Không giải CAPTCHA, đổi proxy hoặc tạo vòng retry vô hạn. Chờ điều kiện truy cập phục hồi rồi resume với retry khi cần.

### Khôi phục lượt ngày 2026-11-08

TikTok đã được kiểm tra lại trên ba video lỗi: request phụ đề gặp `URLError` với nguyên nhân `gaierror`, mã `EAI_AGAIN`. Container đang kế thừa DNS Tailscale từ host. Chạy lại ba video với `--dns 1.1.1.1 --dns 8.8.8.8` đều lấy được phụ đề. Override này chỉ áp dụng cho container backfill, không sửa DNS của máy, profile hay cách xử lý CAPTCHA. Đây là kiểm chứng trên mẫu nhỏ, không bảo đảm mọi lỗi mạng sau đó đều là DNS.

YouTube có livestream dài với phụ đề vượt 2 MiB. Hai video kiểm tra có payload khoảng 2,59 MB và 2,16 MB; trần 8 MiB đọc được đầy đủ. Lượt khôi phục dùng `-e YOUTUBE_TRANSCRIPT_MAX_CAPTION_BYTES=8388608`; giữ nguyên trần event 512 KiB và 10.000 cue, không cắt ngắn transcript để giả báo thành công. `RESOURCE_TOO_LARGE`, `EVENT_TOO_LARGE` và `TOO_MANY_SEGMENTS` chỉ làm lỗi item hiện tại, không mở circuit của cả nguồn. Lỗi truy cập và lỗi mạng vẫn áp dụng circuit như cũ.

Vì đổi cấu hình làm đổi fingerprint, dùng `output/dataset-with-transcripts-browser/raw-posts.jsonl` làm input bất biến và `output/dataset-with-transcripts-recovery-20261108/` làm output mới, kèm `--retry-failed --tiktok-browser`. Toàn bộ transcript thành công và kết quả quan sát không có track/ngôn ngữ phù hợp trong input được tái sử dụng. Những lần chạy tiếp sau đó dùng lại đúng input/output/env mới cùng `--resume`; giữ snapshot cũ để đối chiếu.

Theo yêu cầu chạy YouTube song song mà không dừng TikTok, bổ sung container `thesis-transcript-youtube-parallel-20261108`, dùng cùng input bất biến nhưng `--sources youtube --retry-failed` và output riêng `output/dataset-with-transcripts-youtube-parallel-20261108/`. Job này không mount profile/browser, giới hạn RAM 512 MiB, swap tổng 1 GiB và `TRANSCRIPT_BACKFILL_DELAY_SECONDS=1`; giữ DNS và trần phụ đề 8 MiB như lượt khôi phục. Resume bằng cùng cấu hình và `--resume`. Container cũ tiếp tục nguyên trạng, vốn vẫn chọn cả hai nguồn; không giả định nó đã chuyển thành TikTok-only. Hai output độc lập, chưa tự ghép lại; phải đối chiếu và ghép kết quả theo `(source, external_id)` trước khi dùng dataset kết hợp cuối cùng.

Lượt restart lúc 19:03 ngày 08/11: sau khi TikTok và job YouTube riêng gặp challenge, dừng mềm job chung bằng SIGINT, giữ SQLite đã commit. Kiểm tra input hash và scope của hai cache khớp nhau rồi tạo hai checkpoint mới, ưu tiên transcript thành công, tiếp đến kết quả quan sát và cuối cùng lỗi; cùng mức ưu tiên thì lấy quan sát mới hơn. Checkpoint TikTok có 930 video đã thử, gồm 488 thành công; YouTube có 4.020 video đã thử, gồm 3.341 thành công. Không sửa/xóa cache cũ. Hai container mới `thesis-transcript-tiktok-restart-20261108T1203` và `thesis-transcript-youtube-restart-20261108T1203` dùng output `dataset-with-transcripts-tiktok-restart-20261108T1203/` và `dataset-with-transcripts-youtube-restart-20261108T1203/`, cùng input bất biến nói trên, `--resume --retry-failed`, và chỉ chọn đúng một nguồn bằng `--sources`. TikTok giữ browser mode; YouTube không dùng browser. Không còn job chung chạy lại phần YouTube đã có.

Lúc 21:25 cùng ngày, tăng giới hạn CPU của container TikTok đang chạy từ 1 lên 2 bằng `docker update --cpus 2`, không restart browser hay thay checkpoint. RAM vẫn 2 GiB, delay vẫn 3 giây. Khi tạo lại container TikTok, dùng `--cpus 2` để giữ mức tài nguyên mới; YouTube giữ nguyên cấu hình riêng.

Ngày 09/11, theo yêu cầu người dùng, dừng bổ sung transcript TikTok cho dataset này; không tự restart job TikTok. Giữ cache/output hiện có với 2.739 video đã thử, 1.034 transcript thành công; phần còn lại để đợt cào mới sau này. Chỉ chạy tiếp container YouTube từ checkpoint 6.357 video đã thử, 5.343 transcript thành công và 1.113 video chưa thử. Việc dừng backfill TikTok không xóa data và không tự khởi chạy lượt cào mới.

Sau đó cùng ngày, người dùng yêu cầu chạy tiếp TikTok với browser ẩn. Dùng output mới `dataset-with-transcripts-tiktok-headless-20261109/`, input là JSONL YouTube đã hoàn tất trong `dataset-with-transcripts-youtube-restart-20261108T1203/`. Checkpoint mới kế thừa 2.739 kết quả TikTok đã quan sát, giữ nguyên text/thời điểm và kiểm tra chính sách text trước khi chuyển fingerprint; cache cũ giữ nguyên. Chạy `--sources tiktok --resume --tiktok-browser`, không kèm `--retry-failed`, để ưu tiên 6.252 video chưa thử; lỗi cũ được giữ lại. Trần CPU 2, RAM 2 GiB, delay 3 giây. Kết quả YouTube đã có trong input được chép nguyên sang dataset dẫn xuất khi kết thúc lượt.

Container chạy là `thesis-transcript-tiktok-headless-20261109`, không mount display/Xauthority. API scraper TikTok được dừng sau khi xác nhận không có poll đang chạy để nhường profile. Không gắn watcher tự bật lại API visible khi job kết thúc, vì startup API đó sẽ mở browser trái với yêu cầu không hiện cửa sổ; chỉ bật lại khi có nhu cầu vận hành phù hợp.

Notebook BERTopic hiện vẫn ghép title/text/tags, chưa tự đưa transcript vào embedding. Sau khi bổ sung dataset cần cập nhật bước chọn/ghép text của experiment riêng; script này chỉ bổ sung data.

## Kiểm chứng

```bash
docker run --rm --network none --read-only \
  --tmpfs /tmp:rw,size=64m,mode=1777 \
  -v "$PWD:/repo:ro" -w /repo/experiments/transcripts \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/repo/packages/contracts/src:/repo/apps/scraper/shared/src:/repo/apps/scraper/tiktok/src:/repo/apps/scraper/youtube/src \
  --entrypoint python deploy-tiktok-scraper \
  -m unittest discover -s tests -v
```

Ngày 2026-11-07: 28 test pass trong Docker. Dry-run file tổng xác nhận 66.817 observation, 16.461 video TikTok/YouTube duy nhất và SHA-256 khớp manifest export ban đầu. Smoke test trên 5 dòng gốc gồm 2 video duy nhất lấy được transcript cho cả YouTube và TikTok; dòng trùng dùng chung kết quả, Threads/News và input không thay đổi. Chạy resume với network bị tắt vẫn hoàn tất, 0 video bị request lại. SHA-256 file export đầy đủ sau kiểm chứng vẫn khớp manifest gốc. Output nhỏ ở `output/backfill-smoke-20261107/raw-sample.jsonl`.

Cùng ngày, sau khi bổ sung browser mode: 73 test pass trong Docker (35 experiment, 30 shared transcript, 8 YouTube transcript). Smoke browser lấy được transcript cho 2/2 video TikTok, gồm video từng gặp challenge qua HTTP. Video YouTube từng làm dừng nguồn được kiểm tra riêng: player trả `LOGIN_REQUIRED` với lý do `This video is private`; parser hiện ghi `VIDEO_PRIVATE` và tiếp tục video khác. Output smoke giữ riêng ở `output/browser-recovery-smoke-20261107/`. Browser mode dùng profile thật, không tự giải challenge; lần smoke này không cần CAPTCHA thủ công.

Sau khi ghi nhận tab crash/OOM, bổ sung thay tab định kỳ và đóng browser khi nguồn ngừng: 38 test experiment pass trong Docker, gồm bảo toàn cache, chờ challenge trước khi thay tab, dùng lại context và callback giải phóng tài nguyên. Các test shared/YouTube ở trên không thay đổi trong lần sửa bộ nhớ này.

Ngày 2026-11-08: sau khi sửa phạm vi lỗi dung lượng, 31 test shared transcript và 38 test experiment pass trong Docker. Smoke qua pipeline thật với DNS riêng và trần phụ đề YouTube 8 MiB lấy được 5/5 transcript: ba TikTok từng lỗi mạng và hai YouTube từng vượt dung lượng. Output `output/recovery-smoke-20261108/run/` có trạng thái `COMPLETE`, không còn item lỗi/chưa thử; đối chiếu xác nhận thứ tự và mọi field ngoài transcript giữ nguyên. Lượt dài chạy bằng container `thesis-transcript-recovery-20261108`; kết quả hoàn tất của smoke không phải trạng thái hoàn tất của dataset đầy đủ.

Ngày 2026-11-09: 40 test experiment pass trong Docker sau khi thêm headless, gồm deadline không chờ người dùng, fingerprint tách biệt, giữ nguyên visible mode và dừng ngay khi gặp CAPTCHA mà không đưa cửa sổ lên trước.

/** Vietnamese strings of the topic, trend and pipeline pages. */
export const VI_PIPELINE: Record<string, string> = {
  // Shared badges
  'New topic': 'Chủ đề mới', 'Joined a topic': 'Nối vào chủ đề', 'Dropped': 'Bị loại',

  // Topic and trend lists
  'Every topic that is not hidden.': 'Mọi chủ đề không bị ẩn.',
  'Topics the LLM judged to be one story. Only these get a permanent name and a summary, and they open a trend as soon as they are big enough.': 'Chủ đề được LLM xác nhận là một câu chuyện. Chỉ những chủ đề này có tên cố định và tóm tắt, và mở xu hướng ngay khi đủ lớn.',
  'Topics made while the LLM was off. They carry the title of a post and must also grow fast to open a trend.': 'Chủ đề tạo lúc LLM đang tắt. Chúng mang tiêu đề của một bài và còn phải tăng nhanh mới mở xu hướng.',
  'Topics a reviewer hid (spam, duplicates, out of scope). They stay stored with their history; Unhide returns one to the lists.': 'Chủ đề đã bị người duyệt ẩn (rác, trùng, ngoài phạm vi). Dữ liệu và lịch sử vẫn giữ; Bỏ ẩn để đưa về danh sách.',
  '{count} posts in the 24 hours before': '{count} bài trong 24 giờ trước đó',
  'Hide this topic from every list': 'Ẩn chủ đề này khỏi mọi danh sách',
  'moves to the Hidden tab, its open trend ends at the next run, and it can be unhidden later.': 'sẽ chuyển sang tab Đã ẩn, xu hướng đang mở kết thúc ở lượt chạy kế tiếp, và có thể bỏ ẩn sau.',
  'Made by the previous pipeline; kept for reading only.': 'Do pipeline cũ tạo; chỉ giữ để xem.',
  'Previous pipeline': 'Pipeline cũ', 'Not confirmed by the LLM': 'LLM chưa xác nhận', 'Opened': 'Mở lúc', 'topics': 'chủ đề',
  'No matching trends': 'Không có xu hướng phù hợp', 'Export CSV': 'Xuất CSV', 'Export JSON': 'Xuất JSON',
  'Stories followed across runs. A topic keeps its name and identity for life; its posts and figures change.': 'Các câu chuyện được theo dõi qua nhiều lượt chạy. Tên và danh tính chủ đề giữ nguyên mãi; bài viết và số liệu thì thay đổi.',
  'Topics that are hot right now. A topic that cools down and heats up again gets a new trend.': 'Các chủ đề đang nóng. Chủ đề nguội rồi nóng lại sẽ có một xu hướng mới.',
  'Topic lists': 'Danh sách chủ đề', 'Records per page': 'Số dòng mỗi trang',

  // Manual actions
  'Renamed': 'Đã đổi tên', 'Rename this topic': 'Đổi tên chủ đề này',
  'Your name is shown everywhere, also on its trends, instead of the generated one. The change is kept in the history.': 'Tên của bạn thay tên tự sinh ở mọi nơi, kể cả trên các xu hướng của chủ đề. Thay đổi được lưu trong lịch sử.',
  'New name': 'Tên mới', 'Use the generated name': 'Dùng tên tự sinh', 'Save name': 'Lưu tên', 'generated name': 'tên tự sinh',
  'Engagement totals appear after the next pipeline run.': 'Tổng tương tác xuất hiện sau lượt chạy kế tiếp.',
  "Representative public reactions sampled from this topic's posts. Commenter identities are anonymized.": 'Phản ứng tiêu biểu lấy từ các bài của chủ đề. Danh tính người bình luận đã được ẩn.',

  // Overview and insights
  'ready to analyze': 'sẵn sàng phân tích', '{dormant} dormant · {archived} archived': '{dormant} ngủ đông · {archived} lưu trữ', '{count} rising': '{count} đang tăng',
  'Trends so far': 'Xu hướng đã có', 'Open and ended': 'Đang mở và đã kết thúc', 'More posts than the day before': 'Nhiều bài hơn ngày trước đó',
  'Hottest rising trend': 'Xu hướng tăng nóng nhất', 'No open trend is rising right now.': 'Hiện không có xu hướng nào đang tăng.',
  'Public reaction': 'Phản ứng của công chúng', 'Active topics by the reaction the LLM read in their posts.': 'Chủ đề đang hoạt động, chia theo phản ứng LLM đọc được trong bài viết.',
  'Not graded yet': 'Chưa chấm', 'Reactions are graded when the LLM is on.': 'Phản ứng chỉ được chấm khi bật LLM.',
  'Open trends with the most posts in the last 24 hours.': 'Xu hướng đang mở có nhiều bài nhất trong 24 giờ qua.', 'No open trend': 'Không có xu hướng đang mở',
  'A trend opens when a topic has enough posts, channels and sources in 24 hours.': 'Xu hướng mở khi chủ đề có đủ bài, kênh và nguồn trong 24 giờ.',

  // Cluster map
  'Clusters show what was decided about them once matching completes.': 'Quyết định của từng cụm hiện ra sau khi bước nối chủ đề xong.',
  'Topic or post text': 'Tên chủ đề hoặc nội dung bài', 'Most posts are not in Vietnamese.': 'Phần lớn bài không phải tiếng Việt.', 'The LLM judged it advertising.': 'LLM xác định đây là quảng cáo.',
  'The LLM found more than one story in it.': 'LLM thấy cụm chứa hơn một câu chuyện.',
  'The LLM did not answer and the code rules were not met; the posts are judged again in the next run.': 'LLM không trả lời và cụm chưa đạt luật bằng code; các bài sẽ được xét lại ở lượt sau.',
  'Decision': 'Quyết định', 'One story (LLM)': 'Một câu chuyện (LLM)', 'Advertising (LLM)': 'Quảng cáo (LLM)', 'Compared topics': 'Chủ đề đã so sánh',
  'similarity {similarity} · shared posts: {cluster} of the cluster, {topic} of the topic': 'độ giống {similarity} · bài chung: {cluster} của cụm, {topic} của chủ đề', 'same story (LLM) {same}': 'cùng câu chuyện (LLM) {same}',

  // Backtests and configuration
  'No LLM': 'Không LLM', 'With LLM': 'Có LLM',
  'Code rules decide which clusters continue a topic. Topics keep the title of their most central post, without summary, sentiment or risk.': 'Luật bằng code quyết định cụm nào nối vào chủ đề. Chủ đề lấy tiêu đề của bài ở giữa cụm, không có tóm tắt, cảm xúc hay rủi ro.',
  'The LLM judges every cluster and writes confirmed topics. Cached answers are reused; new ones cost tokens.': 'LLM xét từng cụm và viết các chủ đề đã xác nhận. Câu trả lời có sẵn được dùng lại; câu mới tốn token.',
  'Whether new runs use the LLM to judge clusters and write topics. Without it, code rules decide and topics keep the title of their most central post.': 'Lượt chạy mới có dùng LLM để xét cụm và viết chủ đề hay không. Nếu không, luật bằng code quyết định và chủ đề lấy tiêu đề của bài ở giữa cụm.',
  'Which posts are analyzed: sources, discovery paths, window and closeness to the search query.': 'Bài nào được phân tích: nguồn, cách tìm thấy, khoảng thời gian và độ sát với từ khoá tìm kiếm.',
  'How new keyword proposals are reviewed. Expiry and caps live in the policy on the Proposals page.': 'Cách duyệt đề xuất từ khoá mới. Hạn dùng và giới hạn số lượng nằm ở chính sách trên trang Đề xuất.',
  'How a post becomes a vector. Topics made with another profile are not continued.': 'Cách biến bài viết thành vector. Chủ đề tạo bằng cấu hình khác sẽ không được nối tiếp.',
  'How posts are grouped with UMAP and HDBSCAN. A larger minimum size keeps only big stories.': 'Cách gom bài bằng UMAP và HDBSCAN. Cỡ tối thiểu càng lớn thì chỉ còn các câu chuyện lớn.',
  'Topic matching': 'Nối chủ đề', 'When a cluster is dropped, joins a known topic or starts a new one, and when a loose post joins a topic.': 'Khi nào một cụm bị loại, nối vào chủ đề có sẵn hoặc tạo chủ đề mới, và khi nào một bài lẻ được tính cho chủ đề.',
  'Opening a trend': 'Mở xu hướng', 'What a topic needs in its last 24 hours to open a trend.': 'Điều kiện trong 24 giờ gần nhất để chủ đề mở xu hướng.',
  'Following and ending a trend': 'Theo dõi và đóng xu hướng', 'When an open trend counts as rising or falling, and when it ends.': 'Khi nào xu hướng đang mở được coi là tăng hoặc giảm, và khi nào kết thúc.',
  'Source outages': 'Nguồn bị gián đoạn', 'When a source counts as down, and how much easier opening a trend gets meanwhile.': 'Khi nào một nguồn bị coi là gián đoạn, và ngưỡng mở xu hướng được giảm bao nhiêu trong lúc đó.',
  'full: the LLM filters clusters, recognises topics and writes them. none: no LLM call at all; topics continue by shared posts and keep a provisional name.': 'full: LLM lọc cụm, nhận ra chủ đề và viết nội dung. none: không gọi LLM; chủ đề nối tiếp theo bài chung và giữ tên tạm.',
  'Sources a run analyses. Select at least one.': 'Các nguồn được phân tích. Chọn ít nhất một nguồn.', 'Discovery scope': 'Phạm vi tìm thấy',
  'all includes every discovery; seed_only leaves out posts found only through keyword search.': 'all lấy mọi bài; seed_only bỏ các bài chỉ tìm thấy qua tìm kiếm từ khoá.',
  'Analysis window (hours)': 'Khoảng phân tích (giờ)', 'Posts published within this many hours are analysed; older ones are not stored when crawled.': 'Chỉ phân tích bài đăng trong số giờ này; bài cũ hơn không được lưu khi cào.',
  'Search relevance': 'Độ sát với từ khoá', 'Smallest similarity between a search result and its keyword, after removing what all posts share. -1 keeps every result.': 'Độ giống tối thiểu giữa bài tìm được và từ khoá, sau khi trừ phần chung của mọi bài. -1 là giữ tất cả.',
  'Keyword review': 'Duyệt từ khoá', 'MANUAL: admins decide proposals alone. LLM_ASSISTED: the LLM scores each new proposal and admins still decide (ADR-0034).': 'MANUAL: admin tự quyết. LLM_ASSISTED: LLM chấm từng đề xuất, admin vẫn là người quyết.',
  'Which document parts are joined into the embedded text and how long each may be (ADR-0035). A new recipe encodes the window again under its own vectors.': 'Những phần nào của bài được ghép vào chữ để embed và mỗi phần dài tối đa bao nhiêu. Đổi cách ghép thì cả cửa sổ được embed lại thành bộ vector riêng.',
  'Encoder of the run. A new profile encodes the window again; existing topics are not continued unless rekey-topics moves them.': 'Mô hình embed của lượt chạy. Đổi mô hình thì cả cửa sổ được embed lại; chủ đề cũ không được nối tiếp trừ khi chuyển bằng lệnh rekey-topics.',
  'Compose recipe': 'Cách ghép nội dung', 'Embedding profile': 'Cấu hình embedding', 'Minimum cluster size': 'Cỡ cụm tối thiểu', 'Smaller groups of posts become outliers.': 'Nhóm bài nhỏ hơn bị coi là bài lẻ.',
  'Minimum samples': 'Số mẫu tối thiểu', 'HDBSCAN min_samples: higher leaves more posts out.': 'min_samples của HDBSCAN: càng cao càng nhiều bài bị bỏ ra ngoài.',
  'Cluster selection': 'Cách chọn cụm', 'eom keeps large stable clusters; leaf splits them into the smallest ones.': 'eom giữ các cụm lớn ổn định; leaf tách thành các cụm nhỏ nhất.',
  'Dimension reduction': 'Giảm chiều', 'Space HDBSCAN clusters in: UMAP, PCA to the same number of dimensions, or the centered vectors themselves.': 'Không gian để HDBSCAN gom cụm: UMAP, PCA cùng số chiều, hoặc chính vector đã trừ tâm.',
  'UMAP neighbours': 'Số láng giềng UMAP', 'Local neighbourhood size of the projection.': 'Số điểm lân cận dùng khi chiếu.', 'Components': 'Số chiều', 'Dimensions after UMAP or PCA.': 'Số chiều sau UMAP hoặc PCA.',
  'Random seed': 'Hạt giống ngẫu nhiên', 'Keeps clustering reproducible between runs.': 'Giúp kết quả gom cụm lặp lại được.',
  'Burst pass': 'Lượt gom cụm nhỏ', 'A second HDBSCAN over outliers and recent posts with a small minimum size (ADR-0036).': 'Chạy HDBSCAN lần hai trên bài lẻ và bài mới với cỡ cụm nhỏ.',
  'Burst pass size factor': 'Hệ số cỡ cụm nhỏ', 'Burst minimum size = this x posts in the burst window, kept between 15 and 40.': 'Cỡ tối thiểu = hệ số này x số bài trong khoảng gần, giới hạn từ 15 đến 40.', 'Burst window (hours)': 'Khoảng gần (giờ)', 'Recent posts the burst pass adds to the outliers.': 'Bài mới được thêm vào cùng bài lẻ.',
  'Vietnamese share': 'Tỷ lệ tiếng Việt', 'A cluster is dropped as foreign when fewer of its sampled posts contain Vietnamese letters.': 'Cụm bị loại vì là tiếng nước ngoài khi tỷ lệ bài có chữ tiếng Việt thấp hơn mức này.',
  'Language sample': 'Số bài kiểm ngôn ngữ', 'Posts read per cluster for the language check.': 'Số bài mỗi cụm được đọc để kiểm ngôn ngữ.', 'Candidate topics': 'Số chủ đề đề cử', 'Existing topics compared with each cluster.': 'Số chủ đề có sẵn đem so với mỗi cụm.',
  'Posts sent to the LLM': 'Số bài gửi LLM', 'Posts of a cluster the LLM reads.': 'Số bài của cụm mà LLM đọc.', 'LLM probability': 'Xác suất LLM', 'Probability needed to call a cluster one story, an advertisement, or the same story as a topic.': 'Xác suất cần có để coi cụm là một câu chuyện, là quảng cáo, hoặc cùng câu chuyện với một chủ đề.',
  'Shared posts of the cluster': 'Bài chung tính trên cụm', 'Without the LLM: share of the cluster that must already belong to the topic.': 'Khi không có LLM: tỷ lệ bài của cụm phải thuộc chủ đề từ trước.',
  'Shared posts of the topic': 'Bài chung tính trên chủ đề', "Without the LLM: share of the topic's posts in the window the cluster must hold.": 'Khi không có LLM: tỷ lệ bài của chủ đề mà cụm phải chứa.',
  'Loose post similarity': 'Độ giống của bài lẻ', 'A post outside every cluster is counted for a topic at this similarity.': 'Bài nằm ngoài mọi cụm được tính cho chủ đề khi đạt độ giống này.', 'Loose post margin': 'Khoảng cách của bài lẻ', 'How much closer that topic must be than the second one.': 'Chủ đề đó phải gần hơn chủ đề thứ nhì bao nhiêu.',
  'Posts to open': 'Số bài để mở', 'Posts in 24 hours a topic needs to open a trend.': 'Số bài trong 24 giờ để chủ đề mở xu hướng.', 'Channels to open': 'Số kênh để mở', 'Different channels in the same 24 hours.': 'Số kênh khác nhau trong cùng 24 giờ.', 'Sources to open': 'Số nguồn để mở', 'Different platforms in the same 24 hours.': 'Số nền tảng khác nhau trong cùng 24 giờ.',
  'Growth without the LLM': 'Mức tăng khi chưa xác nhận', 'Topics the LLM has not confirmed must also grow this many times over their recent daily mean.': 'Chủ đề chưa xác nhận còn phải tăng gấp số lần này so với trung bình ngày gần đây.', 'Growth baseline (days)': 'Mốc so sánh (ngày)', 'Days before today the growth is compared with.': 'Số ngày trước hôm nay dùng để so mức tăng.',
  'Quiet below': 'Ngưỡng nguội', 'A run is quiet when the topic has fewer posts than this in 24 hours.': 'Lượt chạy bị coi là nguội khi chủ đề có ít bài hơn mức này trong 24 giờ.', 'Quiet runs to end': 'Số lượt nguội để đóng', 'Quiet runs in a row that end a trend.': 'Số lượt nguội liên tiếp để đóng xu hướng.',
  'Rise or fall': 'Mức tăng hoặc giảm', 'Change against the 24 hours before that switches the label; a smaller one keeps it.': 'Mức thay đổi so với 24 giờ trước để đổi nhãn; nhỏ hơn thì giữ nhãn cũ.',
  'No crawl for (hours)': 'Không cào được trong (giờ)', 'A source without a successful crawl for this long counts as down.': 'Nguồn không cào thành công trong khoảng này bị coi là gián đoạn.', 'Volume drop': 'Sụt số bài', 'A source also counts as down when its 24-hour volume is below this share of its usual volume.': 'Nguồn cũng bị coi là gián đoạn khi số bài 24 giờ thấp hơn tỷ lệ này so với bình thường.',
  'Usual volume (days)': 'Mốc bình thường (ngày)', 'Days before today that define the usual volume.': 'Số ngày trước hôm nay dùng để tính mức bình thường.', 'Retired after (days)': 'Coi như bỏ sau (ngày)', 'A source silent for longer is no longer waited for.': 'Nguồn im lặng lâu hơn thì không chờ nữa.',
  'Discount per source': 'Giảm cho mỗi nguồn', 'Posts taken off the opening threshold per source that is down.': 'Số bài trừ khỏi ngưỡng mở cho mỗi nguồn gián đoạn.', 'Lowest opening threshold': 'Ngưỡng mở thấp nhất', 'The opening threshold never goes below this during an outage.': 'Khi có gián đoạn, ngưỡng mở không xuống dưới mức này.',

  // Documents and Kafka
  'The item is stored; it is not sent to embedding.': 'Bài vẫn được lưu nhưng không đem tạo vector.', 'junk posts are left out': 'đã bỏ bài rác',

  // Pipeline steps
  'Detect trends': 'Phát hiện xu hướng', 'Update trends': 'Cập nhật xu hướng', 'Evaluate trends (retired)': 'Đánh giá xu hướng (đã bỏ)', 'Analyze trends (retired)': 'Phân tích xu hướng (đã bỏ)',
  'Freeze Kafka offsets or the reprocess window, the evaluation time T and when each source was last crawled': 'Chốt vị trí Kafka hoặc khoảng xử lý lại, thời điểm đánh giá T và lần cào gần nhất của từng nguồn',
  'Clean and compose analysis text; empty, very short and bot posts are left out': 'Làm sạch và ghép nội dung; bỏ bài rỗng, quá ngắn và bài của bot', 'Freeze the documents of the analysis window': 'Chốt các bài trong khoảng phân tích',
  'Subtract the mean vector, reduce with UMAP and group with HDBSCAN': 'Trừ vector trung bình, giảm chiều bằng UMAP rồi gom cụm bằng HDBSCAN',
  'Drop foreign, advertising and mixed clusters; join the others to a known topic or start a new one; place loose posts': 'Loại cụm tiếng nước ngoài, quảng cáo và lẫn chuyện; nối cụm còn lại vào chủ đề có sẵn hoặc tạo mới; xếp bài lẻ',
  'LLM names a confirmed topic once, then keeps its summary, developments, sentiment and risk up to date': 'LLM đặt tên chủ đề đã xác nhận một lần, sau đó cập nhật tóm tắt, diễn biến, cảm xúc và rủi ro',
  'Count the last 24 hours of every topic and open a trend where it is hot enough': 'Đếm 24 giờ gần nhất của từng chủ đề và mở xu hướng khi đủ nóng', 'Move open trends up or down and end those that cooled down': 'Đổi nhãn tăng, giảm cho xu hướng đang mở và đóng xu hướng đã nguội',
  'Former trend step, split into detect and update': 'Bước xu hướng cũ, đã tách thành phát hiện và cập nhật', 'Former trend analysis; the topic now holds all text': 'Bước phân tích xu hướng cũ; nay nội dung nằm ở chủ đề',

  // Step counters
  'Documents unchanged': 'Tài liệu không đổi', 'Junk posts left out': 'Bài rác đã bỏ', 'Documents removed': 'Tài liệu đã xoá', 'Bot authors': 'Tác giả là bot', 'Hashtags removed': 'Hashtag đã bỏ', 'Image text lines removed': 'Dòng chữ trong ảnh đã bỏ',
  'Known topics compared': 'Chủ đề có sẵn đã so', 'Clusters joined to a topic': 'Cụm nối vào chủ đề', 'Clusters dropped': 'Cụm bị loại', 'Clusters skipped (LLM failed)': 'Cụm bỏ qua (LLM lỗi)', 'Dropped · not Vietnamese': 'Loại · không phải tiếng Việt',
  'Dropped · advertising': 'Loại · quảng cáo', 'Dropped · not one story': 'Loại · lẫn nhiều chuyện', 'Clusters holding two known topics': 'Cụm chứa hai chủ đề có sẵn', 'Clusters the LLM could not judge': 'Cụm LLM không xét được',
  'Loose posts': 'Bài lẻ', 'Loose posts placed in a topic': 'Bài lẻ xếp được vào chủ đề', 'Topics graded': 'Chủ đề đã chấm', 'Topics named': 'Chủ đề đã đặt tên', 'New topics not written yet': 'Chủ đề mới chưa viết', 'Topics the LLM failed on': 'Chủ đề LLM bị lỗi',
  'Topics the LLM refused': 'Chủ đề LLM từ chối', 'Incomplete LLM answers': 'Câu trả lời LLM thiếu', 'Hidden topics skipped': 'Chủ đề ẩn đã bỏ qua', 'Grades that failed': 'Lượt chấm bị lỗi', 'Keyword proposals created': 'Đề xuất từ khoá đã tạo',
  'Topics counted': 'Chủ đề đã đếm', 'Topics already trending': 'Chủ đề đang có xu hướng', 'Not opened · too few posts': 'Không mở · ít bài', 'Not opened · too few channels': 'Không mở · ít kênh', 'Not opened · too few sources': 'Không mở · ít nguồn',
  'Not opened · not growing': 'Không mở · không tăng', 'Not opened · dismissed by a user': 'Không mở · đã bị người dùng bỏ', 'Sources down': 'Nguồn gián đoạn', 'Trends opened': 'Xu hướng mới mở', 'Trends updated': 'Xu hướng đã cập nhật',
  'Trends rising': 'Xu hướng tăng', 'Trends falling': 'Xu hướng giảm', 'Trends ended': 'Xu hướng kết thúc', 'Ended · cooled down': 'Kết thúc · đã nguội', 'Ended · topic hidden': 'Kết thúc · chủ đề bị ẩn',

  // Run details retention
  'The documents, clusters and map of this run were removed on {time}: details are kept for seven days unless the run is pinned. Its counters, topics and trends stay.': 'Tài liệu, cụm và bản đồ của lượt chạy này đã bị xoá lúc {time}: chi tiết chỉ giữ bảy ngày trừ khi được ghim. Bộ đếm, chủ đề và xu hướng vẫn còn.',
  'Details of a run are removed after seven days unless it is pinned.': 'Chi tiết lượt chạy bị xoá sau bảy ngày trừ khi được ghim.', 'Unpin run': 'Bỏ ghim', 'Pin run': 'Ghim lượt chạy', 'The map was removed with the run details after seven days.': 'Bản đồ đã bị xoá cùng chi tiết lượt chạy sau bảy ngày.',
  'Frozen by SEAL_INPUT; retries reuse exactly this input.': 'Đã chốt ở bước SEAL_INPUT; chạy lại vẫn dùng đúng đầu vào này.', 'Evaluate stored documents at a past time T': 'Đánh giá tài liệu đã lưu tại một thời điểm T trong quá khứ',

  // Proposals and the public site
  'Search queries the LLM proposed from confirmed topics. Approved queries become active scraper keywords for the chosen sources; expired proposals move to Archive and can be restored.': 'Từ khoá LLM đề xuất từ các chủ đề đã xác nhận. Từ khoá được duyệt sẽ dùng để cào ở các nguồn đã chọn; đề xuất hết hạn chuyển sang Lưu trữ và có thể khôi phục.',
  'No pending proposals': 'Không có đề xuất chờ duyệt', 'New proposals appear after an Evaluate run analyzes confirmed topics.': 'Đề xuất mới xuất hiện sau khi một lượt chạy phân tích các chủ đề đã xác nhận.',
  'Exactly what visitors see in the public ranking, in display order. Pinned topics stay on top until unpinned.': 'Đúng những gì khách thấy trên bảng xếp hạng công khai, theo thứ tự hiển thị. Chủ đề ghim luôn ở trên cho tới khi bỏ ghim.', 'Risk not graded yet': 'Chưa chấm rủi ro', 'Posts (24h)': 'Bài (24 giờ)',

  // Topic page
  'Enough posts, channels and sources, and the LLM confirmed the topic as one story.': 'Đủ bài, kênh và nguồn, và LLM đã xác nhận chủ đề là một câu chuyện.', 'Enough posts, channels and sources, and the topic grew fast enough for one the LLM has not confirmed.': 'Đủ bài, kênh và nguồn, và tăng đủ nhanh đối với chủ đề LLM chưa xác nhận.',
  'Too few posts in 24 hours.': 'Quá ít bài trong 24 giờ.', 'Too few channels post about it.': 'Quá ít kênh đăng.', 'Too few sources carry it.': 'Quá ít nguồn đăng.', 'The LLM has not confirmed the topic, and it did not grow fast enough.': 'LLM chưa xác nhận chủ đề, và nó chưa tăng đủ nhanh.',
  '{count} posts in 24h': '{count} bài trong 24 giờ', 'Posts in 24 hours': 'Số bài trong 24 giờ', 'Posts published in the 24 hours before each run. Shaded: a trend was open. Hollow red dots: a source was down, so the count may be too low.': 'Số bài đăng trong 24 giờ trước mỗi lượt chạy. Vùng tô: xu hướng đang mở. Chấm đỏ rỗng: có nguồn gián đoạn nên số có thể thấp hơn thực tế.',
  'Source down in {count} runs': 'Có nguồn gián đoạn trong {count} lượt chạy', 'No runs recorded': 'Chưa có lượt chạy nào', 'The figures of each run appear here from the next pipeline run on. Archived topics have none.': 'Số liệu từng lượt chạy xuất hiện từ lượt kế tiếp. Chủ đề lưu trữ không có số liệu này.',
  'Figures of each run': 'Số liệu từng lượt chạy', 'What the opening and closing rules saw, newest run first.': 'Những con số mà luật mở và đóng đã xét, lượt mới nhất ở trên.', 'Run at': 'Chạy lúc', '24h before': '24 giờ trước đó', 'Notes': 'Ghi chú',
  'Spread numbers are measured by the next pipeline run.': 'Số liệu lan truyền được đo ở lượt chạy kế tiếp.', 'First analysis': 'Phân tích lần đầu', 'Posts changed': 'Bài viết thay đổi', 'Every LLM analysis of this topic is recorded here.': 'Mọi lần LLM phân tích chủ đề này được lưu ở đây.',
  'Latest development': 'Diễn biến mới nhất', 'Each LLM analysis of this topic, newest first. The name and identity are written once and never change.': 'Từng lần LLM phân tích chủ đề, mới nhất ở trên. Tên và danh tính chỉ viết một lần và không đổi.',
  'Waiting for the next run': 'Chờ lượt chạy kế tiếp', 'The LLM is off or has not written this topic yet.': 'LLM đang tắt hoặc chưa viết chủ đề này.', 'The LLM writes a topic after it confirms it as one story.': 'LLM viết chủ đề sau khi xác nhận đó là một câu chuyện.',
  'Who or what': 'Đối tượng', 'What it is about': 'Vấn đề', 'Posts picked by the LLM': 'Bài do LLM chọn', 'All posts of the topic so far': 'Toàn bộ bài của chủ đề tới nay', 'Channels (24h)': 'Kênh (24 giờ)', '{count} of {total} sources': '{count}/{total} nguồn',
  'Trends of this topic': 'Các xu hướng của chủ đề', 'Each time the topic was hot. A topic that heats up again gets a new trend.': 'Mỗi lần chủ đề nóng lên. Chủ đề nóng lại sẽ có xu hướng mới.', 'No trends': 'Không có xu hướng', 'This topic has not been hot enough to open a trend.': 'Chủ đề này chưa đủ nóng để mở xu hướng.',
  'Anchor posts': 'Bài gốc', "Posts the topic's identity was written from. New clusters are compared with them.": 'Các bài dùng để viết danh tính chủ đề. Cụm mới được so với những bài này.', 'Random members of the topic. Read them to judge whether it is one story.': 'Bài ngẫu nhiên của chủ đề. Đọc để xét xem có phải một câu chuyện không.',
  'The story, its developments, sentiment and suggested actions are on the topic page.': 'Câu chuyện, diễn biến, cảm xúc và hành động đề xuất nằm ở trang chủ đề.', 'Recorded {time}': 'Ghi nhận {time}', 'Trend opened': 'Mở xu hướng',
  'What happened in this story, each development once, with the times its trends opened and ended. Bold: major developments.': 'Những gì đã xảy ra, mỗi diễn biến một lần, kèm lúc xu hướng mở và kết thúc. Chữ đậm: diễn biến lớn.', 'Developments appear after the LLM analyzes this topic.': 'Diễn biến xuất hiện sau khi LLM phân tích chủ đề.',

  // Trend page
  'Confirm': 'Xác nhận', 'Too few posts for several runs in a row.': 'Quá ít bài trong nhiều lượt chạy liên tiếp.', 'A reviewer hid the topic.': 'Người duyệt đã ẩn chủ đề.', 'Closed when the pipeline was replaced.': 'Đóng khi thay pipeline.', 'It may belong to another data series.': 'Có thể nó thuộc chuỗi dữ liệu khác.',
  'Ended {time}': 'Kết thúc {time}', 'Posts in 24 hours, at {time}': 'Số bài trong 24 giờ, lúc {time}', "From the topic's analysis": 'Từ phân tích của chủ đề', 'Why it opened and ended': 'Vì sao mở và kết thúc', 'Not recorded': 'Không ghi nhận', 'Posts needed in 24 hours': 'Số bài cần trong 24 giờ',
  'Still open': 'Vẫn đang mở', 'Sources in 24 hours': 'Nguồn trong 24 giờ', 'Other trends of this topic': 'Các xu hướng khác của chủ đề', 'No other trends': 'Không có xu hướng khác', 'Below the closing level for {count} runs in a row.': 'Dưới ngưỡng đóng {count} lượt chạy liên tiếp.',

  // List filters and dialogs
  'Most posts': 'Nhiều bài nhất', 'Most posts in 24h': 'Nhiều bài nhất trong 24 giờ', 'Fastest growing': 'Tăng nhanh nhất', 'Recently opened': 'Mở gần đây',
  'Recently seen': 'Thấy gần đây', 'Not trending': 'Không có xu hướng', 'Trend: Rising': 'Xu hướng: Đang tăng', 'Trend: Falling': 'Xu hướng: Hạ nhiệt',
  'Duplicate': 'Trùng lặp', 'Not an event': 'Không phải sự kiện', 'Out of scope': 'Ngoài phạm vi', 'Spam': 'Spam', 'Excluded': 'Đã loại',
  'Some targets failed; the run log names each one and why (CAPTCHA, timeouts, unavailable channels).': 'Một số mục tiêu bị lỗi; nhật ký lượt chạy ghi rõ từng mục và lý do (CAPTCHA, quá thời gian, kênh không truy cập được).',
  'The scraper container does not answer; scheduled runs of this source cannot start.': 'Container bộ cào không phản hồi; các lượt chạy theo lịch của nguồn này không khởi động được.',
  'They cannot be recovered. Run ingest more often than the topic retention.': 'Không khôi phục được. Hãy chạy ingest thường xuyên hơn thời gian lưu của topic Kafka.',
};

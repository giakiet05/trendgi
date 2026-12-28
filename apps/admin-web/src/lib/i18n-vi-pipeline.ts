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
  'New name': 'Tên mới', 'Use the generated name': 'Dùng tên tự sinh', 'Save name': 'Lưu tên',
  'Engagement totals appear after the next pipeline run.': 'Tổng tương tác xuất hiện sau lượt chạy kế tiếp.',
  "Representative public reactions sampled from this topic's posts. Commenter identities are anonymized.": 'Phản ứng tiêu biểu lấy từ các bài của chủ đề. Danh tính người bình luận đã được ẩn.',

  // Overview and insights
  'ready to analyze': 'sẵn sàng phân tích', '{count} rising': '{count} đang tăng',
  'Trends so far': 'Xu hướng đã có', 'Open and ended': 'Đang mở và đã kết thúc', 'More posts than the day before': 'Nhiều bài hơn ngày trước đó',
  'Hottest rising trend': 'Xu hướng tăng nóng nhất', 'No open trend is rising right now.': 'Hiện không có xu hướng nào đang tăng.',
  'Public reaction': 'Phản ứng của công chúng', 'Active topics by the reaction the LLM read in their posts.': 'Chủ đề đang hoạt động, chia theo phản ứng LLM đọc được trong bài viết.',
  'Not graded yet': 'Chưa chấm', 'Reactions are graded when the LLM is on.': 'Phản ứng chỉ được chấm khi bật LLM.',
  'Open trends with the most posts in the last 24 hours.': 'Xu hướng đang mở có nhiều bài nhất trong 24 giờ qua.', 'No open trend': 'Không có xu hướng đang mở',
  'A trend opens when a topic has enough posts, channels and sources in 24 hours.': 'Xu hướng mở khi chủ đề có đủ bài, kênh và nguồn trong 24 giờ.',

  // Cluster map
  'Clusters show what was decided about them once matching completes.': 'Quyết định của từng cụm hiện ra sau khi bước nối chủ đề xong.',
  'Topic or post text': 'Tên chủ đề hoặc nội dung bài', 'Most posts are not in Vietnamese.': 'Phần lớn bài không phải tiếng Việt.', 'The LLM judged it advertising.': 'LLM xác định đây là quảng cáo.',
  'The LLM found more than one story in it.': 'LLM thấy cụm chứa hơn một câu chuyện.', 'The LLM was not sure, but at least half of its posts already belonged to this topic.': 'LLM chưa chắc, nhưng từ một nửa số bài của cụm vốn đã thuộc chủ đề này.',
  'The LLM did not answer and the code rules were not met; the posts are judged again in the next run.': 'LLM không trả lời và cụm chưa đạt luật bằng code; các bài sẽ được xét lại ở lượt sau.',
  'Decision': 'Quyết định', 'One story (LLM)': 'Một câu chuyện (LLM)', 'Advertising (LLM)': 'Quảng cáo (LLM)', 'Compared topics': 'Chủ đề đã so sánh', 'same story (LLM) {same}': 'cùng câu chuyện (LLM) {same}',

  // Backtests and configuration
  'No LLM': 'Không LLM', 'With LLM': 'Có LLM',
  'Code rules decide which clusters continue a topic. Topics keep the title of their most central post, without summary, sentiment or risk.': 'Luật bằng code quyết định cụm nào nối vào chủ đề. Chủ đề lấy tiêu đề của bài ở giữa cụm, không có tóm tắt, cảm xúc hay rủi ro.',
  'The LLM judges every cluster and writes confirmed topics. Cached answers are reused; new ones cost tokens.': 'LLM xét từng cụm và viết các chủ đề đã xác nhận. Câu trả lời có sẵn được dùng lại; câu mới tốn token.',
  'Whether new runs use the LLM to judge clusters and write topics. Without it, code rules decide and topics keep the title of their most central post.': 'Lượt chạy mới có dùng LLM để xét cụm và viết chủ đề hay không. Nếu không, luật bằng code quyết định và chủ đề lấy tiêu đề của bài ở giữa cụm.',
  'Which posts are analyzed: sources, discovery paths, window and closeness to the search query.': 'Bài nào được phân tích: nguồn, cách tìm thấy, khoảng thời gian và độ sát với từ khoá tìm kiếm.',
  'How new keyword proposals are reviewed. Expiry and caps live in the policy on the Proposals page.': 'Cách duyệt đề xuất từ khoá mới. Hạn dùng và giới hạn số lượng nằm ở chính sách trên trang Đề xuất.',
  'How a post becomes a vector. Topics made with another profile are not continued.': 'Cách biến bài viết thành vector. Chủ đề tạo bằng cấu hình khác sẽ không được nối tiếp.',
  'How posts are grouped with UMAP and HDBSCAN. A larger minimum size keeps only big stories.': 'Cách gom bài bằng UMAP và HDBSCAN. Cỡ tối thiểu càng lớn thì chỉ còn các câu chuyện lớn.',
  'Topic matching': 'Nối chủ đề', 'When a cluster is dropped, joins a known topic or starts a new one.': 'Khi nào một cụm bị loại, nối vào chủ đề có sẵn hoặc tạo chủ đề mới.',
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
  'Drop foreign, advertising and mixed clusters; join the others to a known topic or start a new one': 'Loại cụm tiếng nước ngoài, quảng cáo và lẫn chuyện; nối cụm còn lại vào chủ đề có sẵn hoặc tạo mới',
  'LLM names a confirmed topic once, then keeps its summary, developments, sentiment and risk up to date': 'LLM đặt tên chủ đề đã xác nhận một lần, sau đó cập nhật tóm tắt, diễn biến, cảm xúc và rủi ro',
  'Count the last 24 hours of every topic and open a trend where it is hot enough': 'Đếm 24 giờ gần nhất của từng chủ đề và mở xu hướng khi đủ nóng', 'Move open trends up or down and end those that cooled down': 'Đổi nhãn tăng, giảm cho xu hướng đang mở và đóng xu hướng đã nguội',
  'Former trend step, split into detect and update': 'Bước xu hướng cũ, đã tách thành phát hiện và cập nhật', 'Former trend analysis; the topic now holds all text': 'Bước phân tích xu hướng cũ; nay nội dung nằm ở chủ đề',

  // Step counters
  'Documents unchanged': 'Tài liệu không đổi', 'Junk posts left out': 'Bài rác đã bỏ', 'Documents removed': 'Tài liệu đã xoá', 'Bot authors': 'Tác giả là bot', 'Hashtags removed': 'Hashtag đã bỏ', 'Image text lines removed': 'Dòng chữ trong ảnh đã bỏ',
  'Known topics compared': 'Chủ đề có sẵn đã so', 'Clusters joined to a topic': 'Cụm nối vào chủ đề', 'Clusters dropped': 'Cụm bị loại', 'Clusters skipped (LLM failed)': 'Cụm bỏ qua (LLM lỗi)', 'Dropped: not Vietnamese': 'Loại: không phải tiếng Việt',
  'Dropped: advertising': 'Loại: quảng cáo', 'Dropped: not one story': 'Loại: lẫn nhiều chuyện', 'Clusters holding two known topics': 'Cụm chứa hai chủ đề có sẵn', 'Clusters the LLM could not judge': 'Cụm LLM không xét được',
  'Loose posts': 'Bài lẻ', 'Loose posts placed in a topic': 'Bài lẻ xếp được vào chủ đề', 'Topics graded': 'Chủ đề đã chấm', 'Topics named': 'Chủ đề đã đặt tên', 'New topics not written yet': 'Chủ đề mới chưa viết', 'Topics the LLM failed on': 'Chủ đề LLM bị lỗi',
  'Topics the LLM refused': 'Chủ đề LLM từ chối', 'Incomplete LLM answers': 'Câu trả lời LLM thiếu', 'Hidden topics skipped': 'Chủ đề ẩn đã bỏ qua', 'Grades that failed': 'Lượt chấm bị lỗi', 'Developments dropped: repeated or only opinion': 'Diễn biến bị bỏ: lặp hoặc chỉ là nhận định', 'Development checks that failed': 'Lượt lọc diễn biến bị lỗi', 'Picks of representative posts that failed': 'Lượt chọn bài tiêu biểu bị lỗi', 'Topics written again: incomplete': 'Chủ đề phải viết lại: thiếu ý', 'Topics still incomplete after rewriting': 'Chủ đề viết lại vẫn thiếu ý', 'Keyword proposals created': 'Đề xuất từ khoá đã tạo',
  'Topics counted': 'Chủ đề đã đếm', 'Topics already trending': 'Chủ đề đang có xu hướng', 'Not opened: too few posts': 'Không mở: ít bài', 'Not opened: too few channels': 'Không mở: ít kênh', 'Not opened: too few sources': 'Không mở: ít nguồn',
  'Not opened: not growing': 'Không mở: không tăng', 'Not opened: did not pass its check': 'Không mở: chưa qua kiểm tra', 'Topics restored': 'Chủ đề được khôi phục để kiểm tra lại', 'Not opened: dismissed by a user': 'Không mở: đã bị người dùng bỏ', 'Sources down': 'Nguồn gián đoạn', 'Trends opened': 'Xu hướng mới mở', 'Trends updated': 'Xu hướng đã cập nhật',
  'Trends rising': 'Xu hướng tăng', 'Trends falling': 'Xu hướng giảm', 'Trends ended': 'Xu hướng kết thúc', 'Ended: cooled down': 'Kết thúc: đã nguội', 'Ended: topic hidden': 'Kết thúc: chủ đề bị ẩn',

  'Clusters kept with the topic of their posts': 'Cụm giữ lại ở chủ đề cũ của số bài đó',
  'Topics large enough to divide': 'Chủ đề đủ lớn để chia mảng', 'Topics with parts': 'Chủ đề có mảng', 'New parts': 'Mảng mới', 'Posts sorted into parts': 'Bài đã xếp vào mảng', 'Part summaries written': 'Tóm tắt mảng đã viết',
  'LLM calls about parts that failed': 'Lượt hỏi LLM về mảng bị lỗi', 'Parts not updated: error': 'Không cập nhật được mảng: có lỗi',

  // Keeping a cluster with its topic
  'Keep with topic: shared posts': 'Giữ ở chủ đề cũ: tỷ lệ bài', 'A cluster about to become a new topic joins an existing one when at least this share of its posts already belongs there and the LLM finds the same story possible. 1 almost turns the rule off.': 'Cụm sắp thành chủ đề mới sẽ nối vào chủ đề có sẵn khi từ tỷ lệ này số bài của cụm vốn đã thuộc chủ đề đó và LLM thấy có thể cùng câu chuyện. Đặt 1 thì gần như tắt luật này.',
  'Keep with topic: LLM probability': 'Giữ ở chủ đề cũ: xác suất LLM', 'The probability of being the same story that is enough in that case.': 'Xác suất cùng câu chuyện đủ dùng trong trường hợp đó.',

  // Reasoning of the model that writes
  'Reasoning: topics': 'Mức suy luận khi viết chủ đề', 'How much the LLM reasons before it names and writes a topic. More costs more tokens and time. A change writes every current topic again in the next run.': 'LLM suy luận bao nhiêu trước khi đặt tên và viết chủ đề. Mức cao hơn tốn thêm token và thời gian. Đổi mức này thì lần chạy sau viết lại mọi chủ đề đang có.',
  'Reasoning: topic parts': 'Mức suy luận khi viết mảng', 'How much the LLM reasons before it names and summarizes the parts of a topic.': 'LLM suy luận bao nhiêu trước khi đặt tên và tóm tắt các mảng của chủ đề.',

  // Topic parts
  'Topic parts': 'Mảng nội dung', 'When a large event is divided into parts, such as the teams of a season, and how its posts are sorted into them.': 'Khi nào một sự kiện lớn được chia thành các mảng, ví dụ các đội trong một mùa giải, và bài của nó được xếp vào mảng ra sao.',
  'Parts of this large event. The LLM names and describes each part once, and the names stay.': 'Các phần của sự kiện lớn này. Tên và mô tả do LLM đặt một lần rồi giữ nguyên.',
  'Too few posts for a summary. Readers do not see this part yet.': 'Chưa đủ bài để tóm tắt. Người đọc chưa thấy mảng này.', 'posts in 24 hours': 'bài trong 24 giờ', 'Newest post': 'Bài mới nhất lúc',
  'Representative posts ({count})': 'Bài tiêu biểu ({count})', 'On topic but in no part': 'Đúng chủ đề nhưng không thuộc mảng nào', 'Off topic': 'Lạc chủ đề',
  'Divide large topics': 'Chia mảng chủ đề lớn', 'Let the LLM name the parts of a large event and sort its posts into them. Needs the LLM.': 'Cho LLM đặt tên các mảng của một sự kiện lớn và xếp bài vào từng mảng. Cần bật LLM.',
  'Posts to divide': 'Số bài để chia mảng', 'A topic with fewer posts has no parts.': 'Chủ đề ít bài hơn số này thì không có mảng.',
  'Most parts': 'Số mảng tối đa', 'Most parts one topic can have.': 'Số mảng nhiều nhất của một chủ đề.',
  'Posts in no part': 'Tỷ lệ bài ngoài mảng', 'Above this share of posts in no part, the LLM is asked for more parts.': 'Tỷ lệ bài không thuộc mảng nào vượt mức này thì hỏi LLM thêm mảng mới.',
  'Posts per call': 'Số bài mỗi lượt xếp', 'Posts the LLM sorts in one call.': 'Số bài LLM xếp vào mảng trong một lượt gọi.',
  'Posts to show a part': 'Số bài để hiện mảng', 'A part is summarized and shown from this many posts, and summarized again after this many new ones.': 'Mảng có từ chừng này bài mới được tóm tắt và hiện ra, và cứ thêm chừng này bài mới thì tóm tắt lại.',

  // Topic review
  'Review topics': 'Kiểm tra chủ đề', 'Take down topics whose posts are no longer about their story and merge topics that tell the same story': 'Gỡ chủ đề có bài không còn nói về câu chuyện của nó và gộp các chủ đề cùng một câu chuyện',
  'Topic review': 'Kiểm tra chủ đề', 'When a topic is taken down for losing its story, and when two topics are merged.': 'Khi nào gỡ một chủ đề vì lạc khỏi câu chuyện của nó, và khi nào gộp hai chủ đề.',
  'Check topics': 'Kiểm tra lạc chuyện', 'Ask the LLM whether a topic still is about the matter it was created for, and take it down when it is not.': 'Hỏi LLM xem chủ đề còn nói về đúng chuyện ban đầu không, và gỡ nếu không còn.',
  'Merge duplicates': 'Gộp chủ đề trùng', 'Ask the LLM whether two topics are one story or one is part of the other, and merge them when they are. The wider topic stays; when neither is wider, the older one stays.': 'Hỏi LLM xem hai chủ đề có cùng một câu chuyện, hoặc cái này là một phần của cái kia không. Nếu đúng thì gộp lại và giữ chủ đề rộng hơn; không bên nào rộng hơn thì giữ cái cũ.',
  'New topic (runs)': 'Chủ đề mới (lượt)', 'A topic seen in fewer runs than this is checked as soon as its main cluster is dropped.': 'Chủ đề xuất hiện ít lượt hơn số này được kiểm tra ngay khi cụm chính của nó bị bỏ qua.',
  'Dropped runs': 'Số lượt bị bỏ qua', 'An older topic is checked after its main cluster was dropped in this many runs in a row.': 'Chủ đề cũ hơn được kiểm tra khi cụm chính bị bỏ qua chừng này lượt liên tiếp.',
  'Check every (runs)': 'Kiểm tra định kỳ (lượt)', 'Every topic is checked in the run that creates it and then once per this many runs; 1 checks it in every run. A trend only opens when the latest check passed.': 'Mọi chủ đề được kiểm tra ngay ở lượt tạo ra nó, rồi cứ chừng này lượt một lần; 1 là kiểm tra mọi lượt. Xu hướng chỉ mở khi lần kiểm tra gần nhất đạt.',
  'Posts of a topic the LLM reads in a check.': 'Số bài của chủ đề mà LLM đọc trong mỗi lần kiểm tra.', 'Probability needed to take a topic down or to merge two topics.': 'Xác suất cần có để gỡ một chủ đề hoặc gộp hai chủ đề.',
  'Compare from similarity': 'So từ độ giống', 'Two topics are compared when their posts are this alike.': 'Hai chủ đề được đem so khi bài của chúng giống nhau từ mức này.',
  'Compare from shared posts': 'So từ tỷ lệ bài chung', 'Two topics are also compared when they held this share of posts in common.': 'Hai chủ đề cũng được đem so khi từng có chung tỷ lệ bài này.',
  'Emerging (runs)': 'Mới nổi (lượt)', 'A new trend is Emerging for this many runs before it is called rising. It is falling at once when it loses posts.': 'Xu hướng mới mang nhãn Mới nổi trong chừng này lượt rồi mới được gọi là đang tăng. Đang mất bài thì ghi Hạ nhiệt ngay.',
  'Emerging': 'Mới nổi', '{count} more emerging': 'thêm {count} mới nổi', 'Trend: Emerging': 'Xu hướng: Mới nổi', 'Trends emerging': 'Xu hướng mới nổi', 'Ended: topic taken down': 'Kết thúc: chủ đề bị gỡ',
  'Kept': 'Giữ', 'Taken down': 'Đã gỡ', 'Merged': 'Đã gộp', 'Merged into another topic': 'Đã gộp vào chủ đề khác', 'Different stories': 'Khác chuyện', 'Not sure': 'Chưa chắc', 'Brought back': 'Khôi phục',
  'Topics checked': 'Chủ đề đã kiểm tra', 'Topics kept': 'Chủ đề được giữ', 'Topics taken down': 'Chủ đề bị gỡ', 'Topics to check again next run': 'Chủ đề cần kiểm lại lượt sau', 'Topic checks the LLM failed on': 'Lượt kiểm tra LLM bị lỗi',
  'Topic pairs compared': 'Cặp chủ đề đã so', 'Topics merged': 'Chủ đề đã gộp', 'Pairs that are different stories': 'Cặp khác chuyện', 'Pairs left undecided': 'Cặp chưa quyết được', 'Pairs the LLM failed on': 'Cặp LLM bị lỗi',
  'Topic checks': 'Lịch sử kiểm tra', 'Each time the review step asked whether this topic still holds its story, or is the same story as another topic. Newest first.': 'Mỗi lần bước kiểm tra hỏi xem chủ đề này còn đúng câu chuyện không, hoặc có trùng với chủ đề khác không. Mới nhất ở trên.',
  'Not checked yet': 'Chưa kiểm tra', 'A topic is checked in the run that creates it, then in every run that still has posts for it.': 'Chủ đề được kiểm tra ngay ở lượt tạo ra nó, rồi ở mọi lượt còn bài của nó.',
  'Check': 'Câu hỏi', 'Result': 'Kết quả', 'LLM answer': 'LLM trả lời', 'Still its own story?': 'Còn đúng câu chuyện không?', 'Same story as': 'Cùng câu chuyện với', 'Undone {time}': 'Đã hoàn tác {time}',
  'Its main cluster was dropped': 'Cụm chính bị bỏ qua', 'Regular check': 'Kiểm tra định kỳ', 'The previous check was not sure': 'Lần trước chưa chắc', 'It came back after being taken down': 'Vừa trở lại sau khi bị gỡ',
  'posts on topic': 'số bài đúng chuyện', 'more than half on topic': 'hơn nửa đúng chuyện', 'a third to half on topic': 'một phần ba tới một nửa đúng chuyện', 'under a third on topic': 'dưới một phần ba đúng chuyện',
  'same story': 'cùng câu chuyện', 'one is part of the other': 'cái này là một phần của cái kia', 'this topic is part of the other': 'chủ đề này là một phần của cái kia', 'the other is part of this topic': 'cái kia là một phần của chủ đề này', 'different stories': 'khác chuyện', '{share} alike': 'giống {share}', '{share} of posts in common': 'chung {share} số bài', '{sampled} of {posts} posts read': 'đọc {sampled}/{posts} bài',
  'The review step found that this topic tells the same story as another one, or a part of it. Its posts, trends and developments moved there.': 'Bước kiểm tra thấy chủ đề này kể cùng câu chuyện với một chủ đề khác, hoặc là một phần của nó. Bài, xu hướng và diễn biến của nó đã chuyển sang đó.',
  'The review step found that most posts of this topic were no longer about its story. It is off every list and gets no new posts.': 'Bước kiểm tra thấy phần lớn bài của chủ đề không còn nói về câu chuyện của nó. Chủ đề đã ra khỏi mọi danh sách và không nhận bài mới.',
  'At {time}.': 'Lúc {time}.', 'Open the other topic': 'Mở chủ đề kia', 'Bring back': 'Khôi phục', 'Returns its posts and trends. The review step will leave it alone from then on.': 'Trả lại bài và xu hướng của nó. Từ đó bước kiểm tra sẽ không động vào nữa.',
  'The review step took the topic down because its posts were no longer about its story.': 'Bước kiểm tra đã gỡ chủ đề vì bài của nó không còn nói về câu chuyện ban đầu.', 'The topic was merged into another one that already had an open trend.': 'Chủ đề đã gộp vào chủ đề khác đang có sẵn xu hướng mở.',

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
  'Too few posts in 24 hours.': 'Quá ít bài trong 24 giờ.', 'Too few channels post about it.': 'Quá ít kênh đăng.', 'Too few sources carry it.': 'Quá ít nguồn đăng.', 'Too few of its posts were about its story in the latest check.': 'Ở lần kiểm tra gần nhất, quá ít bài nói đúng câu chuyện của nó.', 'The LLM has not confirmed the topic, and it did not grow fast enough.': 'LLM chưa xác nhận chủ đề, và nó chưa tăng đủ nhanh.',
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
  'Confirm': 'Xác nhận', 'Too few posts for several runs in a row.': 'Quá ít bài trong nhiều lượt chạy liên tiếp.', 'A reviewer hid the topic.': 'Người duyệt đã ẩn chủ đề.', 'Closed when the pipeline was replaced.': 'Đóng khi thay pipeline.', 'It may belong to another data series.': 'Có thể nó thuộc chuỗi dữ liệu khác.', 'Posts in 24 hours, at {time}': 'Số bài trong 24 giờ, lúc {time}', "From the topic's analysis": 'Từ phân tích của chủ đề', 'Why it opened and ended': 'Vì sao mở và kết thúc', 'Not recorded': 'Không ghi nhận', 'Posts needed in 24 hours': 'Số bài cần trong 24 giờ',
  'Still open': 'Vẫn đang mở', 'Sources in 24 hours': 'Nguồn trong 24 giờ', 'Other trends of this topic': 'Các xu hướng khác của chủ đề', 'No other trends': 'Không có xu hướng khác', 'Below the closing level for {count} runs in a row.': 'Dưới ngưỡng đóng {count} lượt chạy liên tiếp.',

  // List filters and dialogs
  'Most posts': 'Nhiều bài nhất', 'Most posts in 24h': 'Nhiều bài nhất trong 24 giờ', 'Highest score': 'Điểm cao nhất', 'Score': 'Điểm',
  'From 0 to 100 against the leading open trend: 50% posts in 24 hours, 25% interactions, 25% all posts.': 'Từ 0 đến 100, so với xu hướng dẫn đầu: 50% số bài trong 24 giờ, 25% tương tác, 25% tổng bài.',
  'Open trends with the highest score.': 'Các xu hướng đang mở có điểm cao nhất.', 'Fastest growing': 'Tăng nhanh nhất', 'Recently opened': 'Mở gần đây',
  'Recently seen': 'Thấy gần đây', 'Not trending': 'Không có xu hướng', 'Trend: Rising': 'Xu hướng: Đang tăng', 'Trend: Falling': 'Xu hướng: Hạ nhiệt',
  'Duplicate': 'Trùng lặp', 'Not an event': 'Không phải sự kiện', 'Out of scope': 'Ngoài phạm vi', 'Spam': 'Spam', 'Excluded': 'Đã loại',
  'Some targets failed; the run log names each one and why (CAPTCHA, timeouts, unavailable channels).': 'Một số mục tiêu bị lỗi; nhật ký lượt chạy ghi rõ từng mục và lý do (CAPTCHA, quá thời gian, kênh không truy cập được).',
  'The scraper container does not answer; scheduled runs of this source cannot start.': 'Container bộ cào không phản hồi; các lượt chạy theo lịch của nguồn này không khởi động được.',
  'They cannot be recovered. Run ingest more often than the topic retention.': 'Không khôi phục được. Hãy chạy ingest thường xuyên hơn thời gian lưu của topic Kafka.',
};

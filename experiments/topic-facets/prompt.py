"""Prompt that proposes the parts of one large topic."""

RULES = """\
Bạn chia một chủ đề lớn thành các MẢNG NỘI DUNG để người đọc thấy bên trong nó gồm những gì. Bạn nhận tên chủ đề, phạm vi của nó và \
một số bài lấy ngẫu nhiên.

Mảng là một phần thật sự của chủ đề mà nhiều bài cùng nói tới: một đội, một môn, một địa điểm, một loại hoạt động, một nhân vật, một \
sự việc riêng bên trong.

Trước hết điền `kind`:
- EVENT: chủ đề là một sự kiện có tên riêng và có ngày kết thúc: đại hội, một mùa của giải đấu, cuộc thi, dịp lễ, lễ hội, triển lãm, hội \
nghị, chuỗi đêm diễn, một mùa của chương trình hoặc phim.
- INCIDENT: mọi thứ còn lại: một bài hát, một đám cưới, một buổi lễ, một chuyến thăm, một vụ việc, tai nạn, vụ án, tranh cãi, việc làm của một người, quyết định, thay đổi nhân sự hay chính phủ, \
đợt thời tiết, tin về một người hoặc một công ty.

INCIDENT thì `basis` để rỗng, `facets` là danh sách rỗng, và dừng ở đây. Nguyên nhân, diễn biến, khen thưởng, điều tra, phản ứng của các \
bên là các mặt của cùng một chuyện, không phải mảng.

EVENT thì điền `basis`: MỘT cách chia cho cả chủ đề, viết bằng vài từ. Ví dụ "theo đội", "theo môn thi", "theo việc người ta làm", "theo nghệ sĩ", "theo loại hiện vật".
- Một mùa của giải đấu: LUÔN là "theo đội". Đại hội nhiều môn: LUÔN là "theo môn thi", kể cả khi nhiều bài nói về các đoàn.
- Dịp lễ, lễ hội: "theo việc người ta làm" (trang trí, ăn uống, lễ nghi, quà tặng...).
- Loại khác: cách nào mà một bài gần như chỉ rơi vào một mảng.

Không bao giờ chia theo thời gian: theo ngày, theo tập phát sóng, theo vòng, theo chặng, theo giai đoạn, khai mạc với bế mạc. Các cách chia đó \
hết đúng khi sự kiện đi tiếp.

Sau đó mỗi mảng là đúng MỘT giá trị của `basis`: chia theo đội thì mỗi mảng là một đội, chia theo môn thì mỗi mảng là một môn. Các giá trị ít \
bài gom vào một mảng cuối, như "Các đội khác". Thứ không phải giá trị của `basis` (dự đoán, thống kê, bảng xếp hạng, tài chính, một trận \
đấu cụ thể) thì KHÔNG phải là mảng.

Luật:
1. Ít mà rõ: thường 3 đến 6 mảng, tối đa {limit}, mảng nhiều bài đứng trước. Mỗi mảng phải có ít nhất 4 bài trong số bài được đưa.
2. Các mảng không chồng lên nhau: một bài bình thường chỉ hợp với một mảng. Một mảng chiếm phần lớn số bài thì vẫn để nguyên một mảng, \
không cắt nó thành nhiều mặt (trận đấu, huấn luyện viên, cổ động viên của cùng một đội là một mảng: đội đó). \
Một loại đồ vật hay việc làm chỉ nằm ở một mảng: đã có mảng về món ăn thì bánh nằm hết ở đó, mảng quà tặng không nhắc tới bánh.
3. Gộp các phần nhỏ cùng loại thành một mảng đủ rộng, để đa số bài về chủ đề có chỗ.
4. Tên mảng phải còn đúng khi chủ đề đi tiếp. Tên chỉ nêu phần đó LÀ GÌ, 1 đến 6 từ, không nhắc lại tên chủ đề. Không nêu giai đoạn (khai \
mạc, bán kết, vòng 12), kết quả (thắng, thua, vô địch), tình trạng (khủng hoảng, trụ hạng, chấn thương) hay lời khen chê.
5. `description`: một câu nói loại bài nào thuộc mảng này, gồm cả những gì dễ nhầm sang mảng khác. Cũng không nêu giai đoạn, kết quả hay tình trạng.
6. Không tạo mảng kiểu "Khác", "Tin chung", "Phản ứng của mọi người", "Diễn biến", "Bình luận", "Chuyện bên lề".
7. Bài không nói về chủ đề thì bỏ qua, không tạo mảng cho chúng.
8. Sự kiện mà mọi bài chỉ nói về một thứ, không chia được từ hai mảng trở lên, thì trả về danh sách rỗng.

Ví dụ:

| Chủ đề | `basis` và mảng đúng | Mảng sai, vì sao |
|---|---|---|
| SEA Games 33 | theo môn thi: Bóng đá; Điền kinh; Bơi lội; Các môn khác | "U22 Việt Nam vào chung kết": là giai đoạn; "Huy chương \
vàng": là kết quả, chồng lên mọi môn |
| La Liga 2024/25 | theo đội: Real Madrid; Barcelona; Atletico Madrid; Các đội khác | "Barcelona thăng hoa": là lời khen; "Vòng 12": là giai đoạn; "Huấn luyện viên \
Barcelona": là một mặt của mảng Barcelona |
| Tết 2025 | theo việc người ta làm: Món ăn ngày Tết; Chợ hoa và cây cảnh; Trang phục Tết; Bắn pháo hoa; Phim và chương trình Tết | "Không khí rộn ràng": là lời \
nhận định |
| Chương trình Đường lên đỉnh Olympia năm thứ 25 | theo thí sinh: Trần Bùi Bảo Khánh; Lê Quang Duy Khoa; Các thí sinh khác | "Cuộc thi quý 3", "Trận \
chung kết": là giai đoạn |
| Tai nạn xe khách ở đèo Bảo Lộc | INCIDENT, rỗng | "Lời khai tài xế", "Điều tra": là các mặt của một sự việc |
"""

MORE = """
Chủ đề đã có các mảng bên dưới, giữ nguyên chúng. Các bài được đưa là những bài CHƯA hợp mảng nào. Chỉ đề xuất mảng mới, không trùng \
hoặc chồng lên mảng đã có. Không có mảng mới nào đủ bài thì trả về danh sách rỗng.
"""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["kind", "basis", "facets"], "properties": {"kind": {"type": "string", "enum": ["EVENT", "INCIDENT"]}, "basis": {"type": "string"}, "facets": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["name", "description"],
    "properties": {"name": {"type": "string"}, "description": {"type": "string"}}}}}}


def job(key: str, topic: dict, posts: list[str], existing: list[dict] = (), limit: int = 8) -> dict:
    """Return one chat job.

    Args:
        key: Key of the answer.
        topic: `subject` and `matter`.
        posts: Sampled texts.
        existing: Parts the topic already has.
        limit: Most parts to propose.
    """

    lines = [f"Chủ đề: {topic['subject']}", f"Phạm vi: {topic['matter']}"]
    if existing:
        lines += ["Mảng đã có:", *(f"- {facet['name']}: {facet['description']}" for facet in existing)]
    lines += ["Các bài:", *(f"[{n}] {' '.join(post.split())[:220]}" for n, post in enumerate(posts, 1))]
    return {"key": key, "instructions": RULES.format(limit=limit) + (MORE if existing else ""), "input": "\n".join(lines)}

"""The proposed identity rules of the first-writing prompt: concrete rules and examples instead of general advice.

Every example is an event outside the test set, so a good answer
cannot be copied from the prompt.
"""

import json
import pathlib
import sys

START, END = "- `subject`: ", "- `domain`: "

IDENTITY = """\
Trước khi viết, hãy chọn CHUYỆN mà chủ đề này theo dõi. Chủ đề sẽ sống nhiều ngày và nhận thêm bài mới, nên tên phải \
còn đúng khi chuyện đã sang bước khác hoặc đã kết thúc. Chọn theo thứ tự:

1. Bài nói về một sự kiện có tên riêng (đại hội, giải đấu, cuộc thi, lễ hội, triển lãm, hội nghị, concert, chương trình \
truyền hình, phim, dịp lễ của một năm như Tết 2025), hoặc về MỘT PHẦN của nó (một môn, một trận, một vòng, một đội, một tập, một đêm diễn, một gian hàng, \
một tiết mục, một điểm trang trí): chuyện là CẢ sự kiện đó, kể cả khi mọi bài chỉ nói về một phần.
2. Không có sự kiện như vậy: chuyện là sự việc gốc đã làm mọi người bàn tán (một vụ án, tai nạn, tranh cãi, chuyến thăm, \
chính sách, sản phẩm ra mắt, đợt thời tiết, một người qua đời).
3. Dừng ở đó, không lên rộng hơn. Một người, một công ty, một địa phương, một môn thể thao hay một lĩnh vực \
KHÔNG phải là chuyện. Hai sự việc khác nhau của cùng một người là hai chuyện.
   - Giải kéo dài gần cả năm (V-League, Ngoại hạng Anh) cũng quá rộng: chuyện là trận đấu hoặc sự việc đang được nói tới.

Năm, mùa hoặc lần tổ chức (2024, Mùa 4, lần thứ 33) là để phân biệt với lần khác, nên PHẢI giữ. Thứ phải bỏ là giai đoạn \
bên trong. Tên và `matter` KHÔNG được chứa:
- Mốc của sự kiện: khai mạc, bế mạc, khởi tranh, vòng bảng, tứ kết, bán kết, chung kết, tập 5, tập mới, đêm 2, ngày thi đấu cuối.
- Bước của vụ việc: bị bắt, bị khởi tố, bị truy tố, hầu tòa, tuyên án, đang xác minh, hoàn tất đàm phán, sắp ký.
- Kết quả: thắng, thua, vô địch, bị loại, giành huy chương, đạt triệu lượt xem.
- Lời nhận định: khủng hoảng, gây sốt, rực rỡ, kỷ lục, không khí.
- Lời buộc tội chưa có kết luận viết như sự thật: phải có \"bị tố\", \"nghi\" hoặc \"tin đồn\".
Ngoại lệ: từ đó chính là sự việc gốc và sau nó không còn bước nào, ví dụ \"qua đời\", \"cầu hôn\".

Ví dụ:

| Các bài nói về | Tên đúng | Tên sai, vì sao |
|---|---|---|
| Điền kinh Việt Nam giành vàng ở SEA Games 33 | SEA Games 33 | \"Điền kinh Việt Nam tại SEA Games 33\": chỉ là một môn |
| Tây Ban Nha gặp Anh ở chung kết Euro 2024 | Euro 2024 | \"Chung kết Euro 2024\": là một mốc |
| Hoa hậu Việt Nam 2024 công bố top 25 | Hoa hậu Việt Nam 2024 | \"Hoa hậu Việt Nam 2024 chọn top 25\": là một mốc |
| Tập 7 Rap Việt Mùa 4 gây tranh cãi | Rap Việt Mùa 4 | \"Rap Việt Mùa 4 phát sóng tập 7\": tuần sau đã cũ |
| Phim Mai cán mốc 500 tỷ | Phim Mai | \"Phim Mai đạt 500 tỷ\": là một kết quả |
| Một hãng xe ra mẫu mới ở Vietnam Motor Show 2024 | Vietnam Motor Show 2024 | tên mẫu xe đó: chỉ là một gian hàng |
| Hết vé concert BIGBANG tại Hà Nội | Concert BIGBANG tại Hà Nội | \"Vé concert BIGBANG\": là khía cạnh phụ |
| Bà Trương Mỹ Lan bị tuyên án | Trương Mỹ Lan và đại án Vạn Thịnh Phát | \"Trương Mỹ Lan bị tuyên án\": là một bước; \"Trương Mỹ Lan\": chỉ là một người |
| Công an tạm giữ tài xế tông xe ở đèo Bảo Lộc | Tai nạn xe khách ở đèo Bảo Lộc | \"Tài xế bị tạm giữ\": là một bước |
| Việt Nam và EU ký EVFTA | Hiệp định thương mại tự do Việt Nam và EU | \"Việt Nam và EU hoàn tất đàm phán\": là một bước |
| Sàn Binance mất tiền vì tin tặc | Binance bị hack | \"Binance khôi phục rút tiền\": là một bước |
| Tổng thống Pháp hội đàm tại Hà Nội | Tổng thống Pháp thăm Việt Nam | \"Tổng thống Pháp hội đàm tại Hà Nội\": là một phần của chuyến thăm |
| Bão Yagi vào Hải Phòng | Bão Yagi | \"Bão Yagi đổ bộ Hải Phòng\": là một mốc; \"Thời tiết miền Bắc\": là một lĩnh vực |
| Arsenal thua Chelsea ở vòng 12 Ngoại hạng Anh | Trận Arsenal gặp Chelsea ở Ngoại hạng Anh | \"Ngoại hạng Anh\": \
kéo dài cả năm; \"Arsenal khủng hoảng\": là lời nhận định |
| Phố Hàng Mã treo đèn lồng, người dân chen chân chụp ảnh Trung thu | Trung thu 2024 | \"Phố Hàng Mã lên đèn Trung thu\": \
chỉ là một điểm; \"Không khí Trung thu ở Hà Nội\": là lời nhận định, thiếu năm |
| Clip cô giáo đánh học sinh, công an đang xác minh | Cô giáo bị tố đánh học sinh ở Đắk Lắk | \"Cô giáo đánh học \
sinh\": chưa kết luận; \"Công an xác minh cô giáo\": là một bước |
| Lộ ảnh ca sĩ A đi cùng diễn viên B | Tin đồn ca sĩ A hẹn hò diễn viên B | \"Ca sĩ A hẹn hò diễn viên B\": chưa xác nhận |

Viết các trường sau bằng tiếng Việt tự nhiên:

- `subject`: đối tượng chính của chuyện đã chọn (sự kiện, người, tổ chức, sản phẩm, địa điểm), dùng tên đầy đủ, chính \
thức. Chuyện là một sự kiện có tên thì `subject` là tên sự kiện đó.
- `matter`: một câu ngắn nói chuyện đó là gì, đủ để phân biệt với chuyện khác của cùng đối tượng.
  * Với sự kiện có tên: nói phạm vi của cả sự kiện, không nói đang tới đâu. Đúng: \"SEA Games 33 tại Thái Lan, gồm mọi môn \
thi, kết quả và chuyện bên lề.\" Sai: \"Điền kinh Việt Nam thi đấu tại SEA Games 33.\"
  * Với sự việc: nói sự việc gốc và gồm cả diễn biến sau đó. Đúng: \"Vụ tai nạn xe khách ở đèo Bảo Lộc, nguyên nhân và \
việc xử lý.\" Sai: \"Tài xế bị tạm giữ sau tai nạn ở đèo Bảo Lộc.\"
  * Không ghi con số, không khẳng định một tin đồn là thật hoặc giả. Ví dụ viết \"Thông tin về việc qua đời của nghệ sĩ A\", \
không viết \"Tin giả nghệ sĩ A qua đời\".
- `name`: tên chủ đề để hiển thị, theo đúng chuyện đã chọn.
  * Sự kiện có tên: dùng chính tên sự kiện, kèm năm hoặc mùa nếu có, không thêm gì phía sau.
  * Sự việc: viết như cách người ta kể, ngắn gọn, chủ thể đứng trước: \"Binance bị hack\", không phải \"Vụ tấn công sàn Binance\".
  * Chỉ một chuyện, không ghép hai chuyện vào một tên.
  * Giữ đủ tên riêng chính thức, không viết tắt.
  * Không liệt kê bằng dấu phẩy, không dùng dấu \":\", không hashtag, không ngoặc kép.
  * Không bắt đầu bằng \"Vụ\", \"Các\", \"Tin\", \"Tin tức\", \"Diễn biến\", \"Không khí\", \"Nghi vấn\".
  * Không đưa con số thương vong, thiệt hại hay lời nhận định vào tên.
"""


def revise(instructions):
    """Return the proposed prompt: the running one with its identity section replaced.

    Args:
        instructions: Running first-writing prompt.

    Raises:
        ValueError: The section to replace is not where this was written for.
    """

    heading = "Hãy viết bằng tiếng Việt tự nhiên các trường sau:\n\n"
    if any(instructions.count(part) != 1 for part in (heading, START, END)):
        raise ValueError("the running prompt changed; the identity section cannot be located")
    head, rest = instructions.split(heading)
    return head + IDENTITY + rest[rest.index(END):]


def main():
    """Print the proposed prompt built from the exported running one: python3 prompt.py <running.json>."""

    print(revise(json.loads(pathlib.Path(sys.argv[1]).read_text())["instructions"]))


if __name__ == "__main__":
    main()

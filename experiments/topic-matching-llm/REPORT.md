# LLM có nhận ra "cùng một chuyện" không (22/12/2026)

## Câu hỏi

Decisions API có đủ đúng để quyết định (1) cụm là một chuyện hay nhiều chuyện, (2) cụm có thuộc topic ứng viên không?

## Cách đo

- 26 cụm của hai run prod (11/12 và 19/12), chỉ đọc. Mỗi run: 7 cụm khó chọn sẵn nếu có, còn lại lấy ngẫu nhiên.
- Mỗi cụm: 12–13 bài mẫu (6 gần tâm, còn lại từ mẫu lưu sẵn) và 3 topic gần nhất theo embedding.
- Danh tính topic tạm dùng tên và tóm tắt có trước run được chấm.
- Một lời gọi cho mỗi cụm, model `gpt-6-luna`, chạy hai lượt.
- Nhãn nháp viết trước khi gọi LLM, **chưa được Kiệt duyệt**. Ca không chắc đánh `?` và không tính điểm.

## Kết quả

| Phép đo | Kết quả |
|---|---|
| Loại cụm đúng | 17/19 |
| Cùng chuyện, nhận ra (ngưỡng 0,7) | 14/15 |
| Khác chuyện, nhận nhầm (ngưỡng 0,7) | 4/50 |
| Chênh giữa hai lượt | 0 |

So với chỉ dùng embedding trên cùng các cặp có cosine:

| Cách | Cùng chuyện nhận ra | Nhận nhầm |
|---|---|---|
| Cosine trừ tâm ≥ 0,9 | 13/14 | 8/50 |
| LLM ≥ 0,7 | 13/14 | 4/50 |

- LLM nhận ra cụm Jensen Huang tiếng nước ngoài là cùng chuyện với topic tiếng Việt (1,00), trong khi cosine chỉ 0,66.
- LLM tách đúng U17, bóng đá Việt Nam và CLB châu Âu (≤ 0,07), trong khi cosine 0,84–0,91.

## Chỗ sai

Cả 4 lần nhận nhầm, và ca Hậu Hoàng 11/12 (0,56), cùng một kiểu: cụm rộng có một chuyện nổi bật bên trong, LLM lấy chuyện đó làm đại diện cho cả cụm.

| Cụm | Topic bị nhận nhầm | P(cùng) |
|---|---|---|
| Chứng khoán, có nhiều bài Fed | Fed tăng lãi suất (hai topic) | 0,80 và 0,85 |
| Cưới hỏi của nhiều nghệ sĩ | Bích Phương và Tăng Duy Tân | 0,96 |
| Doanh nghiệp nói chung | Giải thưởng Công nghiệp, Thương mại, Dịch vụ | 0,96 |

Đây cũng là kiểu lỗi làm topic trôi. Nguyên nhân ở phần dưới.

## Chấm lại với bài ngẫu nhiên

Cùng 26 cụm, cùng câu hỏi, cùng nhãn; chỉ đổi bài mẫu.

| Bài mẫu | Loại cụm đúng | Cùng chuyện nhận ra | Nhận nhầm | Nhận nhầm khi thêm luật loại cụm |
|---|---|---|---|---|
| 6 gần tâm + 7 lưu sẵn | 17/19 | 14/15 | 4/50 | 4/50 (nhận ra 13/15) |
| 13 ngẫu nhiên | 18/19 | 14/15 | 1/50 | 1/50 (nhận ra 14/15) |
| 30 ngẫu nhiên | 18/19 | 15/15 | 3/50 | 1/50 (nhận ra 15/15) |

- Ngưỡng 0,7. **Luật loại cụm:** cụm một chuyện chỉ vào topic `EVENT`, cụm nhiều chuyện chỉ vào topic không phải `EVENT`.
- Bài ngẫu nhiên sửa được câu hỏi loại cụm: cả bốn cụm rộng gây lỗi không còn bị chấm là một chuyện.
- Câu "cùng chuyện" đứng một mình vẫn sai: 30 bài không tốt hơn 13 bài ở phần nhận nhầm. Phải kết hợp với loại cụm.
- Lỗi còn lại: cụm cưới hỏi vào topic "Bích Phương và Tăng Duy Tân", vì topic đó mang nhãn `GENERAL` nhưng tên lại là một chuyện cụ thể.
- Luật loại cụm được nghĩ ra sau khi xem dữ liệu này, nên phải kiểm lại trên cụm mới.

## Vì sao cụm rộng bị coi là một chuyện

| Cụm | Tỉ lệ bài nhắc chuyện nổi bật: gần tâm | Bài ngẫu nhiên |
|---|---|---|
| Chứng khoán (Fed) | 5/6 | 14/30 |
| Doanh nghiệp (giải thưởng) | 3/6 | 5/30 |
| Gia đình (Hậu Hoàng) | 2/6 | 1/30 |
| Cưới hỏi (Bích Phương, Tăng Duy Tân) | 0/6 | 0/30; đếm trên 300 bài: 19 (6%) |

- Ba cụm đầu: bài gần tâm phóng đại chuyện nổi bật.
- Cụm cưới hỏi: do mẫu nhỏ. 4/7 bài lưu sẵn tình cờ nhắc cặp đôi này dù tỉ lệ thật khoảng 6%.
- Đếm bằng từ khóa trong 400 ký tự đầu, nên là ước lượng.

Nhãn prod của topic nhận các cụm này (P(EVENT) của run đó): chứng khoán `GENERAL` (0), cưới hỏi `GENERAL` (0,49), doanh nghiệp `EVENT` (0,51). Code lấy nhãn cao nhất, không có ngưỡng.

## Kiểm trên bộ mới (holdout)

32 cụm bốc ngẫu nhiên từ hai cặp run chưa dùng (14/12 và 22/12). Câu hỏi, 30 bài ngẫu nhiên, ngưỡng 0,7 và luật loại cụm giữ nguyên; nhãn viết trước khi gọi LLM.

| Cách | Cùng chuyện nhận ra | Nhận nhầm |
|---|---|---|
| Cosine trừ tâm ≥ 0,9 | 14/14 | 5/64 |
| LLM, không có luật loại cụm | 12/14 | 4/64 |
| **LLM + luật loại cụm (đã đóng băng)** | **12/14** | **2/64** |

- Loại cụm đúng 24/29, thấp hơn bộ đầu (18/19).
- Cụm một chuyện: nhận ra 4/4 (bộ đầu 7/7). Hai lần bỏ sót đều là chủ đề chung với chủ đề chung (bản tin BNC Now, ma túy); theo thiết kế, loại này nối bằng bài chung chứ không dựa vào LLM.
- Hai lần nhầm: cụm 1.805 bài đời tư nghệ sĩ vào topic "Bích Phương và Tăng Duy Tân"; cụm clip lặt vặt vào "Showbiz".
- Lỗi nặng nhất: cụm tin cứu người, đi lạc được chấm "một chuyện" 0,98 và cùng chuyện "Ông Thân Nhơn cứu người" 0,99, trong khi chỉ 7/30 bài nhắc vụ đó. Luật loại cụm chặn được ca này chỉ vì topic cũ mang nhãn `GENERAL`.

Kết luận: hỏi LLM "phần lớn bài có nói về một chuyện không" chưa đáng tin; nó không đếm mà bị chuyện nổi bật kéo. Hướng thử tiếp: hỏi **từng bài** có thuộc chuyện đó không, rồi code đếm tỉ lệ.

## Hỏi từng bài, code đếm

Cùng 58 cụm và nhãn của hai bộ. Ngưỡng đặt trước lần chạy đầy đủ:

- **Thuộc topic X:** hỏi từng bài; nối khi ≥ 50% số bài thuộc X. Không hỏi ứng viên có cosine dưới 0,6.
- **Một chuyện:** hỏi 30 cặp bài; là một chuyện khi ≥ 25% số cặp cùng chuyện (chuyện chiếm nửa cụm thì khoảng 0,5 × 0,5).
- Luật loại cụm giữ nguyên.

| Phép đo (gộp hai bộ) | Hỏi cả cụm | Hỏi từng bài |
|---|---|---|
| Một chuyện hay không | 45/48 | 46/48 |
| Cụm một chuyện vào đúng topic | 11/11 | 11/11 |
| Nhận nhầm | 3/114 | 0/114 |
| Chủ đề chung vào đúng chủ đề chung | 16/18 | 7/18 |

- Cụm cứu người: 7/30 bài thuộc vụ Thân Nhơn, khớp đếm tay; không còn bị coi là một chuyện.
- Hai ca sai loại cụm nằm sát ngưỡng: trích đoạn phim truyền hình (0,27) và chuyến thăm Nga của Chủ tịch Quốc hội (0,17).
- **Không dùng cho chủ đề chung:** từng bài về một cầu thủ không "nói về Bóng đá" theo cách hỏi này. Loại này nối bằng bài chung như thiết kế.
- Bộ holdout không còn là dữ liệu mới với cách này, vì ý tưởng nảy ra sau khi xem lỗi của nó. Ngưỡng thì đặt trước.

### Loại cụm: hỏi cả danh sách hay xét từng cặp

| Cách | Đúng | Cụm một chuyện nhận ra |
|---|---|---|
| Cả danh sách, xác suất "một chuyện" ≥ 0,5 | 45/48 | 13/13 |
| Cả danh sách, ≥ 0,7 | 47/48 | 13/13 |
| 30 cặp bài, ≥ 25% cùng chuyện | 46/48 | 12/13 |

Xét cặp không tốt hơn, nên chọn hỏi cả danh sách vì đơn giản và rẻ hơn. Mức 0,7 ở đây chọn sau khi đã xem kết quả. Ca sai còn lại là cụm cứu người (0,98), sai rất tự tin. Hai cụm lẫn lộn trong bộ mới đều bị gọi là chủ đề chung.

## Chỉ dùng code thì tới đâu

Cùng 58 cụm, 1.740 bài, cùng nhãn. Không gọi LLM thêm.

**(1) Cụm có phải một chuyện không** (48 cụm có nhãn chắc; 13 là một chuyện). Tín hiệu là độ giống trung bình giữa các bài trong cụm. Ngưỡng chọn trên một bộ, chấm trên bộ kia, làm cả hai chiều:

| Cách | Đúng | Cụm một chuyện nhận ra |
|---|---|---|
| Luôn trả lời "không" | 35/48 | 0/13 |
| Embedding | 34/48 | 5/13 |
| Từ ngữ (TF-IDF) | 35/48 | 6/13 |
| LLM xét cặp bài | 46/48 | 12/13 |

Cụm chủ đề chung có văn mẫu (kết quả xổ số, bản tin HTV, quảng cáo VinFast) giống nhau về chữ hơn cả cụm một chuyện.

**(2) Cụm có tiếp tục topic cũ không.** Tín hiệu là tỉ lệ bài mẫu đã thuộc topic đó ở run trước, ngưỡng 50%. Chỉ khoảng 5% bài là bài mới.

| Cách | Cụm một chuyện | Chủ đề chung | Nhận nhầm |
|---|---|---|---|
| Code, bài chung | 9/11 | 17/18 | 8/114 |
| LLM từng bài | 11/11 | 7/18 | 1/114 |

- Code sót hai ca: Jensen Huang điều trần (0% bài chung) và Hậu Hoàng qua đời (17%, vì topic cũ đã bị chuyện khác ghi đè).
- Code nhầm khi cụm rộng nuốt topic một chuyện, hoặc ngược lại: Kim Sang-sik với "Bóng đá" (93%), cụm phim với "Avengers: Doomsday" (87%), cụm nghệ sĩ với "Bích Phương" (80%).

## Một lần hỏi mỗi cụm

Áp trên dữ liệu đã lưu, chỉ giữ cụm có P(một chuyện) ≥ 0,7: nối topic cũ bằng bài chung ≥ 50% hoặc LLM nói cùng chuyện đạt 11/11, nhận nhầm 2/30 (chỉ dùng code: 9/11). Còn 16/58 cụm được giữ, chiếm 26% số bài. Đây là tính lại từ câu trả lời cũ, chưa phát lại cả chuỗi run.

## Câu hỏi quảng cáo riêng

**Vấn đề.** Bước phân tích bắt chọn một nhãn EVENT / GENERAL / NOISE. Chiến dịch bán hàng vừa là sự kiện vừa là quảng cáo nên nhãn lật giữa các run. Bảy trend bán hàng tìm thấy đều mở lúc nhãn là EVENT: 4 trend prod (thuộc 2 topic Shopee), 3 trend của backtest `bt-v0918-luna`.

**Cách đo.** Thêm một câu độc lập "phần lớn bài có do bên bán hoặc đối tác đăng để quảng bá không?" vào cùng lời gọi (`judge_ads.py`). 29 cụm chọn có chủ đích, gồm topic quảng cáo và topic nhắc thương hiệu nhưng không phải quảng cáo; nhãn (`labels-ads.json`) và ngưỡng 0,5 khóa trước khi gọi LLM. Chín ca thuộc backtest không còn lưu cụm nên lấy mẫu từ toàn bộ bài của topic. Thêm 58 cụm cũ để kiểm loại nhầm.

| | Kết quả ở 0,5 |
|---|---|
| Quảng cáo bị loại | 15/15 (thấp nhất 0,73) |
| Không phải quảng cáo được giữ | 6/8 |
| 13 cụm một chuyện của bộ cũ được giữ | 13/13 (cao nhất 0,03) |

- Hai ca loại nhầm: sân vận động VinFast (0,51, có bài của môi giới bất động sản) và 2 Ngày 1 Đêm (0,64, kênh chương trình tự quảng bá tập mới). Ngưỡng 0,7 cho 15/15 và 8/8, nhưng được chọn **sau khi xem kết quả**.
- Câu "một chuyện" một mình đã loại 11/15 cụm quảng cáo. Câu mới cần cho 4 cụm còn lại, đều là concert Shopee Sao Live, được chấm một chuyện 0,99–1,00.
- Sáu cụm ranh giới không chấm điểm. Đáng chú ý: sự kiện TRESemmé (0,72) bị loại, sinh nhật JoliPoli (0,46) được giữ. Bài sao dự sự kiện nhãn hàng là vùng khó.
- Thêm câu hỏi không làm đổi quyết định nào khác trên 58 cụm cũ (0/58 câu một chuyện, 0/171 câu cùng chuyện) và tốn thêm 192 token mỗi lời gọi, khoảng 5%.

## Mức bài trùng nào là đủ

`sweep_overlap.py`, chỉ cụm được giữ (một chuyện ≥ 0,7, quảng cáo < 0,7): 11 cặp cùng chuyện, 30 cặp khác chuyện. Tính lại trên câu trả lời đã lưu.

| Bài trùng tối thiểu | Chỉ code | Code hoặc LLM |
|---|---|---|
| 50% | 9/11, nhầm 2 | 11/11, nhầm 2 |
| 70% | 8/11, nhầm 1 | 11/11, nhầm 2 |
| 90% | 7/11, nhầm 1 | 11/11, nhầm 2 |

- Khi có LLM, điều kiện bài trùng không thêm được cặp đúng nào: LLM một mình đã nhận ra 11/11, đều từ 0,99.
- Hai cặp nhầm (ông Thân Nhơn 63% bài trùng, "Bóng đá" 93%) LLM cũng nhầm. Cặp "Bóng đá" là topic chung, sẽ không tồn tại trong thiết kế mới.
- Mẫu quá nhỏ để chọn chính xác giữa 60% và 80%.

## Tách thành hai lời gọi có tốt hơn không

`judge_split.py`: lời gọi 1 chỉ có 30 bài (câu loại cụm và quảng cáo), lời gọi 2 có 30 bài và các topic cũ (câu cùng chuyện). Cùng model, câu hỏi, bài và nhãn; 58 cụm cũ và 29 cụm quảng cáo.

| 58 cụm cũ | Một lời gọi | Hai lời gọi |
|---|---|---|
| Loại cụm đúng (ngưỡng 0,7) | 47/48 | 46/48 |
| Cụm giữ lại: cùng chuyện nhận ra | 11/11 | 11/11 |
| Cụm giữ lại: nhận nhầm | 2/30 | 3/33 |
| Token vào | 217.440 | 360.254 |

- Câu cùng chuyện: 171/171 xác suất giống hệt, dù lời gọi 2 không còn hai câu kia. Các câu trong một lời gọi không kéo nhau.
- Câu loại cụm đổi khi bỏ topic khỏi đầu vào: cụm nghệ sĩ `01a29051:6` từ 0,17 (loại, đúng) thành 0,81 (giữ, sai).
- 29 cụm quảng cáo không có topic ứng viên nên đầu vào hai cách giống hệt nhau; kết quả trùng nhau nhưng không nói gì về việc tách.
- Kết luận: giữ một lời gọi. Chỉ một cụm khác nhau nên không khẳng định một lời gọi đúng hơn, chỉ khẳng định tách không có lợi trên bộ này.

## Trùng từ 70% bài mà khác chuyện

5 trong 114 cặp khác chuyện, trên mọi cụm chưa lọc (tỉ lệ đo trên 30 bài mẫu; chưa áp điều kiện 25% số bài của topic cũ):

| Cụm | Topic cũ | Bài trùng | P(một chuyện) | P(cùng chuyện) |
|---|---|---|---|---|
| `01a29051:6` (văn toàn, cô dâu, diễn viên, cưới) | Mối quan hệ của Bích Phương và Tăng Duy Tân | 77% | 0.17 | 0.74 |
| `01a29051:50` (doanh nhân, doanh nghiệp, công thương, bộ công thương) | Giải thưởng Công nghiệp, Thương mại, Dịch vụ Việt Nam 2026 | 73% | 0.19 | 0.93 |
| `01a27692:2` (chồng, bích phương, con, mẹ) | Mối quan hệ của Bích Phương và Tăng Duy Tân | 80% | 0.55 | 0.95 |
| `01a27692:54` (kim sang-sik, hlv, hlv kim sang-sik, bóng đá việt nam) | Bóng đá | 93% | 1.00 | 1.00 |
| `01a29d31:24` (doomsday, avengers, chiếu, galaxy cinema) | Avengers: Doomsday | 87% | 0.00 | 0.51 |

- Bài trùng chỉ nói cụm chứa lại những bài cũ, không nói những bài đó đúng với danh tính của topic.
- Câu cùng chuyện cũng nhầm 4/5. Bốn ca bị chặn là nhờ câu "một chuyện", không phải nhờ câu cùng chuyện. Ca còn lại là topic chung "Bóng đá", không còn được tạo trong thiết kế mới khi LLM bật.

## Chi phí

Lượt đầu: 52 lời gọi, 113.584 token vào, khoảng 2.200 token mỗi lời gọi, trung vị 0,38 giây. Với giá 0,10 USD/1 triệu token vào (theo kết quả tìm kiếm, cần đối chiếu trang giá), phép thử tốn khoảng 0,011 USD; 30 lời gọi mỗi run tốn khoảng 0,007 USD. Lượt chấm lại: 52 lời gọi, 149.805 token, khoảng 0,015 USD. Holdout: 32 lời gọi, 113.130 token, khoảng 0,011 USD. Bản 30 bài tốn khoảng 3.600 token mỗi lời gọi. Hỏi từng bài: 1.012.560 token cho 58 cụm, khoảng 0,10 USD; khoảng 17.500 token mỗi cụm, tức khoảng 0,05 USD cho 30 cụm mỗi run. Câu quảng cáo: 87 lời gọi, 303.885 token, khoảng 0,03 USD. Hai lời gọi: 446.699 token, khoảng 0,04 USD.

## Giới hạn

- Bộ đầu chỉ 15 cặp cùng chuyện, holdout 14, trong đó cụm một chuyện là 7 và 4; đa số cặp khác chuyện là dễ.
- Hai lượt giống hệt nhau chỉ nói lên độ ổn định, không nói lên độ đúng.
- Tên và tóm tắt tạm chưa phải danh tính gốc trung tính như thiết kế.
- Bộ quảng cáo nhỏ, chọn có chủ đích, có nhiều cụm lặp lại cùng chiến dịch Shopee; chỉ 8 cụm đối chứng.

## Chạy lại

`fetch_cases.py` → `build_cases.py` (bản ngẫu nhiên: thay `posts` bằng kết quả `fetch_random.py`) → `judge.py` (trong container processor) → `score.py`. Holdout: `fetch_holdout.py` với `labels-holdout.json`. Hỏi từng bài: `judge_posts.py` → `score_posts.py`. Chỉ dùng code: `fetch_code_signals.py` → `score_code.py`. Câu quảng cáo: `fetch_ads.py` → `judge_ads.py` → `score_ads.py`. Tách lời gọi: `judge_split.py` → `score_split.py`. Kết quả ở `results/`; `cases.json` chứa trích đoạn bài công khai.

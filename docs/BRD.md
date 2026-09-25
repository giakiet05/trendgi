# Tài liệu Yêu cầu Nghiệp vụ (Business Requirements Document - BRD)

> **Dự án**: Xây dựng hệ thống phát hiện và phân tích xu hướng trực tuyến từ dữ liệu mạng xã hội tiếng Việt sử dụng thuật toán gom cụm và mô hình ngôn ngữ lớn  
> **Mã tài liệu**: BRD-KLTN-001  
> **Tiêu chuẩn áp dụng**: SEI CMMI-DEV v2.0 (Requirements Development - RD & Requirements Management - REQM) kết hợp ISO/IEC/IEEE 29148  
> **Sinh viên thực hiện**: Quách Gia Kiệt – MSSV: 23520819  
> **Cán bộ hướng dẫn**: TS. Đỗ Trọng Hợp  
> **Trường**: Đại học Công nghệ Thông tin, ĐHQG-HCM  

---

## 1. Kiểm soát tài liệu & Lịch sử sửa đổi (Document Control)

### 1.1. Bảng theo dõi phiên bản
| Phiên bản | Ngày ban hành | Người thực hiện | Tóm tắt nội dung thay đổi | Trạng thái |
| :---: | :---: | :---: | :--- | :---: |
| **1.0** | 25/09/2026 | Quách Gia Kiệt | Khởi tạo tài liệu BRD ban đầu | Đã duyệt |
| **1.1** | 25/09/2026 | Quách Gia Kiệt | Chuẩn hóa tài liệu theo chuẩn SEI: Loại bỏ hoàn toàn chi tiết kỹ thuật/giải pháp (Implementation-Independence), tập trung thuần túy vào năng lực nghiệp vụ | Phê duyệt |

### 1.2. Danh sách phê duyệt
| Vai trò | Họ và tên | Chức vụ / Đơn vị | Ngày phê duyệt |
| :--- | :--- | :--- | :---: |
| **Tác giả** | Quách Gia Kiệt | Sinh viên thực hiện KLTN | 25/09/2026 |
| **Cán bộ hướng dẫn** | TS. Đỗ Trọng Hợp | Giảng viên hướng dẫn, Khoa CNPM | Đang rà soát |

---

## 2. Bối cảnh & Tầm nhìn nghiệp vụ (Business Context & Vision)

### 2.1. Vấn đề thực tế (Problem Statement)
Mạng xã hội tại Việt Nam (TikTok, YouTube, Facebook, Threads) và các cơ quan báo chí trực tuyến tạo ra hàng triệu bài viết, video và bình luận mỗi ngày. Đây là nguồn dữ liệu khổng lồ chứa đựng các biến chuyển dư luận, thị hiếu và sự kiện xã hội. Tuy nhiên, các tổ chức và người dùng đang đối mặt với các rào cản lớn:
1. **Sự phụ thuộc vào giải pháp thương mại đóng kín**: Các nền tảng lắng nghe mạng xã hội thương mại hiện nay tính phí bản quyền dịch vụ rất cao, khiến các viện nghiên cứu, trường đại học, nhà nghiên cứu độc lập và doanh nghiệp vừa và nhỏ hoàn toàn không có khả năng tiếp cận.
2. **Cơ chế theo dõi nghèo nàn dựa vào từ khóa nhập trước**: Hầu hết công cụ yêu cầu người dùng phải tự suy đoán và nhập danh sách từ khóa cần theo dõi. Cơ chế này gây điểm mù thông tin, bỏ sót hoàn toàn các xu hướng mới nổi bất ngờ nằm ngoài dự đoán của con người.
3. **Đặc thù ngôn ngữ mạng xã hội tiếng Việt phức tạp**: Nội dung thực tế chứa mật độ cao từ lóng, teencode, từ viết tắt, câu từ mang tính mỉa mai châm biếm, khiến các giải pháp lọc đếm từ vựng truyền thống bị sai lệch nghiêm trọng.
4. **Quá tải thông tin và thiếu khả năng ra quyết định nhanh**: Việc hiển thị hàng nghìn bài viết rời rạc khiến người phân tích mất hàng giờ để đọc lướt, không có bản tóm tắt nguyên nhân cốt lõi và thiếu cảnh báo rủi ro tức thời.

### 2.2. Tầm nhìn dự án (Vision Statement)
Xây dựng một giải pháp mã nguồn mở, cho phép tự triển khai nội bộ với cơ chế tự chủ chi phí dịch vụ, có khả năng tự động thu thập thông tin từ đa nền tảng, phát hiện sớm các xu hướng trực tuyến mà không cần người dùng nhập từ khóa trước thông qua cơ chế phân cụm ngữ nghĩa tự thích ứng, đồng thời tận dụng trí tuệ nhân tạo để trích xuất tóm tắt và đánh giá rủi ro chuyên sâu với chi phí bản quyền nền tảng bằng 0 đồng.

### 2.3. Mục tiêu nghiệp vụ đo lường được (Business Objectives - SMART & KPIs)
* **BO-01 (Tự chủ chi phí bản quyền)**: Cung cấp giải pháp cho phép tự triển khai vận hành độc lập, giảm 100% chi phí bản quyền định kỳ so với các giải pháp phần mềm dạng dịch vụ đóng kín trên thị trường.
* **BO-02 (Rút ngắn thời gian phát hiện xu hướng)**: Tự động phát hiện các xu hướng mới nổi trong vòng tối đa 30–60 phút kể từ thời điểm sự kiện bắt đầu bùng nổ thảo luận trên không gian mạng.
* **BO-03 (Nâng cao tốc độ ra quyết định)**: Cung cấp bản tóm tắt nguyên nhân, nhãn cảm xúc và điểm rủi ro tự động ở cấp độ nhóm chủ đề, giúp rút ngắn 80% thời gian nghiên cứu và tổng hợp tin tức của chuyên viên phân tích.
* **BO-04 (Bảo toàn ngữ cảnh lịch sử)**: Tự động hợp nhất và theo dõi vòng đời của các sự kiện kéo dài qua nhiều chu kỳ tính toán, đảm bảo 0% sự cố phân mảnh một sự kiện thành nhiều xu hướng trùng lặp rời rạc.

---

## 3. Phân tích các bên liên quan & Chân dung người dùng (Stakeholders & Personas)

### 3.1. Ma trận trách nhiệm các bên liên quan (RACI Matrix)
| Nhóm đối tượng | Vai trò trong dự án | Trách nhiệm chính (RACI) |
| :--- | :--- | :---: |
| **Cán bộ hướng dẫn** | Định hướng học thuật, thẩm định phương pháp | **Accountable (Chịu trách nhiệm nghiệm thu)** |
| **Sinh viên thực hiện** | Khảo sát, thiết kế kiến trúc, triển khai hệ thống | **Responsible (Trực tiếp thực hiện)** |
| **Chuyên viên truyền thông / Marketer** | Người dùng thụ hưởng kết quả phát hiện xu hướng | **Consulted (Tham vấn nhu cầu sử dụng)** |
| **Nhà phân tích dữ liệu / Xã hội học** | Người dùng khai thác dữ liệu lịch sử và phân bố nguồn | **Consulted (Tham vấn nhu cầu nghiệp vụ)** |
| **Hội đồng bảo vệ KLTN** | Đánh giá chất lượng kỹ thuật và giá trị khoa học | **Informed (Nhận báo cáo kết quả)** |

### 3.2. Chân dung người dùng mục tiêu (User Personas)

#### Persona 1: Nguyễn Văn An – Chuyên viên Quản trị Thương hiệu (Brand Manager)
* **Bối cảnh**: Phụ trách theo dõi khủng hoảng truyền thông cho một doanh nghiệp dịch vụ.
* **Nỗi đau (Pain Points)**: Thường xuyên biết tin muộn khi khủng hoảng đã bùng nổ trên mạng xã hội; không có thời gian đọc từng bài viết; công cụ hiện tại quá đắt và bắt cài đặt từ khóa cứng.
* **Kỳ vọng**: Mở trang web là thấy ngay cảnh báo những chủ đề đang tăng trưởng đột biến, có mức độ rủi ro cao màu đỏ kèm tóm tắt nguyên nhân trong 3 dòng.

#### Persona 2: Trần Thị Mai – Nhà nghiên cứu Xã hội học & Dư luận số
* **Bối cảnh**: Nghiên cứu tác động của tin tức mạng xã hội đến tâm lý cộng đồng.
* **Nỗi đau**: Dữ liệu từ các công cụ hiện nay bị phân mảnh, không thấy được sự biến chuyển của một sự kiện qua nhiều ngày; khó so sánh dữ liệu giữa các nền tảng video ngắn và bài báo chính thống.
* **Kỳ vọng**: Có biểu đồ đường cong phát triển của xu hướng, xem được phân bố tỷ lệ nguồn tin và tải được báo cáo phân tích cảm xúc cộng đồng.

#### Persona 3: Lê Hoàng Nam – Kỹ sư Hệ thống / Nhà phát triển Tự triển khai (Self-Hosted Dev)
* **Bối cảnh**: Muốn dựng công cụ giám sát xu hướng cho viện nghiên cứu hoặc doanh nghiệp nội bộ.
* **Nỗi đau**: Lo ngại rò rỉ dữ liệu khi đẩy lên các nền tảng đám mây công cộng; chi phí gọi dịch vụ trí tuệ nhân tạo bên ngoài quá đắt nếu không kiểm soát được khối lượng dữ liệu xử lý.
* **Kỳ vọng**: Hệ thống cho phép tự triển khai nội bộ, tự quản lý tài khoản dịch vụ AI cá nhân, tối ưu hóa quy trình phân tích để tiết kiệm tối đa chi phí vận hành.

---

## 4. Phạm vi dự án (Project Scope)

### 4.1. Nằm trong phạm vi (In-Scope)
* **Thu thập dữ liệu đa nguồn**: Tiếp nhận dữ liệu định kỳ từ các kênh video, mạng xã hội và báo chí điện tử công khai có lưu lượng tương tác cao tại Việt Nam.
* **Tiền xử lý và chuẩn hóa nội dung**: Làm sạch nội dung văn bản tiếng Việt, chuẩn hóa ngôn ngữ mạng xã hội và loại bỏ nội dung rác hoặc quảng cáo vô nghĩa.
* **Phát hiện nhóm thảo luận không phụ thuộc từ khóa**: Tự động nhóm các bài viết có cùng nội dung sự kiện dựa trên mức độ tương đồng ngữ nghĩa mà không cần người dùng nhập trước danh sách từ khóa hay chỉ định số lượng nhóm.
* **Định lượng chỉ số xu hướng đa chiều**: Xếp hạng xu hướng dựa trên tốc độ gia tăng thảo luận, độ mới của thông tin, khối lượng tương tác cộng đồng và mức độ lan tỏa đa nguồn.
* **Trích xuất thông tin chuyên sâu tự động**: Tự động sinh tiêu đề sự kiện, tóm tắt diễn biến, phân loại sắc thái cảm xúc, đánh giá mức độ rủi ro và gợi ý khuyến nghị hành động theo định dạng dữ liệu có cấu trúc.
* **Khử trùng lặp và quản lý vòng đời**: Tự động hợp nhất các bài viết cùng một sự kiện giữa các chu kỳ cập nhật liên tiếp, theo dõi biến chuyển từ lúc mới phát sinh đến khi thoái trào.
* **Giao diện trực quan hóa thông tin**: Cung cấp bảng xếp hạng trực quan, các bộ lọc điều kiện, biểu đồ phân bố và trang thông tin chi tiết cho từng xu hướng.

### 4.2. Nằm ngoài phạm vi (Out-of-Scope)
* Thu thập nội dung từ các hội nhóm kín, tài khoản cá nhân riêng tư hoặc dữ liệu vi phạm chính sách bảo mật của các nền tảng mạng xã hội.
* Tính năng tự động tạo tài khoản, đăng bài, bình luận, seeding hoặc can thiệp trực tiếp vào các nền tảng mạng xã hội.
* Xử lý và nhận diện chuyên sâu dữ liệu âm thanh hoặc hình ảnh video (hệ thống chỉ tập trung trích xuất thông tin dạng văn bản và chỉ số tương tác).
* Mở rộng hỗ trợ các ngôn ngữ khác ngoài tiếng Việt trong phạm vi thử nghiệm của đề tài.

---

## 5. Khái niệm vận hành & Kịch bản người dùng (Operational Concepts & User Scenarios)

### 5.1. Quy trình nghiệp vụ hiện trạng (AS-IS Process)
1. Người dùng mở thủ công từng ứng dụng mạng xã hội hoặc đăng nhập vào hệ thống thương mại trả phí.
2. Người dùng tự suy đoán từ khóa và gõ vào thanh tìm kiếm.
3. Người dùng đọc lướt hàng chục bài viết, tự ghi chép và tự tổng hợp xem chủ đề nào đang nóng.
4. *Hệ quả*: Tốn từ 3–4 giờ mỗi ngày, phụ thuộc cảm tính chủ quan, dễ bỏ sót sự kiện bất ngờ và chi phí bản quyền đắt đỏ.

```
[Người dùng] ---> Tự mở từng MXH ---> Tự nghĩ từ khóa ---> Đọc từng bài ---> Tự tổng hợp thủ công
(Tốn 3-4 giờ/ngày, góc nhìn bị thu hẹp, chi phí cao)
```

### 5.2. Quy trình nghiệp vụ tương lai kỳ vọng (TO-BE Process)
1. Dữ liệu từ các nguồn công khai được tự động thu nạp liên tục vào hệ thống trung tâm.
2. Hệ thống định kỳ tự động làm sạch và gom các bài viết cùng sự kiện lại với nhau theo ngữ nghĩa mà không cần bất kỳ từ khóa nào từ người dùng.
3. Trí tuệ nhân tạo phân tích nội dung đại diện của từng nhóm, tự động sinh tiêu đề, viết bản tóm tắt, dán nhãn cảm xúc và chấm điểm mức độ rủi ro.
4. Người dùng mở giao diện tổng quan: Bảng xếp hạng xu hướng đã sẵn sàng với các nhãn trạng thái trực quan.
5. Người dùng chỉ mất 3–5 phút để nắm trọn toàn bộ diễn biến xã hội trong 24 giờ qua.

```
[Đa nền tảng] ---> [Thu thập tự động] ---> [Phân cụm ngữ nghĩa] ---> [AI Tóm tắt & Đánh giá] ---> [Giao diện Trực quan]
                                                                                                  |
                                                                                     (Người dùng nắm bắt trong 5 phút)
```

### 5.3. Các kịch bản người dùng cốt lõi (User Scenarios / User Stories)

#### Kịch bản 1 (US-01): Khám phá xu hướng thịnh hành đa nền tảng
* **Mô tả**: Với tư cách là một Chuyên viên Quản trị Thương hiệu, tôi muốn xem bảng xếp hạng các xu hướng đang diễn ra trên mạng xã hội Việt Nam được cập nhật tự động gần thời gian thực, để tôi nắm bắt ngay các chủ đề đang bùng nổ mà không cần phải tự lướt từng nền tảng.
* **Tiêu chí nghiệm thu nghiệp vụ**:
  * Bảng xếp hạng hiển thị rõ ràng thứ hạng, tiêu đề chuẩn hóa, điểm xu hướng và nguồn gốc dữ liệu.
  * Hỗ trợ lọc nhanh theo từng nguồn hoặc xem toàn bộ đa nguồn kết hợp.

#### Kịch bản 2 (US-02): Phát hiện sớm xu hướng mới nổi (Emerging Detection)
* **Mô tả**: Với tư cách là một Marketer, tôi muốn hệ thống nhận diện và gắn nhãn nổi bật các xu hướng mới bắt đầu xuất hiện trong 1–2 giờ qua với tốc độ lan truyền nhanh, để tôi có thể đón đầu làm nội dung truyền thông trước khi xu hướng bão hòa.
* **Tiêu chí nghiệm thu nghiệp vụ**:
  * Xu hướng có tốc độ tăng trưởng đột biến phải được gắn huy hiệu trạng thái riêng biệt (`Emerging`).
  * Có bộ lọc cho phép người dùng chỉ xem các xu hướng mới nổi này.

#### Kịch bản 3 (US-03): Đọc tóm tắt và đánh giá rủi ro chuyên sâu qua AI
* **Mô tả**: Với tư cách là một Nhà phân tích, tôi muốn đọc bản tóm tắt nguyên nhân cốt lõi, biểu đồ sắc thái cảm xúc và mức độ rủi ro tiềm ẩn của từng xu hướng, để tôi ra quyết định xử lý mà không cần đọc hàng trăm bài viết chi tiết.
* **Tiêu chí nghiệm thu nghiệp vụ**:
  * Khi bấm vào xem một xu hướng, giao diện hiển thị bản tóm tắt ngắn gọn không quá 3 gạch đầu dòng.
  * Hiển thị mức độ cảnh báo rủi ro bằng màu sắc trực quan (Xanh: Thấp, Vàng: Trung bình, Đỏ: Cao) kèm khuyến nghị hành động cụ thể.

#### Kịch bản 4 (US-04): Theo dõi dòng thời gian và khử trùng lặp sự kiện
* **Mô tả**: Với tư cách là một Nhà nghiên cứu, tôi muốn một sự kiện kéo dài nhiều ngày được lưu trữ tập trung vào một hồ sơ xu hướng duy nhất, để tôi theo dõi được biểu đồ diễn biến từ lúc phát sinh đến lúc kết thúc thay vì bị chia nhỏ thành nhiều bản ghi rải rác.
* **Tiêu chí nghiệm thu nghiệp vụ**:
  * Dữ liệu các bài viết mới của cùng sự kiện phải được tự động gộp vào xu hướng đã tồn tại.
  * Hiển thị biểu đồ lịch sử biến động điểm của xu hướng theo các mốc thời gian.

---

## 6. Các yêu cầu nghiệp vụ cốt lõi (Business Requirements - BR)

* **BR-01 (Thu thập đa nguồn độc lập)**: Hệ thống phải có khả năng tiếp nhận dữ liệu định kỳ từ tối thiểu 3 nguồn nội dung số công khai khác nhau tại Việt Nam, đảm bảo sự cố gián đoạn của một nguồn không làm tê liệt toàn bộ luồng nghiệp vụ.
* **BR-02 (Phát hiện không phụ thuộc từ khóa)**: Hệ thống phải phát hiện được các chủ đề thảo luận chung một cách hoàn toàn tự động dựa trên mức độ tương đồng ngữ nghĩa, loại bỏ yêu cầu người dùng phải khai báo từ khóa theo dõi trước.
* **BR-03 (Nhận diện tốc độ tăng trưởng)**: Hệ thống phải tính toán được tốc độ gia tăng thảo luận và độ tươi mới của thông tin theo thời gian thực để phân loại các mức độ ưu tiên của xu hướng.
* **BR-04 (Trích xuất tri thức cấp cụm tối ưu)**: Hệ thống phải thực hiện tóm tắt, dán nhãn cảm xúc và đánh giá rủi ro trên cấp độ đại diện của nhóm bài viết, đảm bảo tiết kiệm tối đa chi phí vận hành dịch vụ trí tuệ nhân tạo.
* **BR-05 (Duy trì tính liên tục và khử trùng lặp)**: Hệ thống phải so sánh và nhận diện các nhóm chủ đề thuộc cùng một sự kiện diễn ra qua nhiều khung giờ khác nhau để hợp nhất dữ liệu, bảo toàn tính liên tục của xu hướng.
* **BR-06 (Tự chủ triển khai và chi phí)**: Hệ thống phải vận hành được trên hạ tầng máy chủ cục bộ hoặc đám mây độc lập, cho phép người dùng tự đưa khóa dịch vụ AI cá nhân vào cấu hình mà không chịu bất kỳ chi phí bản quyền nền tảng nào.

---

## 7. Quy tắc nghiệp vụ (Business Rules - BU-R)

### BU-R-01: Tiêu chí công nhận một Xu hướng
* Một nhóm bài viết chỉ được hệ thống chính thức công nhận và khởi tạo thành một bản ghi xu hướng khi thỏa mãn đồng thời:
  1. Số lượng bài viết liên quan trong nhóm đạt tối thiểu $N_{\min} \ge 3$ bài viết.
  2. Tổng khối lượng tương tác tích lũy (Lượt xem, thích, bình luận, chia sẻ) đạt ngưỡng tối thiểu theo quy định cấu hình nghiệp vụ.
  3. Không bị hệ thống phân loại là dữ liệu phân tán, tin rác hoặc nhiễu.

### BU-R-02: Phân định 4 trạng thái Vòng đời Xu hướng
Hệ thống quản lý và hiển thị trạng thái của xu hướng theo 4 giai đoạn logic:
1. **Mới nổi (Emerging)**: Tốc độ tăng bài viết mới rất nhanh trong khung giờ gần nhất, tổng số bài còn ít nhưng chỉ số gia tốc tăng trưởng cao.
2. **Bùng nổ (Spiking)**: Lượng thảo luận tăng vọt trên diện rộng, độ phủ bài viết xuất hiện đồng thời trên nhiều nguồn khác nhau.
3. **Đạt đỉnh (Peaked)**: Lượng tương tác và số bài đạt mức tối đa nhưng tốc độ sinh bài viết mới bắt đầu đi ngang hoặc chững lại.
4. **Thoái trào (Decaying)**: Không còn bài viết mới xuất hiện trong các chu kỳ gần nhất, điểm tươi mới giảm dần theo thời gian.

### BU-R-03: Thang đo Đánh giá Mức độ Rủi ro (Risk Scoring Rules)
* **Thấp (Low - Màu xanh)**: Các xu hướng mang tính chất giải trí, phong cách sống, kiến thức khoa học, thể thao; tỷ lệ cảm xúc tiêu cực $< 15\%$.
* **Trung bình (Medium - Màu vàng)**: Các sự việc tranh luận quan điểm xã hội, phản ánh chất lượng dịch vụ ở mức độ vừa phải; tỷ lệ cảm xúc tiêu cực từ $15\% - 40\%$.
* **Cao (High - Màu đỏ)**: Các sự cố thiên tai, tai nạn nghiêm trọng, lừa đảo tài chính, phát ngôn vi phạm pháp luật, khủng hoảng tẩy chay thương hiệu quy mô lớn; tỷ lệ cảm xúc tiêu cực $> 40\%$ hoặc chứa các thực thể cảnh báo nguy hiểm.

### BU-R-04: Ngưỡng Hợp nhất Xu hướng (Deduplication Threshold)
* Khi một nhóm bài viết mới xuất hiện ở chu kỳ hiện tại, hệ thống thực hiện đo độ tương đồng tổng hợp với các xu hướng đang hoạt động trong vòng 48 giờ trước đó.
* Nếu độ tương đồng vượt ngưỡng quy định ($\ge 0.75$), hệ thống bắt buộc phải hợp nhất vào xu hướng cũ và cập nhật lại điểm số, không được tạo xu hướng mới.

---

## 8. Ràng buộc, Giả định & Ma trận truy xuất hai chiều (Traceability Matrix)

### 8.1. Ràng buộc nghiệp vụ (Constraints)
* **Ràng buộc pháp lý và chính sách**: Hệ thống chỉ thu thập thông tin công khai từ các nguồn mở; nghiêm cấm thu thập dữ liệu cá nhân nhạy cảm, tin nhắn riêng tư hoặc các nội dung yêu cầu đăng nhập tài khoản cá nhân.
* **Hạn mức tài nguyên bên ngoài**: Tuân thủ hạn mức truy xuất dữ liệu công khai từ các nền tảng mạng xã hội và định mức gọi dịch vụ trí tuệ nhân tạo theo quy định của nhà cung cấp.

### 8.2. Giả định nghiệp vụ (Assumptions)
* Các nguồn dữ liệu mục tiêu (kênh tin tức, trang công khai) duy trì việc đăng tải nội dung thường xuyên trong suốt quá trình hệ thống vận hành.
* Người dùng tự trang bị tài khoản hoặc khóa dịch vụ trí tuệ nhân tạo hợp lệ hoặc có hạ tầng máy tính nội bộ đáp ứng yêu cầu vận hành.

### 8.3. Ma trận truy xuất hai chiều theo chuẩn SEI CMMI (Bidirectional Traceability Matrix)

Bảng ánh xạ truy xuất đảm bảo mọi mục tiêu nghiệp vụ đều được giải quyết bằng các yêu cầu cụ thể và được hiện thực hóa bằng các năng lực sản phẩm tương ứng:

| Mã Mục tiêu (BO) | Mã Yêu cầu Nghiệp vụ (BR) | Kịch bản Người dùng (US) | Quy tắc Nghiệp vụ (BU-R) | Năng lực Sản phẩm đảm nhiệm |
| :--- | :--- | :--- | :--- | :--- |
| **BO-01** (Chi phí 0đ) | **BR-06** (Tự chủ triển khai) | Tất cả các kịch bản | Toàn bộ quy tắc | **Phân hệ Đóng gói & Vận hành Độc lập** |
| **BO-02** (Phát hiện sớm) | **BR-01** (Đa nguồn)<br>**BR-02** (Không keyword)<br>**BR-03** (Tốc độ gia tăng) | **US-01** (Đa nền tảng)<br>**US-02** (Mới nổi) | **BU-R-01** (Công nhận)<br>**BU-R-02** (Vòng đời) | **Phân hệ Thu thập Đa nguồn**<br>**Phân hệ Phân cụm Ngữ nghĩa Tự thích ứng** |
| **BO-03** (Tốc độ ra quyết định) | **BR-04** (Trích xuất tri thức) | **US-03** (Tóm tắt & Rủi ro) | **BU-R-03** (Thang đo rủi ro) | **Phân hệ Trích xuất Tri thức Thông minh**<br>**Phân hệ Giao diện Báo cáo Trực quan** |
| **BO-04** (Bảo toàn lịch sử) | **BR-05** (Khử trùng lặp chu kỳ) | **US-04** (Dòng thời gian) | **BU-R-04** (Ngưỡng hợp nhất) | **Phân hệ Quản lý Vòng đời & Khử trùng lặp**<br>**Phân hệ Lưu trữ Dữ liệu Lịch sử** |

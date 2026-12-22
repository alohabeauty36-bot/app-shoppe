# App Shoppe – quản lý nhiều tài khoản Shopee bằng Chrome profile + proxy

**Bản 0.23.0.** Mỗi tài khoản Shopee là một profile trình duyệt riêng (cookie, đăng nhập tách biệt), mỗi profile gán một proxy. Trình duyệt được mở bằng Playwright, nên các bản sau có thể thêm tự động điền form đăng sản phẩm.

## Chạy nhanh: bấm đúp RUN.bat

Không cần cài Python hay bất cứ thứ gì:

1. Trên GitHub bấm **Code → Download ZIP**, giải nén ra một thư mục (vd `D:\AppShoppe`).
2. Bấm đúp **`RUN.bat`**.
   - **Lần đầu** file tự tải Python 3.12 và các thư viện vào thư mục `.runtime` trong dự án (khoảng 150 MB, mất vài phút, cần mạng). Không cài gì vào Windows, không cần quyền admin.
   - **Từ lần sau** bấm là app mở ngay. Khi cập nhật code mới mà `requirements.txt` thay đổi, `RUN.bat` tự cài thêm thư viện.
3. Máy cần có Google Chrome hoặc Microsoft Edge (Windows 10/11 luôn có sẵn Edge).

Nếu app không mở lên: chạy `RUN.bat --console` (hoặc kéo thả RUN.bat vào cửa sổ cmd rồi thêm ` --console`) để xem lỗi. Muốn cài lại từ đầu: xóa thư mục `.runtime` rồi bấm `RUN.bat`.
Dữ liệu của bạn (profile, sản phẩm, lịch sử) nằm trong thư mục `data`, không bị ảnh hưởng khi xóa `.runtime`.

## Cập nhật phần mềm ngay trong app (từ 0.7.0)

Cột trái → **Cập nhật**. App kiểm tra GitHub, cho xem bản mới có gì thay đổi, bấm **Cập nhật ngay** là app tự:

1. Tải mã nguồn mới nhất (nhánh `main`) về `data/updates`.
2. Sao lưu các file sắp bị thay vào `data/updates/backup_<ngày giờ>` (giữ 3 bản gần nhất), rồi chép đè code mới. Lỗi giữa chừng thì tự trả lại bản cũ.
3. Đóng app (và các trình duyệt đang mở), rồi tự mở lại. Nếu bản mới cần thêm thư viện, một cửa sổ đen hiện ra cài thêm trong vài phút rồi tự mở app.

- **Không đụng tới** thư mục `data` (profile, đăng nhập Shopee, sản phẩm, lịch sử) và `.runtime`.
- Mỗi lần mở app (và mỗi 6 giờ) app tự kiểm tra bản mới; có bản mới thì nút ở cột trái đổi thành **Có bản mới** kèm chấm xanh. Tắt tự kiểm tra trong hộp thoại Cập nhật.
- Không cho cập nhật khi đang có lượt đăng sản phẩm chạy dở.
- Trước khi báo **Có bản mới**, app so từng file trên máy với GitHub: file đã giống hệt thì coi là bản mới nhất (từ 0.10.2; sửa lỗi thư mục app có `.git` cũ nên cập nhật xong vẫn báo có bản mới).
- Đang dùng bản mới nhất vẫn có nút **Cài lại bản mới nhất** (sửa khi lỡ xóa/sửa hỏng file).
- Bản **.exe** (PyInstaller) cập nhật theo **Release** mới nhất trên GitHub (đẩy tag `v...` mới có Release). File .exe đang chạy không ghi đè được nên app tải sẵn, thoát, rồi một script chép đè và mở lại.
- Bản 0.6.0 trở về trước chưa có nút này: tải ZIP 0.7.0 về giải nén đè lên thư mục app **một lần** (giữ nguyên thư mục `data` và `.runtime`), từ đó về sau chỉ cần bấm nút.

Lần đầu mở app trên Windows, app hỏi một lần có tạo **biểu tượng App Shoppe ngoài Desktop** không (làm lại ở **Giới thiệu → Tạo lối tắt ngoài Desktop**).

## Bản thương mại: đăng nhập, gói Thường / VIP, kho sản phẩm (từ 0.18.0)

Chức năng này **mặc định tắt**: dòng `API_URL` trong `app_shoppe/config.py` để trống thì app chạy như trước, không hỏi đăng nhập. Điền địa chỉ máy chủ của bạn vào thì app bắt đăng nhập. Các API máy chủ cần có: xem [docs/API.md](docs/API.md).

| | Gói Thường | Gói VIP |
|---|---|---|
| Số shop | 3 (máy chủ đổi được theo từng tài khoản) | Không giới hạn |
| Kho sản phẩm | 9 ảnh, 1-2 video mỗi sản phẩm | Không giới hạn ảnh, video, thêm ảnh, video kho VIP (từ 0.23.0) |
| Tên, mô tả | 1 bộ cho mọi shop | Nhiều bộ theo từng đợt, mỗi shop một bộ |
| Chức năng còn lại | Đủ | Đủ |

- **Trang đăng nhập** hiện trước cửa sổ chính. Tích "Nhớ đăng nhập" thì lần sau vào thẳng; phiên được mã hóa trên máy. Trang có **mã máy** để khách đọc cho bạn khi cần đổi máy.
- **Cập nhật ngay ở trang đăng nhập** (từ 0.20.1): góc dưới có nút **Cập nhật phần mềm**, có bản mới thì đổi thành **Có bản mới ...**. Máy chủ bắt lên bản mới thì hiện thêm nút **Cập nhật phần mềm** ngay dưới câu báo. Không cần đăng nhập vẫn cập nhật được.
- **Ô tài khoản** ở thanh bên: tên, gói, số ngày còn lại. Bấm vào để xem giới hạn, kiểm tra lại, đăng xuất.
- App hỏi lại máy chủ mỗi 30 phút. Tài khoản bị khóa hoặc hết hạn thì app đưa về trang đăng nhập; lượt đang đăng dở vẫn chạy xong, lượt chờ đến giờ được giữ lại.
- Mất mạng hoặc máy chủ lỗi: dùng tạm được 24 giờ kể từ lần kiểm tra gần nhất.
- **Vượt số shop** (vd hạ từ VIP xuống Thường): các shop thêm trước được dùng, shop còn lại ghi "Ngoài gói", không bị xóa. Từ 0.21.0 máy chủ cũng giữ số shop, xem mục dưới.
- **Đồng bộ kho** (trang Sản phẩm, cạnh ô tìm kiếm): lấy sản phẩm bạn chia sẻ cho tài khoản. Cột ảnh ghi "Kho". Ảnh, video chỉ tải từ Google Drive khi đăng, giữ tạm trong `data/media_cache` (tối đa khoảng 3 GB, tự dọn).
- Khách sửa được giá, kho hàng, SKU, ngành hàng của sản phẩm kho; đồng bộ không ghi đè.

### Người bán chỉnh cài đặt từ xa (từ 0.19.0)

Trang quản trị (repo `api_products`, mục **Cài đặt app**) đổi được cài đặt của mọi app, theo gói hoặc riêng một tài khoản: cách đăng, nhịp đăng, nội dung theo shop, trình duyệt, proxy, loại tin Telegram, cách điền form Shopee.

- App nhận khi đăng nhập, khi mở app và 30 phút một lần. Nhận được thì báo ở thanh dưới cùng. Mất mạng thì dùng cài đặt nhận lần trước.
- Mục **bắt buộc** bị mờ trong app và áp cho cả lượt đăng đã xếp lịch. Mục **đặt sẵn** đổi theo mỗi khi người bán đổi, khách vẫn chỉnh lại được.
- Phần sửa cách điền form đè lên `data/shopee_form.json`, không ghi vào file đó.
- Chế độ nội bộ (không có `API_URL`) không dùng phần này.
- Trang quản trị có **Nhật ký**: khách nào gọi API nào, gặp lỗi gì. Lượt gọi không tới được máy chủ (mất mạng, hosting lỗi) thì app báo lại khi có mạng, chỉ gồm tên API, loại lỗi và thời gian.

**Chạy thử không cần máy chủ thật:** bấm đúp **`CHAY_THU.bat`**: app mở cùng máy chủ giả lập, đóng app là dừng. Tạo tài khoản quản trị của riêng bạn để chạy thử: `.runtime\venv\Scripts\python.exe tools\mock_api.py --add-admin ten@gmail.com` (hỏi mật khẩu, chỉ lưu dạng băm trong `data`). Muốn chạy máy chủ riêng: mở cmd trong thư mục app, chạy `.runtime\venv\Scripts\python.exe tools\mock_api.py`. Mở cmd thứ hai: `set APP_SHOPPE_API=http://127.0.0.1:8787/v1` rồi `RUN.bat`. Tài khoản mẫu `thuong`, `vip`, `hethan`, `khoa`, mật khẩu `demo1234`. Ảnh và video mẫu là file giả, đừng đăng lên shop thật.

**Trước khi giao cho khách:**
1. Điền `API_URL`, đẩy tag `v...` để GitHub đóng gói .exe. Chỉ giao file .exe, không giao mã nguồn.
2. Làm API `GET /app/latest` để nút Cập nhật của bản .exe lấy bản mới từ máy chủ của bạn.
3. Chuyển repo sang riêng tư. Sau đó nút Cập nhật của bản chạy bằng RUN.bat không dùng được nữa, cập nhật bằng `git pull`.

Giới hạn cần biết: app Python đóng gói .exe vẫn có thể bị người rành kỹ thuật sửa. Thứ chặn được thật là máy chủ, nên máy chủ chỉ gửi đúng số ảnh, video, nội dung của từng gói.

### Số shop do máy chủ giữ, báo lượt đăng (từ 0.21.0)

- **Trước mỗi lượt đăng**, app đọc mã người dùng Shopee của profile (cookie `SPC_U`, có sau khi đăng nhập Shopee) và khai với máy chủ. Máy chủ tính số shop chung mọi máy của tài khoản. Shop vượt gói thì lượt báo lỗi ở bước đầu, kèm tên các shop đang dùng; khách nhờ người bán xóa shop cũ ở trang quản trị rồi bấm **Đăng lại**.
- Mất mạng: shop đã được máy chủ cho đăng trước đây thì đăng tiếp, shop đăng lần đầu phải chờ có mạng. Máy chủ chưa có chức năng này hoặc người bán tắt nó thì app không chặn; gặp máy chủ chưa lên bản mới thì app thôi gọi các API shop, lượt đăng trong 6 giờ (máy chủ cũ đếm lượt gọi API không có là gọi sai và có thể tự chặn IP).
- **Sau mỗi lượt** (đã lưu, shop có sẵn, lỗi) app gửi kết quả cho người bán: tên sản phẩm, mã kho, mã shop, ghi chú lỗi. Không gửi mô tả, ảnh, proxy hay mật khẩu. Mất mạng thì giữ trong máy, gửi khi có mạng (giữ tối đa 29 ngày).
- **Nhiều máy cùng tài khoản**: app lấy lượt đăng của máy khác, sản phẩm kho đã đăng lên cùng shop (cùng mã Shopee) được đánh dấu "Đã đăng" ở Theo shop, ghi chú "Đăng từ máy khác cùng tài khoản".
- Gói Thường: máy chủ chia cho mỗi khách một bộ tên và 9 ảnh khác nhau trong kho, để các shop gói Thường không đăng trùng hệt nhau.
- Khi tải ảnh kho, app gửi kèm mã shop sắp đăng; máy chủ chỉ đưa ảnh cho shop được đăng. **Xem thử ảnh** sản phẩm kho dùng mã một shop đã đăng trên máy này, nên máy mới cần đăng 1 lượt trước khi xem thử (khi người bán bật bắt buộc).
- **Kho có sản phẩm mới** (từ 0.22.0): người bán thêm, sửa sản phẩm kho thì trong vòng 30 phút (hoặc khi mở app) hiện dải "Kho có N sản phẩm mới" với nút **Đồng bộ ngay** và **Để sau**. App không tự đồng bộ; bấm Để sau thì dải ẩn tới khi kho đổi tiếp.
- **Thông báo của người bán** hiện thành dải trên cùng cửa sổ (bảo trì, sản phẩm mới...). Bấm **Đã đọc** thì ẩn trên máy này.
- **Tự gia hạn bằng chuyển khoản**: người bán bật ở trang quản trị thì hộp thoại **Tài khoản** hiện ngân hàng, số tài khoản, nội dung (ví dụ `GH15`) và bảng giá. Chuyển đúng số tiền và nội dung là được cộng tháng ngay, bấm **Kiểm tra lại** để thấy hạn mới. Tài khoản đã hết hạn thì trang đăng nhập ghi sẵn cách chuyển khoản.
- Chế độ nội bộ (không có `API_URL`) không dùng phần này.

### Bảo vệ kết nối tới máy chủ (từ 0.20.0)

- Mỗi máy tự tạo một **khóa riêng** và ký từng lượt gọi máy chủ. Lấy được phiên đăng nhập hoặc chép lại gói tin thì cũng không gọi được từ máy khác.
- Khóa được mã hóa theo tài khoản Windows, không gửi đi đâu. Chép thư mục `data` sang máy khác hoặc cài lại Windows thì khách đăng nhập lại.
- Giờ máy tính bị sai thì app tự tính theo giờ máy chủ.
- Lên bản này, khách đang đăng nhập phải đăng nhập lại một lần. Máy chủ và app phải cùng lên: app cũ hơn 0.20.0 được máy chủ mới yêu cầu cập nhật.
- Chế độ nội bộ (không có `API_URL`) không dùng phần này.

## Tính năng bản 1

- Thêm / sửa / xóa profile: tên shop, nhóm, nhân viên phụ trách, proxy, trang mở đầu (mặc định Kênh Người Bán), ghi chú.
- Proxy nhận các dạng: `host:port`, `host:port:user:pass`, `user:pass@host:port`, `http://...`, `socks5://...`.
- **Kiểm tra proxy** (nhiều proxy cùng lúc): sống/chết, IP thoát ra, quốc gia, độ trễ.
- **Cảnh báo trùng**: tô cam các profile dùng chung proxy hoặc có cùng IP thoát ra.
- **Mở trình duyệt** cho một hoặc nhiều profile (giãn cách vài giây giữa các lần mở). Có tùy chọn kiểm tra proxy trước khi mở: proxy chết thì không mở, tránh lộ IP thật.
- Không cho mở cùng một profile hai lần, không cho chạy hai cửa sổ app trên cùng dữ liệu.
- Lọc theo nhóm, nhân viên, trạng thái (đang mở, proxy lỗi, trùng proxy/IP, chưa có proxy...), tìm kiếm nhanh.
- Menu **Dữ liệu**: **Nhập/Xuất CSV** (mở được bằng Excel), file CSV mẫu, **Sao lưu** database + thư mục profile ra `.zip` (bỏ qua cache cho nhẹ).
- Mật khẩu proxy được mã hóa bằng Windows DPAPI.

## Đăng sản phẩm tự động (từ 0.2.0)

### 1. Chuẩn bị file Excel (.xlsx)

Dòng 1 là tiêu đề, mỗi dòng sau là một sản phẩm. Trang Sản phẩm → **Công cụ → Lưu file Excel mẫu** tạo sẵn file mẫu.

| Cột | Nội dung | Ví dụ |
|---|---|---|
| 1 | Tên sản phẩm | Trà thảo mộc ABC hộp 30 gói x 3g |
| 2 | Mô tả sản phẩm | ... |
| 3 | Thành phần | Hoa cúc, cỏ ngọt |
| 4 | Quy cách hộp | 30 gói x 3 gam |
| 5 | Thư mục ảnh sản phẩm (cần ≥ 8 ảnh) | `D:\Anh san pham\Tra ABC\Anh khac` (gõ đường dẫn hoặc gắn link) |
| 6 | Trọng lượng 1 hộp | 100 gam, 100g, 0,5 kg |
| 7 | Kích thước hộp rộng x dài x cao | 10 x 15 x 5 (cm; viết thêm `mm` nếu đo bằng mm) |
| 8, 9, 10 | *(không bắt buộc)* Giá, Kho hàng, SKU | 125000, 50, TRA-ABC |
| 11 | **Thư mục ảnh đại diện** | `D:\Anh san pham\Tra ABC\Anh dai dien` |
| 19 | **Dòng sản phẩm**: Trà / Cà phê / Ngũ cốc / Khác (file mẫu có danh sách chọn; gõ không dấu cũng được, để trống thì app đoán theo tên) | Trà |
| 21 | **Ngành hàng** trên Shopee (từ 0.13.0, không bắt buộc): các cấp cách nhau bằng `>`, chép đúng như Shopee hiển thị. Để trống: đăng xong lần đầu app tự nhớ | Thực phẩm và đồ uống > Đồ uống > Trà |

- Mô tả đăng lên Shopee = cột 2 + "Thành phần: ..." + "Quy cách: ...". Tối đa 3.000 ký tự.
- Ảnh (từ 0.6.0): mỗi lần đăng lên mỗi shop dùng **đủ 9 ảnh**, chọn ngẫu nhiên lại cho từng shop:
  - Ảnh 1 (ảnh đại diện): 1 ảnh ngẫu nhiên trong **thư mục ảnh đại diện** (cột 11).
  - Ảnh 2–9: 8 ảnh ngẫu nhiên, không trùng nhau, trong **thư mục ảnh sản phẩm** (cột 5).
  - Mỗi ảnh được **cắt vuông 1:1** (giữ phần giữa), **gắn khung của shop** và lưu JPG **≤ 2 MB**.
  - Có thể dùng chung một thư mục cho cả hai, khi đó thư mục cần ≥ 9 ảnh.
  - Sau khi tải lên, app đọc bộ đếm "(n/9)" của Shopee. Chưa đủ 9 ảnh thì bước "Tải 9 ảnh" báo **Lỗi** và app không tự bấm Lưu.
- Có thể đặt tiêu đề cột "Giá", "Kho", "SKU", "Thư mục ảnh đại diện" ở bất kỳ cột nào sau cột 7 thay cho thứ tự cố định.

### Khung ảnh cho từng shop

Trang Profile / Shop → **Sửa** shop → **Khung ảnh sản phẩm** → **Chọn khung...** (file PNG nền trong suốt, nên vuông, từ 1000x1000). App chép khung vào `data/frames` và hiện ảnh xem thử; báo nếu khung không có vùng trong suốt (sẽ che kín ảnh) hoặc không vuông (sẽ bị kéo giãn). Shop không có khung thì ảnh chỉ được cắt 1:1 và nén.

Trang Sản phẩm → chọn sản phẩm → **Xem thử ảnh**: xem trước 9 ảnh sẽ đăng với khung của từng shop, bấm "Chọn ngẫu nhiên lại" để xem lần chọn khác. Ảnh thật của mỗi lượt đăng được lưu trong `data/post_images/luot<ID>` (xóa cùng khi "Xóa lịch sử đã xong").
- Thiếu giá/kho trong Excel thì dùng giá/kho mặc định khi bấm Đăng, hoặc tự nhập trên Shopee.

### 2. Nhập và kiểm tra

Tab **Sản phẩm** → **Nhập Excel**. Cột "Kiểm tra" báo lỗi từng sản phẩm (thiếu ảnh, không đọc được trọng lượng, tên quá 120 ký tự...). Di chuột vào để xem chi tiết, nhấp đúp để sửa.

### Cửa sổ Thêm / Sửa sản phẩm (từ 0.9.2)

Cửa sổ chia thành **5 mục** ở cột trái, bấm để chuyển (hoặc **Tiếp theo / Quay lại**, **Alt+1…5**, **Ctrl+PgUp/PgDn**; **Ctrl+S** để lưu):

| Mục | Gồm |
|---|---|
| Thông tin cơ bản | Tên (đếm ký tự /120), **Dòng sản phẩm** (tích chọn 1: Trà / Cà phê / Ngũ cốc / Khác), Mô tả (đếm cả Thành phần + Quy cách /3.000), Thành phần, Quy cách hộp |
| Hình ảnh | Thư mục ảnh đại diện và thư mục ảnh sản phẩm, có **ảnh thu nhỏ**, số ảnh, nút mở thư mục, nút **Xem thử 9 ảnh với khung của shop** |
| Vận chuyển | Trọng lượng, kích thước hộp gồm **3 ô riêng Rộng – Dài – Cao** và ô **Đơn vị** (cm/mm, từ 0.11.1). Dòng dưới ô cho biết app hiểu thế nào (vd "0,5 kg" → 500 g; 100 × 150 × 50 mm → Rộng 10 × Dài 15 × Cao 5 cm). Dán cả chuỗi "10 x 15 x 5" vào một ô thì app tự tách ra 3 ô; thiếu ô hoặc gõ chữ thì báo lưu ý |
| Giá & kho hàng | Giá, kho, SKU (gõ chữ vào ô Giá/Kho sẽ báo lỗi) |
| Thông tin chi tiết | **Ngành hàng trên Shopee** (từ 0.13.0, gõ vài chữ để chọn lại ngành hàng đã dùng ở sản phẩm khác), Thương hiệu, Xuất xứ (gõ vài chữ để chọn nhanh), Hạn sử dụng ("1 năm" → 12 tháng), Tên/Địa chỉ tổ chức chịu trách nhiệm sản xuất, đếm ký tự /80 |

- **Dòng sản phẩm** (từ 0.10.1): sản phẩm mới được app tự chọn theo tên đang gõ ("Cà phê rang xay..." → Cà phê), bấm chọn tay thì app thôi tự đổi. Sản phẩm có từ bản cũ được đoán theo tên một lần khi mở app; không đoán được thì là **Khác**. Trang Sản phẩm có cột **Dòng SP**, ô tìm kiếm tìm được theo dòng (vd gõ "cà phê").
- **Cảnh báo trùng tên** (từ 0.17.0): đang gõ tên mà danh sách đã có sản phẩm cùng tên thì báo vàng ngay dưới ô Tên. Bấm **Lưu sản phẩm** thì app hiện các sản phẩm trùng (ID, dòng, quy cách, SKU) và hỏi **Sửa tên** hay **Vẫn thêm**.
  - Không phân biệt hoa/thường, khoảng trắng thừa, kiểu gõ dấu. Khác dấu ("Tra hoa cuc" và "Trà hoa cúc") hoặc dài hơn vài chữ thì không tính là trùng.
  - Tên có mẫu `{a|b}`: báo khi hai sản phẩm có thể ra cùng một cách viết (so tối đa 300 cách viết mỗi tên).
  - Sửa sản phẩm cũ: chỉ hỏi khi bạn đổi sang tên đã có.
  - **Nhập Excel**: liệt kê tên các sản phẩm trùng, gồm cả dòng trùng nhau trong cùng file; tích "Bỏ qua các sản phẩm trùng tên" để chỉ nhập sản phẩm chưa có.
- Mỗi mục có **huy hiệu**: số thứ tự (chưa xem), **✓** (đủ), **n lưu ý** (vàng, vẫn đăng được), **n lỗi** (đỏ, phải sửa mới đăng được). Lỗi hiện ngay dưới đúng ô.
- Sản phẩm mới: lỗi chỉ tô đỏ sau khi bạn đã gõ vào ô hoặc đã chuyển sang mục khác, nên form trống không đỏ cả trang.
- Sửa sản phẩm đang lỗi (vd nhấp đúp từ cột "Kiểm tra"): cửa sổ mở thẳng tới mục có lỗi đầu tiên.
- Chân cửa sổ luôn báo tổng: "Sẵn sàng đăng" hoặc "Còn n mục cần hoàn thành". Bấm Lưu khi còn lỗi: chọn **Vẫn lưu** hoặc **Sửa tiếp** (đưa về mục lỗi).

### 3. Đăng

Chọn sản phẩm → **Đăng lên shop...** → tích các shop → **Bắt đầu đăng**. Với mỗi shop, app:

0. **Kiểm tra trùng tên trên shop** (từ 0.11.0, tích "Kiểm tra trùng tên trên shop trước khi đăng" trong cửa sổ Đăng, mặc định bật): mở trang **Sản phẩm của tôi** của shop, gõ tên sản phẩm vào ô tìm kiếm, đọc kết quả.
   - Shop **đã có** sản phẩm đúng tên đó (không phân biệt hoa/thường, khoảng trắng thừa): **không đăng**, lượt đăng ghi **Đã có trên shop**, nhật ký ghi **Có sẵn**.
   - **Chưa có**: đăng tiếp như bình thường.
   - **Không chắc** (không thấy ô tìm kiếm, Shopee không trả kết quả): **không đăng**, báo lỗi ở bước đầu trong Theo dõi đăng, lưu ảnh chụp + file `data/diagnostics/kiem_tra_shop_....json` để chỉnh lại. Cấu hình ở mục `product_list` trong `data/shopee_form.json` (địa chỉ trang, chữ gợi ý ô tìm kiếm, chữ "Không tìm thấy"...).
   - Sản phẩm đã ghi nhận có trên shop (đã đăng hoặc có sẵn) thì bỏ qua luôn, không mở trình duyệt (ô "Bỏ qua sản phẩm đã ghi nhận có trên shop đó").
1. Tự mở profile (nếu chưa mở; vẫn kiểm tra proxy trước như bình thường).
2. Mở trang Thêm sản phẩm. **Bước 1 của Shopee**: tải ảnh (Shopee tự lấy ảnh đầu làm **Ảnh bìa**; nếu ảnh bìa còn trống app tải ảnh đầu vào), điền tên.
3. Chờ ảnh tải xong rồi tự bấm **Tiếp theo**.
4. **Bước 2**: **Ngành hàng** (từ 0.13.0): sản phẩm đã có ngành hàng thì app tự chọn (xem mục *Tự chọn Ngành hàng* bên dưới); chưa có thì Shopee tự gợi ý theo tên (app ghi lại để bạn kiểm tra). App điền mô tả, giá, kho, cân nặng, 3 ô kích thước, SKU. Nếu Shopee không gợi ý, app chờ bạn chọn ngành hàng rồi điền tiếp. **Video sản phẩm** (không bắt buộc): chọn **Thư mục video** ở mục Hình ảnh của cửa sổ Thêm/Sửa sản phẩm (hoặc cột 20 "Thư mục video" trong Excel). Mỗi lượt đăng lên mỗi shop app lấy **ngẫu nhiên 1 video** hợp lệ trong thư mục (MP4, tối đa 30MB, dài 10-60 giây - video không đạt thì bỏ qua và báo trong cửa sổ sản phẩm), tải vào ô Video sản phẩm và chờ tải xong. Shopee báo lỗi hoặc quá 5 phút chưa xong thì app cảnh báo và không tự bấm Lưu.
5. App điền phần **Thông tin chi tiết** theo từng sản phẩm: **Thương hiệu, Xuất xứ, Hạn sử dụng, Tên tổ chức chịu trách nhiệm sản xuất, Địa chỉ tổ chức chịu trách nhiệm sản xuất**. Nhập 5 mục này trong cửa sổ Thêm/Sửa sản phẩm hoặc ở cột 12-16 của file Excel (hoặc đặt đúng tiêu đề cột). Cách chọn: bấm nút gợi ý của Shopee nếu có, không thì mở danh sách, gõ tìm và chọn đúng tên (gõ thiếu dấu vẫn được); chưa có trong danh sách (như **Tên/Địa chỉ tổ chức chịu trách nhiệm sản xuất**, Shopee chưa có sẵn giá trị) thì bấm "+ Thêm thuộc tính mới", gõ giá trị lấy từ phần mềm vào ô "Nhập vào" bằng phím (Shopee chỉ bật nút ✓ khi có phím gõ) rồi bấm ✓ (tối đa 80 ký tự). Riêng **Thương hiệu** phải có sẵn trong danh sách của Shopee; sản phẩm chưa nhập thương hiệu thì dùng ô "Thương hiệu chung" trong cửa sổ Đăng sản phẩm (mặc định Trà Mộc Tâm). Hạn sử dụng gõ "12" hoặc "1 năm" app tự đổi thành "12 tháng". Ô nào không chọn được thì app cảnh báo kèm ảnh chụp và không tự bấm Lưu.
6. **Chứng từ sản phẩm** (nếu ngành hàng có mục này): app bấm "Thêm Chứng từ", trong popup "Chỉnh sửa Chứng từ Sản phẩm" điền **Số chứng từ**, tải **Tài liệu Giấy phép** (tối đa 3 tệp .jpg/.png/.pdf) và **chờ thanh loading màu xanh dưới từng tệp biến mất** (bộ đếm "Tải tệp lên (n/3)" tăng ngay khi chọn tệp nên không dùng để biết đã tải xong), chọn **Có hiệu lực vĩnh viễn**, rồi chỉ bấm **Xác nhận** khi cả 3 đã xong. Nhập số chứng từ và chọn tệp ở mục "Chứng từ sản phẩm" trong cửa sổ Thêm/Sửa sản phẩm, hoặc cột 17-18 của Excel ("Số chứng từ", "Tài liệu chứng từ": các tệp cách nhau bằng dấu ; hoặc 1 thư mục). Thiếu số hoặc tệp thì app không mở popup; popup chưa đủ thì app không bấm Xác nhận mà để nguyên cho bạn làm tiếp, kèm cảnh báo.
7. App liệt kê các **thuộc tính bắt buộc** còn trống (Thương hiệu, Xuất xứ, Hạn sử dụng...). Bạn điền rồi bấm **Lưu & Hiển thị**. Nếu bật "Tự bấm nút Lưu", app chỉ tự bấm khi mọi bước đều xong và không còn thuộc tính bắt buộc trống.
8. Trang rời khỏi form thì ghi nhận **Đã lưu**. App nhớ sản phẩm nào đã đăng lên shop nào để không đăng lặp. (Nếu bạn bấm **Hủy** trên Shopee, trang cũng rời form: hãy kiểm tra lại trong danh sách sản phẩm.)

### Báo qua Telegram (từ 0.16.0)

App gửi tin nhắn Telegram để bạn biết tình hình khi không ngồi máy. Cài trong **Cài đặt → thẻ Telegram**:

1. Trên Telegram, nhắn cho **@BotFather**, gõ `/newbot`, đặt tên cho bot. BotFather gửi lại một dãy **token** (dạng `123456789:AAH...`): chép vào ô **Bot token** (bấm "Hiện" để xem lại).
2. Mở bot vừa tạo, bấm **Start**. Muốn báo vào nhóm: thêm bot vào nhóm rồi nhắn 1 tin bất kỳ trong nhóm.
3. Bấm **Lấy Chat ID** (bot nhận tin từ nhiều nơi thì app hỏi chọn), rồi **Gửi thử**. Thấy tin "Kết nối Telegram thành công" là xong, tích **Bật báo qua Telegram** và bấm **Lưu**.

Báo khi (tích chọn):

| Sự kiện | Nội dung |
|---|---|
| Đợt đăng xong | Mọi lượt của một lần bấm Bắt đầu đăng (kể cả đăng theo nhịp kéo dài nhiều ngày) đã xong: số lượt đã lưu, có sẵn, lỗi, danh sách lượt lỗi. Cả đợt bị hủy thì không báo |
| Lượt lỗi / chờ chọn ngành hàng / cần kiểm tra | Gộp lại, **mỗi phút tối đa 1 tin**. Lượt "Đã điền - chờ bấm Lưu" chỉ báo khi có bước cần kiểm tra |
| Kiểm tra sức khỏe shop | Sau khi bấm Kiểm tra trên Shopee, nếu có shop Có vấn đề / Cần xem (kèm lý do) |
| Tóm tắt mỗi ngày lúc ... | Mỗi ngày 1 tin: số sản phẩm đã lưu / lỗi theo shop, số lượt chờ đến giờ, shop có vấn đề. Mặc định tắt |

- Mỗi tin có tên máy tính, tiện khi chạy app trên nhiều máy.
- **Bot token được mã hóa** trước khi lưu (như mật khẩu proxy): chép thư mục `data` sang máy khác thì phải nhập lại token.
- Mạng chặn Telegram: điền **Proxy gửi tin** (HTTP hoặc SOCKS5, cách viết như proxy của shop). Gửi lỗi thì app báo một lần ở thanh trạng thái, lỗi gần nhất hiện trong thẻ Telegram.
- App phải đang mở thì mới gửi được tin.

### Sức khỏe shop (từ 0.15.0)

Trang **Sức khỏe shop** ở thanh bên: mỗi shop một dòng, xếp **Có vấn đề** (đỏ) → **Cần xem** (vàng) → **Tốt** (xanh), shop có vấn đề lên đầu. Số shop có vấn đề hiện trên thanh bên. Chọn một shop để xem lý do ở dưới bảng.

| Cột | Lấy từ đâu |
|---|---|
| Proxy | Lần kiểm tra proxy gần nhất (nút **Kiểm tra proxy**) |
| Đăng nhập | Dấu hiệu mới nhất: lần kiểm tra trên Shopee, lượt đăng bị chuyển sang trang đăng nhập, hoặc lượt đăng thành công |
| Đang bán, Vi phạm, Chờ duyệt | Số trên các thẻ của trang **Sản phẩm của tôi** (vd "Vi phạm (2)") |
| Sao Quả Tạ | Trang **Sức khỏe tài khoản** của shop |
| Đăng 24 giờ (lưu / lỗi), Chờ đến giờ | Lịch sử lượt đăng trong app |

**Kiểm tra trên Shopee**: chọn shop (không chọn = tất cả) rồi bấm. App mở trình duyệt từng shop (**tối đa 2 shop cùng lúc**, không hiện hộp thoại), mở tab mới đọc 2 trang trên rồi đóng tab. Shop do app tự mở để kiểm tra thì đóng lại sau khi xong (bỏ tích "Đóng trình duyệt sau khi kiểm tra" nếu muốn giữ); shop bạn đang mở hoặc đang có lượt đăng thì giữ nguyên. Shop chưa có proxy: app hỏi một lần có mở bằng IP thật không. Nút **Dừng** bỏ các shop chưa tới lượt.

Cách đánh giá:
- **Có vấn đề**: proxy lỗi, shop đã bị đăng xuất, có sản phẩm vi phạm, từ 3 điểm Sao Quả Tạ.
- **Cần xem**: chưa có proxy / chưa kiểm tra proxy, proxy hoặc IP trùng shop khác, 1–2 điểm Sao Quả Tạ, từ 3 lượt đăng lỗi trong 24 giờ (nhiều hơn lượt lưu), không đọc được số sản phẩm vi phạm.
- Ghi chú thêm (không tính là vấn đề): chưa kiểm tra trên Shopee, kết quả cũ hơn 3 ngày, sản phẩm đang chờ duyệt.

Các nút khác: **Mở trang Vi phạm** (mở trang sản phẩm vi phạm trong trình duyệt của shop đang chọn), **Xem ảnh chụp** (khi lần kiểm tra không đọc được).

> Phần đọc trang Shopee được kiểm thử trên trang mô phỏng. Không đọc được số trên các thẻ hay Điểm Sao Quả Tạ thì app ghi "?" và lưu ảnh chụp + chữ trên trang vào `data/diagnostics/suc_khoe_shop...` (.png, .json). Gửi các file đó để chỉnh. Nhãn và địa chỉ trang nằm ở mục `health` trong `data/shopee_form.json` (vd thêm nhãn thẻ vào `tabs.violation`).

Từ bản này, lượt đăng theo lịch và kiểm tra sức khỏe tự mở trình duyệt mà lỗi thì chỉ báo ở thanh trạng thái, không hiện hộp thoại chặn màn hình.

### Nội dung khác nhau cho từng shop (từ 0.14.0)

Đăng cùng một tên, mô tả y hệt lên nhiều shop dễ bị Shopee coi là đăng trùng. Từ 0.14.0:

- **Mẫu `{a|b}`** trong Tên, Mô tả, Thành phần, Quy cách (cửa sổ Sửa sản phẩm hoặc file Excel). Mỗi shop app chọn một cách viết. Ví dụ tên `{Trà|Trà thảo mộc} Mộc Tâm {hộp 30 gói|30 túi lọc}` cho 4 cách viết: "Trà Mộc Tâm hộp 30 gói", "Trà thảo mộc Mộc Tâm 30 túi lọc"... Lồng nhau được: `{hộp 30 gói|{30|ba mươi} túi lọc}`. Ngoặc nhọn không có dấu `|` thì giữ nguyên chữ.
  - Cùng sản phẩm, cùng shop thì **luôn ra cùng một cách viết** (đăng lại, kiểm tra trùng tên trên shop vẫn đúng). Shop khác ra cách viết khác.
  - Cửa sổ Sửa sản phẩm báo ngay dưới ô: "🔀 8 cách viết, dài 30–43 ký tự. Ví dụ: ... · Ví dụ khác". Độ dài kiểm tra theo **mọi** cách viết: cách viết dài nhất quá 120 ký tự (tên) / 3.000 ký tự (mô tả) thì báo lỗi; thiếu dấu `}` cũng báo lỗi.
  - Theo dõi đăng và Theo shop ghi đúng tên đã đăng lên từng shop.
- **Đảo thứ tự dòng gạch đầu dòng** trong mô tả: cụm từ 3 dòng liền nhau trở lên bắt đầu bằng `-`, `+`, `•`, `✓`, `✔`, `🌿`... Danh sách đánh số `1. 2. 3.` giữ nguyên thứ tự.
- **Giá chênh ngẫu nhiên** ±x% (mặc định tắt), làm tròn tới 100đ / 500đ / 1.000đ / 5.000đ. Cũng cố định theo sản phẩm + shop.
- Chỉnh trong cửa sổ Đăng, thẻ **Nội dung theo shop**; nút **Xem trước nội dung từng shop...** hiện bảng shop - tên - giá và mô tả của từng shop, báo số lượt còn trùng tên. Tắt "Dùng mẫu {a|b}" thì mọi shop dùng cách viết đầu tiên.
- Ảnh vẫn chọn ngẫu nhiên riêng cho từng shop như trước.

### Tự chọn Ngành hàng (từ 0.13.0)

Mỗi sản phẩm lưu một **Ngành hàng** (vd `Thực phẩm và đồ uống > Đồ uống > Trà`). Nhập ở cửa sổ Sửa sản phẩm → mục **Thông tin chi tiết**, hoặc cột 21 "Ngành hàng" trong Excel. Nhưng thường **không cần nhập**:

- **App tự nhớ**: sản phẩm chưa có ngành hàng, khi Shopee nhận sản phẩm (trang rời form) app lưu lại ngành hàng lúc bấm Lưu (Shopee gợi ý hoặc bạn chọn). Các lần đăng sau, lên các shop khác, app tự chọn ngành hàng đó. Bước Ngành hàng trong Theo dõi đăng ghi "App đã nhớ ngành hàng này cho sản phẩm".
- Cách chọn: sang bước 2, nếu ô Ngành hàng đã đúng thì thôi; sai hoặc trống thì app bấm vào ô, trong bảng chọn bấm lần lượt từng cấp rồi bấm **Xác nhận**. Chỉ ghi tên cấp cuối (vd `Trà`) thì app gõ tên đó vào ô tìm kiếm của bảng chọn và chọn kết quả khớp. Không phân biệt hoa/thường, có dấu hay không.
- Không chọn được (tên không có trong bảng chọn, Shopee đổi giao diện): app bấm Hủy, để nguyên ngành hàng Shopee đang gợi ý, báo **⚠ Cần kiểm tra** kèm ảnh chụp và **không tự bấm Lưu**. App lưu bảng chọn vào `data/diagnostics/nganh_hang_luot<ID>_....html` để chỉnh lại. Cấu hình ở mục `category` trong `data/shopee_form.json` (tên nút Xác nhận/Hủy, chữ tiêu đề bảng chọn, thời gian chờ).
- Lưu với ngành hàng khác ngành hàng đã lưu trong sản phẩm (bạn đổi tay trong tab): app **không ghi đè**, chỉ báo ⚠ để bạn xem cái nào đúng.
- Mẹo: đăng 1 sản phẩm mới lên 1 shop trước, kiểm tra ngành hàng rồi Lưu. Từ đó các shop còn lại tự chọn đúng. Khi bật **Đăng theo nhịp**, mỗi shop đăng các sản phẩm theo thứ tự ngẫu nhiên nên phần lớn lượt sau đã có ngành hàng được nhớ từ shop trước.

> Phần chọn ngành hàng được kiểm thử trên trang mô phỏng. Lần đầu chạy trên Shopee thật, hãy xem bước Ngành hàng trong Theo dõi đăng. Nếu báo "Không tìm thấy..." hay "không thấy bảng chọn", gửi ảnh chụp + file `nganh_hang_luot...html` để chỉnh.

### Đăng theo nhịp (từ 0.13.0)

Trong cửa sổ **Đăng sản phẩm lên shop** (chia 4 tab: Chọn shop, Tùy chọn, Nhịp đăng, Nội dung theo shop), tab **Nhịp đăng** (mặc định bật):

| Ô | Ý nghĩa | Mặc định |
|---|---|---|
| Mỗi shop tối đa ... lượt / ngày | Đủ số lượt trong ngày thì lượt còn lại dời sang ngày sau. 0 = không giới hạn | 10 |
| Nghỉ giữa 2 lượt (cùng shop) từ ... đến ... phút | Mỗi lần nghỉ một khoảng ngẫu nhiên trong đó | 3 - 8 phút |
| Chỉ chạy trong khung giờ | Ngoài khung giờ thì chờ tới đầu khung giờ hôm sau (lệch ngẫu nhiên vài phút) | 08:00 - 22:00 |

- Dòng tím phía trên nút Bắt đầu đăng báo trước lịch: "Dự kiến 60 lượt: hôm nay 20 lượt, ngày mai 20 lượt, 21/12 20 lượt".
- Bấm **Bắt đầu đăng**: các lượt hiện **Chờ đến giờ** (màu tím) trong Theo dõi đăng, cột Ghi chú có giờ dự kiến. Các shop chạy song song, nhưng trên **mỗi shop** các lượt cách nhau bằng thời gian nghỉ. Mỗi shop đăng các sản phẩm theo **thứ tự ngẫu nhiên** khác nhau.
- Hạn mức tính cả các lượt đã chạy trước đó trong ngày (kể cả lượt đăng không theo nhịp). Lượt thấy shop có sẵn sản phẩm (không đăng) thì không tính. "Xóa lịch sử đã xong" không làm mất số lượt đã chạy trong ngày.
- Tới giờ, app kiểm tra lại khung giờ, hạn mức và thời gian nghỉ rồi mới chạy. Ví dụ: tắt app qua đêm, sáng mở lại thấy nhiều lượt quá giờ, app không chạy dồn mà rải lại, mỗi shop 1 lượt rồi nghỉ, cột Ghi chú ghi "Dời tới ... (lý do)".
- **App phải đang mở** thì lượt mới chạy. Tắt app vẫn giữ các lượt Chờ đến giờ; mở lại là chạy tiếp. Tới giờ mà trình duyệt của shop đang đóng thì app tự mở, không hiện hộp thoại nào. Shop chưa có proxy chỉ được tự mở nếu bạn đồng ý khi bấm Bắt đầu đăng.
- Theo dõi đăng: **Chạy ngay** chạy luôn các lượt Chờ đến giờ đang chọn (bỏ qua nhịp); **Hủy lượt đăng** hủy cả lượt chưa tới giờ. Tạo lại lượt cho cặp sản phẩm - shop đang có trong lịch chờ thì app bỏ qua, không tạo trùng.
- Tắt khung Đăng theo nhịp: chạy ngay tất cả như các bản trước.

### Tình trạng theo shop và nhật ký đăng (từ 0.11.0)

Trang Sản phẩm → **Theo shop**: bảng sản phẩm × shop.

| Ô | Ý nghĩa |
|---|---|
| ✔ Đã đăng | App đăng và Shopee đã nhận |
| ● Có sẵn | Kiểm tra trùng tên thấy shop đã có sản phẩm cùng tên, app không đăng |
| Chưa đăng | Chưa có trên shop |

- Chọn **1 shop** + tích **Chỉ hiện sản phẩm chưa đăng** để xem shop đó còn thiếu sản phẩm nào; bấm **Đăng sản phẩm chưa đăng lên shop này...** để mở cửa sổ Đăng với đúng các sản phẩm đó và shop đó.
- **Bỏ đánh dấu**: chọn ô rồi bấm, coi như chưa đăng (vd đã xóa sản phẩm trên Shopee, muốn đăng lại).
- **Xuất Excel**: 2 trang, "Theo shop" (bảng trên) và "Nhật ký" (thời gian, shop, sản phẩm, trạng thái).
- **Nhật ký** lưu trong database và file `data/nhat_ky_dang.csv` (mở bằng Excel; mỗi lần đăng xong / thấy có sẵn / bỏ đánh dấu ghi 1 dòng). Nhật ký **không mất** khi bấm "Xóa lịch sử đã xong" ở Theo dõi đăng. Các lượt "Đã lưu" của bản cũ được chép sang nhật ký khi mở bản mới.
- Cột **Đã đăng** ở trang Sản phẩm = số shop đã có sản phẩm đó; di chuột vào để xem tên các shop.

### Màn hình Theo dõi đăng (từ 0.4.0)

Tab **Theo dõi đăng** cho thấy mọi lượt đăng và **từng bước** của mỗi lượt: kiểm tra trùng tên trên shop, mở trang, đăng nhập, tìm form, tải ảnh, tên, bấm Tiếp theo, mô tả, ngành hàng, thuộc tính bắt buộc, giá, kho, cân nặng, kích thước, SKU, lưu.

| Biểu tượng | Ý nghĩa |
|---|---|
| ✔ Xong | App làm xong bước này |
| 👉 Chờ bạn | Bạn cần làm trong tab Shopee (chọn ngành hàng, bấm Lưu) |
| ⚠ Cần kiểm tra | App đã điền nhưng không chắc đúng ô: có nhiều ô khớp nhãn, hoặc ô kích thước không ghi rõ Rộng/Dài/Cao |
| ✖ Lỗi | Không tìm thấy ô, Shopee không nhận giá trị, chưa đăng nhập, tab bị đóng... |

- Chọn một bước để xem chi tiết, **cách xử lý** và **ảnh chụp tab Shopee**: ô app đã điền có viền **đỏ**, các ô khác cũng khớp có viền **cam**.
- Khung bên phải có hai tab: **Chi tiết bước** (lỗi, cách xử lý) và **Ảnh chụp** tab Shopee lúc đó.
- Cột "Cần xử lý" đếm số bước lỗi/cần kiểm tra. Mục "Theo dõi đăng" ở cột trái hiện số lượt cần bạn xem. Tích "Chỉ hiện lượt có lỗi / cần xử lý" để lọc.
- Khi bật "Tự bấm nút Lưu", app **không** tự bấm nếu lượt đó còn bước cần kiểm tra hoặc lỗi.
- **Xem tab** (hoặc nhấp đúp) để chuyển tới tab Shopee của lượt đó. **Đăng lại** tạo lượt mới sau khi bạn đã xử lý lỗi (vd đã đăng nhập).
- Ảnh chụp nằm trong `data/screenshots`, bị xóa cùng khi bấm "Xóa lịch sử đã xong".

> Shopee không cho đăng sản phẩm khi chưa chọn ngành hàng và thuộc tính bắt buộc, nên app cố ý để bước này cho người làm.
> Đăng cùng một nội dung y hệt lên nhiều shop dễ bị coi là đăng trùng. Nên chỉnh tên/mô tả/ảnh khác nhau giữa các shop.

### 4. Khi Shopee đổi giao diện

Từ 0.5.0 app tìm ô theo **mã ô cố định** Shopee gắn trong trang (`data-product-edit-field-unique-id`: `name`, `description`, `price`, `stock`, `weight`, `dimension.width/length/height`, `parentSku`, `images`, `promotionImages`, `category`). Không thấy mã ô thì app quay về tìm theo **chữ nhãn** ("Tên sản phẩm", "Giá", "Kho hàng"...). File cấu hình của bản cũ vẫn dùng được: ô `selector` để trống sẽ tự dùng mã ô mới. Nếu Shopee đổi giao diện:

- **Công cụ → File cấu hình form** mở `data/shopee_form.json` để sửa nhãn, đường dẫn trang, hoặc điền `selector` (CSS) cho từng ô. Lưu file là có hiệu lực ở lượt đăng sau, không cần build lại.
- **Công cụ → Chụp cấu trúc trang**: mở trang Thêm sản phẩm trong profile rồi bấm nút này. App lưu một file zip (ảnh chụp, HTML, danh sách ô nhập) trong `data/diagnostics`. Gửi file này cho người phát triển để chỉnh cấu hình. File có thể chứa thông tin shop, chỉ gửi cho người tin tưởng.

## Extension Chrome "Học thao tác đăng sản phẩm" (từ 0.3.0)

Extension ghi lại cách bạn **tự tay** đăng một sản phẩm trên Kênh Người Bán. App dùng bản ghi đó để biết chính xác ô nào là Tên, Giá, Kho, Cân nặng, Kích thước... trên giao diện Shopee hiện tại.

### Cài (một lần)

1. Lấy thư mục `chrome-extension`: có sẵn trong thư mục app (`dist\AppShoppe\chrome-extension`), hoặc tải `AppShoppe-extension.zip` ở trang Release rồi giải nén. Trong app: trang Sản phẩm → **Công cụ → Thư mục extension**.
2. Mở Chrome, vào `chrome://extensions`.
3. Bật **Chế độ dành cho nhà phát triển** (góc trên bên phải).
4. Bấm **Tải tiện ích đã giải nén** và chọn thư mục `chrome-extension`.

Có thể cài trong Chrome thường, hoặc trong cửa sổ Chrome của một profile do app mở (từ 0.3.0 app cho phép extension trong profile).

### Ghi thao tác

1. Mở trang **Thêm sản phẩm** trên Kênh Người Bán, đã đăng nhập.
2. Bấm biểu tượng extension → **Bắt đầu ghi**. Góc phải trang hiện bảng "App Shoppe đang ghi" (kéo thanh tiêu đề để di chuyển).
3. Đăng một sản phẩm bằng tay như bình thường. Mỗi lần bấm vào một ô, bảng nổi cho biết extension đoán ô đó là gì ("tự nhận"). Nếu sai hoặc chưa nhận ra, chọn lại ở **"Ô này là..."**. Cần gán đủ: Tên, Mô tả, Ảnh, Ngành hàng, Giá, Kho, Cân nặng, 3 ô Rộng/Dài/Cao, nút Lưu.
4. Bấm **Lưu** trên Shopee. Sau đó trên extension bấm **Dừng ghi** → **Xuất file cho App Shoppe** (file `ghi_thao_tac_shopee_....json`).
5. Trong app: trang Sản phẩm → **Công cụ → Học từ extension** → chọn file vừa xuất. App báo đã học được ô nào, còn thiếu ô nào. Cấu hình cũ được lưu trong `data/recordings`.

Extension chỉ chạy trên `banhang.shopee.vn`, không ghi gì ở trang đăng nhập/xác minh và không ghi mật khẩu. Bản ghi chỉ nằm trong Chrome của bạn cho tới khi bạn xuất file.

## Cài đặt và chạy (từ mã nguồn)

Yêu cầu: Windows 10/11, Python 3.11+, đã cài **Google Chrome** (hoặc dùng Microsoft Edge có sẵn).

```bat
python -m pip install -r requirements.txt
python run.py
```

Không cần chạy `playwright install` vì app dùng Chrome/Edge đã cài trên máy. Nếu không có Chrome, app tự thử Edge rồi Chromium.

## Đóng gói thành file .exe

```bat
build.bat
```

Kết quả: `dist\AppShoppe\AppShoppe.exe`. Chép cả thư mục `dist\AppShoppe` cho người dùng.

Trên GitHub, mỗi lần đẩy code lên `main` sẽ tự build và đính kèm file zip trong tab **Actions**. Đẩy tag dạng `v0.1.0` sẽ tạo **Release** kèm file `AppShoppe-windows.zip`:

```bat
git tag v0.1.0
git push origin v0.1.0
```

## Dữ liệu nằm ở đâu

Tất cả nằm trong thư mục `data` cạnh file chạy:

| Đường dẫn | Nội dung |
|---|---|
| `data/app.db` | danh sách profile, proxy (mật khẩu đã mã hóa), cài đặt |
| `data/profiles/profile_0001/...` | dữ liệu trình duyệt của từng profile (cookie, đăng nhập) |
| `data/backups/` | file sao lưu |
| `data/shopee_form.json` | cấu hình cách điền form Shopee |
| `data/diagnostics/` | file "Chụp cấu trúc trang" |
| `data/app.log` | nhật ký lỗi |
| `data/nhat_ky_dang.csv` | nhật ký sản phẩm đã đăng / có sẵn trên từng shop |

Có thể đổi chỗ lưu bằng biến môi trường `APP_SHOPPE_DATA`.

**Chuyển sang máy khác:** mật khẩu proxy và cookie đăng nhập của Chrome đều được mã hóa theo tài khoản Windows. Vì vậy chép thư mục `data` sang máy khác sẽ mất mật khẩu proxy và phải đăng nhập Shopee lại. Cách làm đúng: **Dữ liệu → Xuất CSV (kèm mật khẩu)** ở máy cũ, rồi **Dữ liệu → Nhập CSV** ở máy mới.

## File CSV

Dòng đầu là tiêu đề. Chấp nhận dấu phẩy hoặc chấm phẩy, mã hóa UTF-8:

```
ten_shop,nhom,nhan_vien,proxy,trang_dau,ghi_chu
Shop Mỹ phẩm 01,Mỹ phẩm,Lan,1.2.3.4:8080:user:pass,https://banhang.shopee.vn/,
```

## Lưu ý về proxy

- Nên dùng **proxy tĩnh (IP cố định), mỗi tài khoản một proxy và gắn lâu dài**. Đổi IP liên tục dễ bị yêu cầu xác minh OTP.
- Chrome **không hỗ trợ SOCKS5 có mật khẩu**. Hãy dùng proxy HTTP có mật khẩu (nhà cung cấp thường có cả hai loại).
- Proxy chỉ tách được IP. Shopee còn liên kết các tài khoản qua số điện thoại, giấy tờ, tài khoản ngân hàng, địa chỉ và nội dung sản phẩm trùng nhau.

## Cấu trúc mã

```
app_shoppe/
  main.py           khởi động app, log, khóa chạy 1 cửa sổ, --selftest
  db.py             SQLite: profile, cài đặt, phát hiện trùng proxy/IP
  proxy.py          đọc chuỗi proxy, kiểm tra proxy
  browser.py        BrowserManager: mở/đóng trình duyệt bằng Playwright (luồng nền asyncio)
  secret.py         mã hóa mật khẩu (DPAPI)
  csv_io.py         nhập/xuất CSV
  config.py         địa chỉ máy chủ tài khoản (trống = chế độ nội bộ)
  remote_config.py  cài đặt người bán đặt từ trang quản trị: kiểm tra, áp vào máy, khóa mục bắt buộc
  account.py        tài khoản: gọi API, gói Thường / VIP, nhớ phiên, dùng tạm khi mất mạng
  post_sync.py      khai shop với máy chủ trước khi đăng, gửi kết quả lượt đăng, nhận lượt đăng của máy khác
  device_key.py     khóa riêng của máy, ký từng lượt gọi máy chủ
  library.py        Kho sản phẩm: đồng bộ, tải ảnh / video từ Google Drive (kho VIP: qua máy chủ, có chữ ký), bộ nhớ tạm
  learn.py          học cách điền form từ file ghi thao tác của extension
  products.py       đọc Excel sản phẩm, chuẩn hóa trọng lượng/kích thước/ngành hàng, kiểm tra
  pacing.py         đăng theo nhịp: xếp lịch theo hạn mức / ngày, nghỉ ngẫu nhiên, khung giờ
  variants.py       nội dung khác nhau cho từng shop: mẫu {a|b}, đảo dòng gạch đầu dòng, giá chênh
  health.py         sức khỏe shop: đọc thẻ sản phẩm / Sao Quả Tạ trên Shopee, đánh giá từng shop
  notify.py         báo qua Telegram: gửi tin, lấy Chat ID, mẫu tin nhắn
  shopee_poster.py  điền form Thêm sản phẩm trên Kênh Người Bán, chụp cấu trúc trang
  shop_check.py     trước khi đăng: tìm tên trong trang Sản phẩm của tôi của shop
  backup.py         sao lưu zip
  updater.py        nút Cập nhật: kiểm tra GitHub, tải, sao lưu, chép đè, khởi động lại
  shortcut.py       tạo lối tắt ngoài Desktop
  assets/           icon app (app.ico, app.png; vẽ lại bằng tools/make_icon.py)
  gui/theme.py      màu, stylesheet, bộ icon SVG, ô trạng thái dạng pill
  gui/widgets.py    thanh điều hướng trái, thanh công cụ, màn hình trống
  gui/update_dialog.py   hộp thoại Cập nhật, Giới thiệu
  gui/main_window.py, gui/dialogs.py   giao diện PySide6 (trang Profile)
  gui/products_tab.py, gui/product_dialogs.py, gui/history_tab.py, gui/posting.py   đăng sản phẩm
  gui/product_editor.py  cửa sổ Thêm/Sửa sản phẩm chia 5 mục, kiểm tra trực tiếp khi gõ
  gui/shop_status.py     cửa sổ Theo shop: sản phẩm đã/chưa đăng trên từng shop, xuất Excel
  gui/health_tab.py      trang Sức khỏe shop, kiểm tra hàng loạt trên Shopee
  gui/notifier.py        gửi tin Telegram theo sự kiện (đợt đăng xong, lỗi, sức khỏe, tóm tắt ngày)
  gui/login.py           trang đăng nhập, hộp thoại Tài khoản
  gui/notice_bar.py      dải thông báo của người bán trên cùng cửa sổ
  gui/library_dialogs.py cửa sổ xem sản phẩm từ kho
docs/API.md         tài liệu API cho máy chủ
tools/mock_api.py   máy chủ giả lập để chạy thử
chrome-extension/   extension Chrome ghi thao tác (Manifest V3)
tests/              pytest
```

Chạy test: `python -m pip install -r requirements-dev.txt` rồi `python -m pytest -q`.

## Dự kiến

- Bảng tổng hợp đơn hàng và tin nhắn.

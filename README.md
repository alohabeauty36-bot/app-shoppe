# App Shoppe – quản lý nhiều tài khoản Shopee bằng Chrome profile + proxy

**Bản 1 (0.1.0).** Mỗi tài khoản Shopee là một profile trình duyệt riêng (cookie, đăng nhập tách biệt), mỗi profile gán một proxy. Trình duyệt được mở bằng Playwright, nên các bản sau có thể thêm tự động điền form đăng sản phẩm.

## Tính năng bản 1

- Thêm / sửa / xóa profile: tên shop, nhóm, nhân viên phụ trách, proxy, trang mở đầu (mặc định Kênh Người Bán), ghi chú.
- Proxy nhận các dạng: `host:port`, `host:port:user:pass`, `user:pass@host:port`, `http://...`, `socks5://...`.
- **Kiểm tra proxy** (nhiều proxy cùng lúc): sống/chết, IP thoát ra, quốc gia, độ trễ.
- **Cảnh báo trùng**: tô cam các profile dùng chung proxy hoặc có cùng IP thoát ra.
- **Mở trình duyệt** cho một hoặc nhiều profile (giãn cách vài giây giữa các lần mở). Có tùy chọn kiểm tra proxy trước khi mở: proxy chết thì không mở, tránh lộ IP thật.
- Không cho mở cùng một profile hai lần, không cho chạy hai cửa sổ app trên cùng dữ liệu.
- Lọc theo nhóm, nhân viên, trạng thái (đang mở, proxy lỗi, trùng proxy/IP, chưa có proxy...), tìm kiếm nhanh.
- **Nhập/Xuất CSV** (mở được bằng Excel). Có file CSV mẫu.
- **Sao lưu** database + thư mục profile ra `.zip` (bỏ qua cache cho nhẹ).
- Mật khẩu proxy được mã hóa bằng Windows DPAPI.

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
| `data/app.log` | nhật ký lỗi |

Có thể đổi chỗ lưu bằng biến môi trường `APP_SHOPPE_DATA`.

**Chuyển sang máy khác:** mật khẩu proxy và cookie đăng nhập của Chrome đều được mã hóa theo tài khoản Windows. Vì vậy chép thư mục `data` sang máy khác sẽ mất mật khẩu proxy và phải đăng nhập Shopee lại. Cách làm đúng: **Xuất CSV (kèm mật khẩu)** ở máy cũ, rồi **Nhập CSV** ở máy mới.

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
  backup.py         sao lưu zip
  gui/main_window.py, gui/dialogs.py   giao diện PySide6
tests/              pytest
```

Chạy test: `python -m pip install -r requirements-dev.txt` rồi `python -m pytest -q`.

## Dự kiến

- Bản 2: kho sản phẩm gốc, soạn nội dung khác nhau cho từng shop, xuất file đăng hàng loạt.
- Bản 3: điền form đăng sản phẩm bán tự động (`BrowserManager.get_context()`), bảng tổng hợp đơn hàng và tin nhắn.

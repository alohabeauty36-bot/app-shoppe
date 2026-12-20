# Máy chủ App Shoppe

API tài khoản và kho sản phẩm theo [docs/API.md](../docs/API.md), kèm trang quản trị để tạo tài khoản khách, gia hạn, đưa sản phẩm lên kho.

- Laravel 13, PHP 8.3 trở lên (8.3, 8.4, 8.5).
- MySQL 5.7 trở lên hoặc MariaDB 10.3 trở lên.
- Không cần dòng lệnh, Redis hay Node trên hosting.

| Địa chỉ | Dùng để |
|---|---|
| `https://api.tenmien.vn/v1` | API cho app, điền vào `API_URL` trong `app_shoppe/config.py` |
| `https://api.tenmien.vn/quan-tri` | Trang quản trị |
| `https://api.tenmien.vn/cai-dat` | Cài lần đầu, chỉ mở khi `SETUP_KEY` trong `.env` có giá trị |

## Cài lên hosting (cPanel, DirectAdmin...)

Cần file `may-chu-app-shoppe.zip`: trên GitHub vào **Actions → Máy chủ API**, chọn lượt chạy mới nhất, tải ở mục **Artifacts**.

1. **Chọn PHP 8.3 trở lên** cho tên miền (cPanel: *Select PHP Version* hoặc *MultiPHP Manager*). Bật các phần mở rộng `pdo_mysql`, `mbstring`, `curl`, `fileinfo`, `openssl`, `xml`, `ctype`.
2. **Tạo database** trong mục MySQL: một database, một user, thêm user vào database với toàn bộ quyền. Ghi lại 3 thông tin: tên database, tên user, mật khẩu.
3. **Tải file zip lên** thư mục `api` nằm **cạnh** `public_html` (không nằm trong), rồi giải nén tại đó.
4. **Tạo tên miền con** `api.tenmien.vn`, phần *Document Root* trỏ vào `api/public`.
   Hosting không cho chọn thư mục thì giải nén thẳng vào thư mục của tên miền con. File `.htaccess` có sẵn lo phần còn lại.
5. **Bật SSL** cho `api.tenmien.vn` (Let's Encrypt hoặc AutoSSL). App từ chối địa chỉ http.
6. **Chép `.env.example` thành `.env`** rồi sửa: thông tin MySQL ở bước 2, và `SETUP_KEY` là một chuỗi bất kỳ từ 16 ký tự. File có dấu chấm ở đầu nên phải bật *Show Hidden Files* mới thấy.
7. **Mở `https://api.tenmien.vn/cai-dat`**, gõ mã cài đặt vừa đặt, tên và mật khẩu quản trị, bấm **Cài đặt**.
8. **Xóa trống dòng `SETUP_KEY=`** trong `.env`.

Xong thì vào `/quan-tri` để tạo tài khoản và sản phẩm.

### Khi gặp lỗi

| Thấy | Cách xử lý |
|---|---|
| Trang trắng hoặc lỗi 500 | Kiểm tra phiên bản PHP, quyền ghi của `storage` và `bootstrap/cache` (755). Chi tiết nằm trong `storage/logs` |
| Mở `/` được nhưng `/v1/me` báo 404 của hosting | Hosting chưa bật `mod_rewrite` hoặc không đọc `.htaccess`. Nhờ hosting bật |
| App luôn báo phiên hết hiệu lực ngay sau khi đăng nhập | Hosting bỏ header `Authorization`. Kiểm tra file `public/.htaccess` còn đủ |
| Quên mật khẩu quản trị | Điền lại `SETUP_KEY`, mở `/cai-dat`, gõ đúng tên cũ với mật khẩu mới, rồi xóa trống `SETUP_KEY` |

### Lên bản mới

Sao lưu database, giải nén zip mới đè lên (file zip không có `.env` nên cấu hình được giữ). Sau đó điền `SETUP_KEY`, mở `/cai-dat`, bỏ trống ô tên và mật khẩu, bấm **Cài đặt** để cập nhật bảng, rồi xóa trống `SETUP_KEY`.

## Đưa sản phẩm lên kho

1. **Đợt nội dung → Thêm đợt**, ví dụ mã `2026-12`.
2. **Kho sản phẩm → Thêm sản phẩm**. Mã sản phẩm không đổi được về sau.
3. Viết các bộ tên và mô tả cho đợt. Gói Thường nhận bộ 1, gói VIP nhận tất cả.
4. Thêm ảnh, video: lấy từ thư mục Google Drive hoặc dán link từng file.

Cột **Trạng thái** ghi **Đăng được** là đủ. Sản phẩm chưa có tên trong đợt đang dùng thì không gửi cho khách.

Mọi khách thấy cùng một kho.

### Lấy ảnh từ Google Drive

Mỗi sản phẩm một thư mục, bên trong có `anh-dai-dien`, `anh-san-pham`, `video`, chia sẻ **Bất kỳ ai có đường liên kết: Người xem**.

Tạo khóa một lần: vào [Google Cloud Console](https://console.cloud.google.com), tạo dự án, bật **Google Drive API**, vào **Credentials → Create credentials → API key**, giới hạn khóa chỉ dùng cho Google Drive API. Chép khóa vào `GOOGLE_API_KEY` trong `.env`.

Bấm **Đọc lại từ Google Drive** trong sản phẩm khi thêm, bớt ảnh. Muốn tự cập nhật mỗi giờ thì đặt Cron Job:

```
0 * * * * cd ~/api && php artisan kho:dong-bo >/dev/null 2>&1
```

Nếu lệnh `php` của hosting là bản cũ, hỏi hosting đường dẫn của PHP 8.3.

## API quản trị

Trang `/quan-tri` dùng các API này. Đăng nhập lấy token, gửi kèm `Authorization: Bearer <token>`, phiên dài 12 giờ. Token của app không dùng được ở đây và ngược lại. Lỗi trả về cùng dạng với docs/API.md, dữ liệu gửi sai thì mã 422 `INVALID_INPUT`.

| API (dưới `/v1/admin`) | Việc |
|---|---|
| `POST /login`, `POST /logout` | Đăng nhập, đăng xuất |
| `GET /accounts?q=&status=&page=` | Danh sách; `status`: `soon`, `expired`, `locked` |
| `POST /accounts` | Tạo: `username`, `password`, `plan`, `full_name`, `max_shops`, `max_devices`, `expires_at`, `note` |
| `GET`, `PATCH`, `DELETE /accounts/{id}` | Xem (kèm danh sách máy), sửa, xóa. Khóa: `{"locked": true}` |
| `POST /accounts/{id}/renew` | Gia hạn: `{"months": 3}` |
| `DELETE /accounts/{id}/devices/{máy}` | Xóa máy cũ |
| `GET`, `POST /batches`, `PATCH`, `DELETE /batches/{id}` | Đợt nội dung |
| `POST /batches/{id}/activate` | Chuyển mọi sản phẩm đã viết nội dung sang đợt này |
| `GET`, `POST /products`, `GET`, `PATCH`, `DELETE /products/{id}` | Sản phẩm |
| `PUT /products/{id}/contents/{đợt}` | Thay các bộ tên, mô tả: `{"contents": [{"name", "description"}]}` |
| `PUT /products/{id}/media` | Thay link dán tay: `{"covers": [], "images": [], "videos": []}` |
| `POST /products/{id}/drive` | Đọc lại thư mục Google Drive |
| `GET`, `PUT /settings` | Liên hệ, bản mới của app, phiên bản tối thiểu |

Hosting chặn `PUT`, `PATCH`, `DELETE` thì gửi `POST` kèm header `X-HTTP-Method-Override`.

Giới hạn của từng gói nằm trong `config/shoppe.php`.

## Dành cho người sửa code

```
composer install
cp .env.example .env            # điền MySQL
php artisan migrate
php artisan serve               # http://127.0.0.1:8000/v1
vendor/bin/phpunit              # cần database trống tên shoppe_test
```

Cho app nối vào máy chủ chạy trên máy: đặt `APP_SHOPPE_API=http://127.0.0.1:8000/v1` rồi chạy `run.py`.

- Thêm bảng hoặc cột: tạo file mới trong `database/migrations`, không sửa file cũ.
- `APP_KEY` không cần vì máy chủ không dùng cookie hay phiên của Laravel.
- Ngày giờ lưu theo giờ Việt Nam.

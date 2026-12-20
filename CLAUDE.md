# App Shoppe - ghi chú cho người sửa code

App Windows (Python 3.12, PySide6, Playwright) quản lý nhiều shop Shopee, mỗi shop một Chrome profile + proxy, đăng sản phẩm tự động. README.md mô tả đầy đủ từng chức năng; mục "Cấu trúc mã" liệt kê file nào làm gì.

## Quy ước

- Giao diện, chú thích, commit, README: tiếng Việt. Người dùng không rành kỹ thuật, câu báo lỗi phải nói được cách xử lý.
- Mỗi bản: tăng `__version__` trong `app_shoppe/__init__.py`, cập nhật README, commit "Bản x.y.z: ...".
- Cột mới trong database: thêm vào cả `SCHEMA` và `_migrate()` ở `db.py`.
- Gọi mạng hoặc việc lâu không chạy ở luồng giao diện. Báo kết quả về bằng Signal.
- Không ghi mật khẩu, token, proxy vào log. Lưu thì qua `secret.encrypt`.
- **Máy người dùng tự cập nhật từ nhánh `main`**: đẩy lên `main` là tới tay họ ngay. Làm trên nhánh riêng, xong mới gộp.

## Hai chế độ

- `config.API_URL` trống: chế độ nội bộ, không đăng nhập, mọi chức năng như trước.
- Có địa chỉ: phải đăng nhập, áp giới hạn theo gói, có Kho sản phẩm. API theo `docs/API.md`; đổi hợp đồng API thì sửa cả tài liệu và `tools/mock_api.py`.
- Giới hạn gói đọc từ `account.Limits`, không viết cứng số trong giao diện.

## Máy chủ (`server/`)

- Laravel 13, PHP 8.3, MySQL, chạy được trên hosting chia sẻ: không dùng queue, Redis, cookie, phiên Laravel.
- Trả đúng `docs/API.md`; đổi hợp đồng thì sửa cả `server/`, tài liệu và `tools/mock_api.py`.
- Đổi bảng: thêm migration mới, không sửa migration cũ. Test: `cd server && vendor/bin/phpunit` (cần database `shoppe_test`).

## Quy tắc đăng

- Trước khi đăng phải kiểm tra shop đã có sản phẩm cùng tên chưa; có rồi thì không đăng.
- Mỗi lượt đúng 9 ảnh (1 đại diện + 8), cắt 1:1, gắn khung của shop, tối đa 2 MB.
- Thiếu bước nào thì không tự bấm Lưu.

## Chạy thử

```
python -m pip install -r requirements-dev.txt
python -m pytest -q                     # đặt QT_QPA_PLATFORM=offscreen nếu không có màn hình
python tools/mock_api.py                # máy chủ giả lập, rồi đặt APP_SHOPPE_API=http://127.0.0.1:8787/v1 và chạy run.py
```

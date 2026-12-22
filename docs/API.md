# API cho App Shoppe

Tài liệu này mô tả các API mà App Shoppe gọi. Bạn viết máy chủ trả đúng như dưới đây là app chạy được.

Muốn xem API trả gì trong thực tế: chạy `python tools/mock_api.py`. Đó là máy chủ giả lập theo đúng tài liệu này, có sẵn tài khoản và sản phẩm mẫu.

## Cần viết những gì

| # | API | Dùng khi | Bắt buộc |
|---|---|---|---|
| 1 | `POST /auth/login` | Khách bấm Đăng nhập | Có |
| 2 | `GET /me` | Mở app, rồi 30 phút một lần | Có |
| 3 | `POST /auth/logout` | Khách bấm Đăng xuất | Có |
| 4 | `GET /products` | Khách bấm Đồng bộ kho | Có |
| 5 | `GET /products/{id}/media` | Mỗi lượt đăng, và khi xem thử ảnh | Có |
| 6 | `GET /app/latest` | Kiểm tra bản mới của file .exe | Khi bắt đầu giao bản .exe |
| 7 | `POST /app/errors` | App báo lại lượt gọi không tới được máy chủ | Không |
| 8 | `POST /shops` | Trước mỗi lượt đăng: khai shop Shopee sắp đăng | Không, nhưng có thì máy chủ mới giữ được số shop của gói |
| 9 | `POST /posts`, `GET /posts` | Báo kết quả lượt đăng, đọc lượt đăng của máy khác cùng tài khoản | Không |

Làm theo thứ tự 1, 2, 3 là đã có trang đăng nhập chạy thật. 4 và 5 là kho sản phẩm. 6 làm sau cùng.

## Quy ước chung

- Địa chỉ gốc, ví dụ `https://api.tenmien.vn/v1`. **Bắt buộc https**, app từ chối http.
- Gửi và nhận JSON, mã hóa UTF-8.
- Trừ `/auth/login` và `/app/latest`, mọi API đều có header `Authorization: Bearer <token>` và chữ ký của máy, xem mục Bảo mật.
- App gửi kèm header `X-App-Version`, ví dụ `0.20.0`.
- Ngày giờ theo ISO 8601 có múi giờ, ví dụ `2027-01-31T23:59:59+07:00`.
- App bỏ qua các trường lạ, nên bạn thêm trường mới lúc nào cũng được.

### Khi có lỗi

Trả mã HTTP khác 2xx kèm nội dung:

```json
{"error": {"code": "ACCOUNT_EXPIRED", "message": "Tài khoản đã hết hạn. Liên hệ 09xx để gia hạn."}}
```

App hiện nguyên văn `message` cho khách. Để trống `message` thì app dùng câu có sẵn.

| HTTP | `code` | Ý nghĩa | App làm gì |
|---|---|---|---|
| 401 | `INVALID_CREDENTIALS` | Sai tên hoặc mật khẩu | Báo lỗi ở trang đăng nhập |
| 401 | `TOKEN_INVALID` | Token sai, hết hạn, đã thu hồi | Về trang đăng nhập |
| 401 | `SIGNATURE_INVALID` | Chữ ký sai hoặc không phải khóa của máy này | Về trang đăng nhập |
| 401 | `CLOCK_SKEW` | Giờ máy khách lệch. Thêm `"server_time"` là giờ Unix của máy chủ | Chỉnh theo giờ máy chủ rồi gọi lại một lần |
| 401 | `REQUEST_REPLAYED` | Mã `X-Nonce` đã dùng | Ký lại, gọi lại một lần |
| 403 | `ACCOUNT_LOCKED` | Bạn đã khóa tài khoản | Về trang đăng nhập |
| 403 | `ACCOUNT_EXPIRED` | Hết hạn sử dụng | Về trang đăng nhập |
| 403 | `DEVICE_LIMIT` | Vượt số máy cho phép | Về trang đăng nhập |
| 403 | `IP_BLOCKED` | Địa chỉ IP đang bị chặn | Coi như mất mạng, cho dùng tạm |
| 404 | `NOT_FOUND` | Không có sản phẩm này | Báo lỗi lượt đăng |
| 409 | `SHOP_LIMIT` | Shop này vượt số shop của gói. Thêm `"max_shops"` | Báo lỗi lượt đăng, không đăng xuất |
| 409 | `VIP_ONLY` | Tải file kho VIP khi gói không được nhận (mục 5) | Bỏ file đó, lấy file khác |
| 409 | `SHOP_UNKNOWN`, `SHOP_REQUIRED` | Lấy ảnh kho với mã shop chưa khai, hoặc thiếu mã shop khi người bán bắt buộc (mục 5) | Báo lỗi lượt đăng |
| 413 | `TOO_LARGE` | Gói tin quá 64 KB | Báo lỗi |
| 426 | `APP_OUTDATED` | Bắt buộc lên bản mới. Thêm `"url"` là link tải https | Về trang đăng nhập, hiện nút Tải bản mới |
| 429 | `RATE_LIMITED` | Thử quá nhiều lần | Báo chờ rồi thử lại |
| 503 | `API_DISABLED` | Bạn đang tắt API này | Hiện `message`, cho dùng tạm |
| 5xx | tùy bạn | Máy chủ lỗi | Coi như mất mạng, cho dùng tạm |

Chỉ dùng các mã 401 và 403 ở trên khi thật sự muốn ngắt quyền. Máy chủ đang bảo trì thì trả 503: khách vẫn dùng tạm được theo `offline_hours`.

## Bảo mật

Mỗi máy có một khóa riêng. App ký từng lượt gọi bằng khóa đó, máy chủ kiểm tra rồi mới trả dữ liệu. Nhờ vậy token bị lộ hay gói tin bị chép lại cũng không dùng được.

1. Lần đầu chạy, app tạo cặp khóa **ECDSA P-256**. Khóa riêng mã hóa bằng tài khoản Windows và không rời khỏi máy.
2. Khi đăng nhập, app gửi khóa công khai ở trường `public_key` (base64 của DER SubjectPublicKeyInfo). Máy chủ lưu theo máy. Đăng nhập lại thì token cũ của máy đó bị thu hồi.
3. Mọi lượt gọi có token kèm 3 header:

| Header | Giá trị |
|---|---|
| `X-Timestamp` | Giờ Unix, tính bằng giây |
| `X-Nonce` | 32 ký tự hex ngẫu nhiên, mỗi lượt một mã |
| `X-Signature` | Chữ ký ECDSA với SHA-256, dạng DER, mã hóa base64 |

Phần được ký là 6 dòng nối bằng `\n`, không có xuống dòng ở cuối:

```
GET
/products
page=1&per_page=100
1798765432
0f1e2d3c4b5a69788796a5b4c3d2e1f0
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
```

Lần lượt là phương thức, đường dẫn bỏ phần `/v1`, chuỗi sau dấu `?` giữ nguyên từng ký tự (không có thì dòng trống), `X-Timestamp`, `X-Nonce`, và SHA-256 dạng hex của nội dung gửi lên.

Máy chủ từ chối khi giờ lệch quá 300 giây, khi mã `X-Nonce` đã dùng, hoặc khi chữ ký sai. `/auth/logout` không cần chữ ký, nên máy hỏng khóa vẫn đăng xuất được.

Token hết hạn sau 30 ngày không dùng. Mỗi lần app gọi, hạn được tính lại.

## 1. Đăng nhập: `POST /auth/login`

App gửi:

```json
{
  "username": "nguyenan",
  "password": "matkhau",
  "device_id": "5f0c9a3be1d24c7799aa01bc23de45f6",
  "device_name": "DESKTOP-AN",
  "app_version": "0.20.0",
  "public_key": "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE..."
}
```

Máy chủ trả `200`, kèm `config` như ở mục 2:

```json
{
  "token": "chuỗi ngẫu nhiên dài, khó đoán",
  "account": {
    "id": "15",
    "username": "nguyenan",
    "full_name": "Nguyễn Văn An",
    "plan": "standard",
    "plan_name": "Thường",
    "expires_at": "2027-01-31T23:59:59+07:00",
    "offline_hours": 24,
    "limits": {
      "max_shops": 3,
      "max_images": 9,
      "max_videos": 2,
      "multi_content": false
    }
  }
}
```

| Trường | Bắt buộc | Ghi chú |
|---|---|---|
| `token` | Có | Mã phiên. App mã hóa rồi lưu trên máy khách |
| `account.username` | Có | Là email cũng được. So không phân biệt hoa thường |
| `account.plan` | Có | `standard`, `vip` hoặc `admin` (tài khoản của bạn: không giới hạn, `expires_at` để `null`) |
| `account.plan_name` | Không | Chữ hiện trong app |
| `account.expires_at` | Không | `null` là không có hạn |
| `account.offline_hours` | Không | Số giờ dùng tạm khi không nối được máy chủ, mặc định 24 |
| `account.limits` | Không | Thiếu thì app dùng mức mặc định của gói, xem bảng dưới |

### Hai gói

| `limits` | Gói Thường | Gói VIP | Ý nghĩa |
|---|---|---|---|
| `max_shops` | `3` | `null` | Số shop dùng được trong app |
| `max_images` | `9` | `null` | Ảnh trong kho mỗi sản phẩm, tính cả ảnh đại diện |
| `max_videos` | `2` | `null` | Video trong kho mỗi sản phẩm |
| `multi_content` | `false` | `true` | Nhiều tên, mô tả cho một sản phẩm |

`null` là không giới hạn. Vì máy chủ gửi con số cho từng tài khoản, bạn có thể bán gói Thường 5 shop hoặc 10 shop chỉ bằng cách đổi `max_shops`, không phải sửa app.

### Việc máy chủ phải kiểm tra

1. Tên và mật khẩu đúng. Mật khẩu lưu dạng băm bằng bcrypt hoặc argon2, không lưu chữ gốc.
2. Tài khoản không bị khóa, chưa hết hạn.
3. `device_id` đã có trong danh sách máy của tài khoản. Máy mới thì thêm vào nếu còn chỗ, hết chỗ thì trả `DEVICE_LIMIT`.
4. Sai mật khẩu nhiều lần (ví dụ 5 lần trong 5 phút) thì trả `RATE_LIMITED`.

Trang đăng nhập hiện **mã máy** dạng `5F0C-9A3B`, là 8 ký tự đầu của `device_id`. Khách đổi máy thì đọc mã này cho bạn để bạn xóa máy cũ.

## 2. Thông tin tài khoản: `GET /me`

Trả `200` với `{"account": {...}, "config": {...}}`. `account` giống hệt ở API đăng nhập.

Mỗi lần gọi đều kiểm tra lại khóa, hết hạn và token. Nhờ vậy khi bạn khóa hoặc nâng gói một tài khoản, app của khách cập nhật trong vòng 30 phút. Khách bấm **Tài khoản → Kiểm tra lại** thì cập nhật ngay.

### Cài đặt app từ trang quản trị: `config`

Cả `/auth/login` và `/me` trả kèm `config`, từ app 0.19.0. App hỏi `/me` khi mở và 30 phút một lần, nên đổi cài đặt ở trang quản trị là tới máy khách trong vòng 30 phút.

```json
{
  "account": {"...": "như trên"},
  "config": {
    "version": "a1b2c3d4e5f6",
    "settings": {
      "post_brand": {"value": "Trà Mộc Tâm", "locked": true},
      "post_pace_gap": {"value": [3, 8], "locked": false}
    },
    "form": {"next_buttons": ["Tiếp theo", "Tiếp tục"]},
    "contact": "Zalo 09xx",
    "notices": [{"id": 3, "text": "Tối nay 22h máy chủ bảo trì 1 tiếng.", "level": "warn"}]
  }
}
```

| Trường | Ghi chú |
|---|---|
| `version` | Đổi khi nội dung đổi. App không dùng, máy chủ dùng để biết máy nào đã nhận |
| `settings` | Chỉ gồm các mục người bán đặt. Không có mục nào thì `{}` |
| `settings.*.locked` | `true`: app luôn dùng giá trị này và khóa ô tương ứng. `false`: app ghi vào máy khách mỗi khi giá trị đổi, khách vẫn chỉnh lại được |
| `form` | Phần đè lên `data/shopee_form.json` của app, dùng khi Shopee đổi giao diện. Địa chỉ trang phải thuộc `shopee.vn` |
| `contact` | Hiện ở trang đăng nhập và hộp thoại Tài khoản. Trống thì app ghi "người bán phần mềm" |
| `notices` | Từ app 0.21.0. Thông báo người bán viết ở trang quản trị, đã lọc theo gói và ngày ẩn. App hiện thành dải trên cùng cửa sổ; `level` là `info` hoặc `warn`. Khách bấm **Đã đọc** thì app nhớ `id` và không hiện lại. Người bán sửa chữ thì máy chủ cấp `id` mới |

Các mục trong `settings`:

| Mục | Giá trị |
|---|---|
| `post_brand` | Chữ, tối đa 80 ký tự |
| `post_default_price`, `post_default_stock` | Số nguyên hoặc `null` |
| `post_check_existing`, `post_auto_save`, `post_pace`, `post_var_spin`, `post_var_shuffle`, `check_before_open`, `auto_check_update`, `tg_on_batch`, `tg_on_problem`, `tg_on_health`, `tg_daily` | `true` hoặc `false` |
| `post_save_mode` | `show`, `hide` |
| `post_tabs_per_profile` | 1 đến 10 |
| `post_pace_per_day` | 0 đến 500, 0 là không giới hạn |
| `post_pace_gap` | `[từ, đến]`, phút, 0 đến 240 |
| `post_pace_window` | `["08:00", "22:00"]` |
| `post_var_price_pct` | 0 đến 20 |
| `post_var_price_round` | `"100"`, `"500"`, `"1000"`, `"5000"` |
| `browser_channel` | `chrome`, `msedge`, `chromium` |
| `open_delay_sec` | 0 đến 120 |
| `check_workers` | 1 đến 32 |
| `tg_daily_time` | `"21:00"` |

App bỏ qua từng mục lạ hoặc sai kiểu, các mục còn lại vẫn áp dụng. Thiếu hẳn `config` thì app giữ cài đặt nhận lần trước. Bot token, Chat ID và proxy của khách không điều khiển được từ máy chủ.

### Kho có thay đổi: `library`

Từ app 0.22.0. `/auth/login` và `/me` trả thêm:

```json
"library": {"version": "3f9c1a7b2e4d6f80", "count": 42}
```

`version` đổi khi người bán thêm, ẩn, sửa sản phẩm, đổi đợt, thay bộ tên hay ảnh; `count` là số sản phẩm đăng được trong kho. App nhớ `version` của lần đồng bộ kho gần nhất. Khác thì hiện dải "Kho có sản phẩm mới" kèm nút **Đồng bộ ngay**; khách tự quyết, app không tự đồng bộ. Khách bấm **Để sau** thì dải ẩn tới khi kho đổi tiếp.

### Tự gia hạn bằng chuyển khoản: `renew`

Từ app 0.21.0. Bạn bật thanh toán ở trang quản trị thì `/auth/login` và `/me` trả thêm `renew` (gói của khách không có giá thì không có trường này):

```json
"renew": {
  "code": "GH15",
  "bank": "Vietcombank",
  "account_no": "0123456789",
  "account_name": "NGUYEN VAN CHU",
  "prices": [
    {"months": 1, "amount": 150000, "qr": "00020101021238570010A000000727..."},
    {"months": 3, "amount": 400000, "qr": "..."}
  ]
}
```

App hiện số tài khoản, nội dung `code` và bảng giá trong hộp thoại Tài khoản và khi sắp hết hạn. `qr` là chuỗi VietQR (chuẩn NAPAS) đã có số tiền và nội dung, để vẽ mã QR. Khách chuyển đúng số tiền với nội dung có `code` thì máy chủ tự gia hạn khi SePay báo tiền về; sai số tiền hoặc thiếu mã thì chờ người bán xử lý tay. Tài khoản đã hết hạn thì `message` của lỗi `ACCOUNT_EXPIRED` cũng ghi sẵn cách chuyển khoản, vì khách đang ở trang đăng nhập.

## 3. Đăng xuất: `POST /auth/logout`

Thu hồi token, trả `204` không có nội dung. Không cần xóa máy khỏi danh sách.

## 4. Danh sách sản phẩm: `GET /products`

Tham số: `page` bắt đầu từ 1, `per_page` app gửi 100.

```json
{
  "page": 1,
  "total_pages": 1,
  "items": [
    {
      "id": "tra-hoa-cuc",
      "batch": {"id": "2026-12", "name": "Đợt tháng 12/2026"},
      "contents": [
        {"name": "Trà hoa cúc Mộc Tâm hộp 30 gói", "description": "Mô tả chuẩn SEO số 1..."},
        {"name": "Trà thảo mộc hoa cúc cỏ ngọt 30 túi lọc", "description": "Mô tả chuẩn SEO số 2..."}
      ],
      "media_counts": {"covers": 4, "images": 24, "videos": 5},
      "ingredients": "Hoa cúc, cỏ ngọt",
      "pack_spec": "30 gói x 3 gam",
      "weight": "100 g",
      "size": "10 x 15 x 5",
      "price": 125000,
      "stock": 100,
      "sku": "TRA-HOA-CUC",
      "brand": "Trà Mộc Tâm",
      "origin": "Việt Nam",
      "shelf_life": "12 tháng",
      "maker_name": "Công ty ABC",
      "maker_address": "Hà Nội",
      "product_line": "Trà",
      "category": "Thực phẩm và đồ uống > Đồ uống > Trà"
    }
  ]
}
```

| Trường | Bắt buộc | Ghi chú |
|---|---|---|
| `id` | Có | Chữ không dấu, số, `.`, `_`, `-`, tối đa 100 ký tự. **Không đổi về sau**, app dùng mã này để nhận ra sản phẩm cũ |
| `contents` | Có, ít nhất 1 | Các bộ tên và mô tả. `name` tối đa 120 ký tự; mô tả cộng thành phần và quy cách tối đa 3.000 |
| `weight` | Có | Ví dụ `100 g`, `0,5 kg` |
| `batch` | Không | Đợt nội dung đang dùng, app chỉ hiện tên đợt |
| `media_counts` | Nên có | Để app báo trước sản phẩm nào thiếu ảnh |
| `size` | Không | Rộng x dài x cao, đơn vị cm |
| `product_line` | Không | `Trà`, `Cà phê`, `Ngũ cốc` hoặc `Khác` |
| Còn lại | Không | Giống các cột trong file Excel của app |

### Nhiều tên, mô tả theo từng đợt

- **Gói VIP**: trả mọi bộ nội dung của **đợt đang dùng**. App chia lần lượt: shop 1 dùng bộ 1, shop 2 dùng bộ 2, hết bộ thì quay lại từ đầu. Tên và mô tả luôn đi theo cặp.
- **Gói Thường**: chỉ trả 1 bộ. Máy chủ chọn bộ theo tài khoản: cùng một khách luôn nhận cùng bộ, các khách khác nhau nhận bộ khác nhau, để các shop gói Thường không đăng trùng tên.
- Sang đợt mới: bạn đổi `contents` và `batch`. Khách bấm Đồng bộ kho là có nội dung mới cho các lượt đăng sau. Shop đã có sản phẩm đó thì app vẫn bỏ qua, không đăng trùng.

### App xử lý khi đồng bộ

- Sản phẩm mới thì thêm, sản phẩm cũ thì cập nhật theo `id`.
- `price`, `stock`, `sku`, `category` mà khách đã có trên máy thì giữ nguyên, không ghi đè.
- Sản phẩm không còn trong danh sách thì app giữ lại lịch sử nhưng không cho đăng nữa.

## 5. Ảnh và video: `GET /products/{id}/media`

Từ app 0.21.0, lượt đăng gọi kèm `?shop=<mã shop>` (mã đã khai ở mục 8); xem thử ảnh thì gửi mã một shop đã khai trên máy. Máy chủ chỉ trả link khi shop đó đã khai và còn trong số shop của gói, sai thì trả `409 SHOP_UNKNOWN` hoặc `SHOP_LIMIT`. Người bán bật **Chỉ đưa ảnh kho cho shop được đăng** (Quản lý API, tab Chống tấn công) thì gọi thiếu `shop` bị trả `409 SHOP_REQUIRED`; tắt thì app cũ không gửi `shop` vẫn lấy được.

```json
{
  "covers": [
    {"id": "1AbCxyz", "name": "bia-1.jpg", "url": "https://drive.google.com/file/d/1AbCxyz/view"}
  ],
  "images": [
    {"id": "1DeFxyz", "name": "anh-1.jpg", "url": "https://drive.google.com/file/d/1DeFxyz/view"}
  ],
  "videos": [
    {"id": "1GhIxyz", "name": "video-1.mp4", "url": "https://drive.google.com/file/d/1GhIxyz/view"}
  ]
}
```

| Nhóm | Gói Thường | Gói VIP | Yêu cầu file |
|---|---|---|---|
| `covers` ảnh đại diện | 1 | Tất cả | JPG, PNG hoặc WEBP, tối đa 30 MB |
| `images` ảnh sản phẩm | 8 | Tất cả | Như trên, **cần ít nhất 8** |
| `videos` | 1 đến 2 | Tất cả, có thể rỗng | MP4, tối đa 30 MB, dài 10 đến 60 giây |

Mỗi lượt đăng, app chọn ngẫu nhiên 1 ảnh đại diện, 8 ảnh và 1 video, tải về, cắt vuông, gắn khung của shop rồi đăng. File đã tải được giữ tạm trên máy để shop sau dùng lại.

**Máy chủ phải tự cắt danh sách theo gói.** Khi cắt, máy chủ chọn tập con theo tài khoản: một khách gọi lại bao nhiêu lần cũng ra đúng bộ cũ, còn các khách khác nhau nhận ảnh khác nhau. App có cắt lại lần nữa, nhưng chỉ máy chủ mới chặn được thật: link đã gửi xuống máy khách thì coi như khách có.

### Lấy link từ Google Drive

1. Mỗi sản phẩm một thư mục, bên trong có 3 thư mục con: `anh-dai-dien`, `anh-san-pham`, `video`.
2. Chia sẻ thư mục ở chế độ **Bất kỳ ai có đường liên kết: Người xem**. App tải file không qua đăng nhập Google.
3. Máy chủ đọc danh sách file bằng Google Drive API: `files.list` với `q = "'<ID thư mục>' in parents and trashed = false"`, `fields = "nextPageToken, files(id, name, mimeType, size)"`. Lưu kết quả vào database, cập nhật mỗi giờ hoặc khi bạn bấm nút.
4. Trả cho app link **từng file**. Link thư mục không dùng được. App tự đổi link xem thành link tải.

Cần biết trước:

- Google giới hạn lượt tải mỗi file trong ngày nhưng không công bố con số. Nhiều khách cùng tải một ảnh có thể bị chặn tạm. App sẽ báo lỗi rõ và thử ảnh khác nếu kho còn ảnh.
- Trường `url` nhận **mọi link https tải thẳng**. Khi đông khách, bạn chuyển ảnh sang Cloudflare R2, S3 hay máy chủ riêng, chỉ cần đổi link trong API, không phải sửa app.

### Kho VIP: file riêng tư, tải qua máy chủ

Từ app 0.23.0. Với gói được nhận kho VIP, máy chủ thêm vào cuối `images`, `videos` (có thể cả `covers`) các file trong thư mục VIP riêng tư:

```json
{"id": "1VipXyz", "name": "vip-1.jpg", "private": true, "url": "/products/tra-dinh-lang/media/1VipXyz/file"}
```

- `private: true`: `url` là đường dẫn trên chính máy chủ này, sau phần `/v1`. App chỉ nhận đường dẫn dạng `/products/<mã>/media/<mã file>/file`, không gửi token đi nơi khác.
- App tải bằng `GET <url>` có token và chữ ký như mọi lượt gọi khác (mục Bảo mật). Máy chủ trả thẳng nội dung file, không phải JSON.
- Lỗi: `409 VIP_ONLY` khi gói không được nhận kho VIP (không đăng xuất), `404 NOT_FOUND` khi file không còn, `502 DRIVE_ERROR` khi Google lỗi. App bỏ file đó, lấy file khác.
- App cũ hơn 0.23.0 (header `X-App-Version`) không được gửi các file này, và `media_counts` ở mục 4 cũng không tính chúng.

## 6. Bản mới của phần mềm: `GET /app/latest`

Không cần token.

```json
{
  "version": "0.20.0",
  "url": "https://tai.tenmien.vn/AppShoppe-windows.zip",
  "sha256": "64 ký tự hex của file zip",
  "notes": ["Thêm chức năng A", "Sửa lỗi B"],
  "published_at": "2027-01-10T09:00:00+07:00"
}
```

File zip lấy từ mục Release trên GitHub (`AppShoppe-windows.zip`) rồi đưa lên chỗ khách tải được. Lấy `sha256` trên Windows bằng lệnh `certutil -hashfile AppShoppe-windows.zip SHA256`. App so mã này trước khi cài, sai thì không cài.

## 7. Báo lỗi gọi API: `POST /app/errors`

Có từ app 0.19.0. Khi mất mạng, hết thời gian chờ hoặc hosting trả trang lỗi, máy chủ không biết lượt gọi đó. App nhớ lại (tối đa 50 lượt, không lưu ra file) và gửi khi nối được máy chủ. Trả `204`. Máy chủ không có API này thì app bỏ qua.

```json
{"errors": [{"ago": 600, "method": "GET", "path": "/products", "code": "OFFLINE", "status": 0, "message": "ConnectTimeout", "ms": 8000}]}
```

| Trường | Ghi chú |
|---|---|
| `ago` | Cách đây bao nhiêu giây. Không gửi giờ của máy khách vì đồng hồ có thể sai |
| `code` | `OFFLINE`: không nối được. `HTTP_508`...: hosting trả lỗi không đúng định dạng ở đầu tài liệu. `BAD_RESPONSE`: trả lời không phải JSON |
| `message` | Tên loại lỗi kỹ thuật. Không gửi mật khẩu, token hay nội dung của khách |

## 8. Khai shop: `POST /shops`

Có từ app 0.21.0. Số shop trong `limits.max_shops` trước đây chỉ do app tự đếm, nên sửa app hay xóa dữ liệu trên máy là lách được. Từ bản này, trước mỗi lượt đăng app khai shop sắp đăng; máy chủ giữ danh sách shop của tài khoản (chung mọi máy) và từ chối shop vượt gói.

```json
{"key": "123456789", "name": "Shop An - hộp 30 gói"}
```

| Trường | Ghi chú |
|---|---|
| `key` | Mã người dùng Shopee của shop, app đọc từ cookie `SPC_U` của profile sau khi đã đăng nhập Shopee. Chữ, số, `_`, `-`, tối đa 40 ký tự |
| `name` | Tên profile trong app, để bạn nhận ra shop ở trang quản trị. Lưu dạng mã hóa |

Trả `200`:

```json
{"shop": {"key": "123456789", "name": "Shop An - hộp 30 gói", "first_seen": "...", "last_seen": "..."}, "used": 2, "max_shops": 3}
```

- Shop đã khai rồi thì luôn được, chỉ cập nhật lần dùng gần nhất.
- Shop mới mà tài khoản đã đủ `max_shops` shop thì trả `409 SHOP_LIMIT`, `message` kể tên các shop đang dùng.
- Bạn hạ số shop của tài khoản: các shop khai trước được giữ, shop khai sau bị trả `SHOP_LIMIT` cho tới khi bạn xóa bớt ở trang quản trị (Tài khoản, tab **Shop**).
- App không đọc được mã shop (profile chưa đăng nhập Shopee) thì không khai; bước kiểm tra đăng nhập sau đó sẽ báo lỗi.
- Không nối được máy chủ (mất mạng, 5xx) thì app cho đăng tiếp trên shop đã khai được trước đó, chặn shop chưa khai lần nào.
- Máy chủ trả `404` (chưa có API này) hoặc `503 API_DISABLED` (bạn tắt ở Quản lý API) thì app không chặn shop nào.

## 9. Lượt đăng: `POST /posts`, `GET /posts`

Có từ app 0.21.0. App báo lại kết quả từng lượt đăng để bạn biết sản phẩm nào được đăng nhiều, khách nào đang dùng, khách nào ngừng dùng. App giữ các lượt chưa gửi được trong máy và gửi lại khi có mạng.

`POST /posts`, tối đa 50 lượt mỗi lần:

```json
{"posts": [{"ref": "1287", "shop": "123456789", "product_id": "tra-hoa-cuc", "name": "Trà hoa cúc Mộc Tâm hộp 30 gói", "status": "posted", "message": "", "ago": 120}]}
```

| Trường | Ghi chú |
|---|---|
| `ref` | Mã lượt trên máy khách. Gửi lại cùng mã thì máy chủ bỏ qua, không đếm hai lần |
| `shop` | Mã shop như ở mục 8, trống nếu không đọc được |
| `product_id` | Mã sản phẩm kho (mục 4). `null` là sản phẩm khách tự thêm từ Excel |
| `name` | Tên đã đăng lên Shopee |
| `status` | `posted`: đã lưu lên shop. `exists`: shop có sẵn sản phẩm cùng tên, không đăng. `failed`: lỗi |
| `message` | Ghi chú ngắn khi lỗi. Không gửi mô tả, ảnh, mật khẩu |
| `ago` | Cách đây bao nhiêu giây, tối đa 30 ngày |

Trả `{"saved": 1}`, là số lượt mới được ghi.

`GET /posts?since=0`: các lượt `posted` và `exists` của mọi máy trong tài khoản, cũ trước mới sau, tối đa 500 lượt mỗi lần:

```json
{"items": [{"id": 51, "shop": "123456789", "product_id": "tra-hoa-cuc", "name": "...", "status": "posted", "message": "", "at": "2026-12-22T10:00:00+07:00"}], "next": 51, "more": false}
```

App nhớ `next`, lần sau gửi `since=next`. `more` là `true` thì gọi tiếp ngay. App dùng danh sách này để đánh dấu sản phẩm đã có trên shop khi shop đó được đăng từ máy khác.

## Gợi ý bảng dữ liệu

| Bảng | Cột chính |
|---|---|
| `accounts` | id, username (duy nhất, chữ thường), password_hash, full_name, plan, max_shops, max_devices, expires_at, locked, note |
| `devices` | account_id, device_id, device_name, public_key, first_seen, last_seen |
| `tokens` | token_hash, account_id, device_id, created_at, expires_at |
| `request_nonces` | nonce (duy nhất), created_at. Xóa được sau 10 phút |
| `products` | id, các trường ở mục 4, active, batch_id, drive_folder_id |
| `product_contents` | product_id, batch_id, thứ tự, name, description |
| `product_media` | product_id, loại (cover, image, video), drive_file_id, name, size, thứ tự |
| `shops` | account_id, shop_key, name, device_id, first_seen, last_seen |
| `posts` | account_id, device_id, ref, shop_key, product_id, product_name, status, message, posted_at |
| `product_access` | account_id, product_id. Chỉ cần nếu mỗi khách thấy kho khác nhau |
| `app_settings` | scope (mọi khách, gói, tài khoản), name, mode, value |

Trang quản trị của bạn cần tối thiểu: tạo tài khoản, đổi gói, gia hạn, khóa, đặt lại mật khẩu, xóa máy cũ, thêm sản phẩm và đợt nội dung. Tài khoản `admin` đầu tiên tạo thẳng trong database. `admin` trong app chỉ mở hết chức năng; việc quản lý tài khoản khách nằm ở trang quản trị này.

## Kiểm tra trước khi nối vào app

Các lệnh có token bên dưới thiếu chữ ký nên máy chủ phải trả 426 `APP_OUTDATED`. Muốn thử đủ, trỏ app vào máy chủ bằng `APP_SHOPPE_API`.

```bash
curl -X POST https://api.tenmien.vn/v1/auth/login -H "Content-Type: application/json" -d '{"username":"thu","password":"...","device_id":"may-thu-1","device_name":"PC","app_version":"0.20.0"}'
curl https://api.tenmien.vn/v1/me -H "Authorization: Bearer <token>"
curl "https://api.tenmien.vn/v1/products?page=1&per_page=100" -H "Authorization: Bearer <token>"
curl https://api.tenmien.vn/v1/products/<id>/media -H "Authorization: Bearer <token>"
```

- [ ] Sai mật khẩu trả 401 `INVALID_CREDENTIALS`
- [ ] Tài khoản khóa hoặc hết hạn: cả `/auth/login` và `/me` đều trả 403
- [ ] Máy thứ hai vượt số máy thì trả `DEVICE_LIMIT`
- [ ] Gói Thường: `contents` có 1 bộ, `covers` 1, `images` 8, `videos` tối đa 2
- [ ] Gói VIP: trả đủ mọi nội dung, ảnh, video
- [ ] Mở link ảnh trong cửa sổ ẩn danh vẫn xem được
- [ ] Sau đăng xuất, token cũ trả 401

Xong thì gửi địa chỉ gốc của API để điền vào `app_shoppe/config.py` (dòng `API_URL`).

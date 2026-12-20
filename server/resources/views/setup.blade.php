<!DOCTYPE html>
<html lang="vi">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="robots" content="noindex">
    <title>Cài đặt máy chủ App Shoppe</title>
    <link rel="stylesheet" href="assets/admin.css">
    <script src="assets/https.js"></script>
</head>
<body>
<main class="card narrow">
    <h1>Cài đặt máy chủ</h1>
    @if (! empty($done))
        <p class="notice ok">Đã tạo bảng dữ liệu{{ $username ? " và tài khoản quản trị \"$username\"" : '' }}.</p>
        <p>Còn một việc: mở file <code>.env</code>, xóa trống dòng <code>SETUP_KEY=</code> để đóng trang này lại.</p>
        <p><a class="button primary" href="quan-tri">Mở trang quản trị</a></p>
    @else
        @if (! empty($error))
            <p class="notice error" role="alert">{{ $error }}</p>
        @endif
        <form method="post" action="cai-dat" autocomplete="off">
            <label>Mã cài đặt
                <input name="key" type="password" required autocomplete="off">
                <small>Chuỗi bạn đã gõ ở dòng SETUP_KEY trong file .env</small>
            </label>
            <label>Tên đăng nhập quản trị
                <input name="username" maxlength="100" value="{{ $username ?? '' }}" autocapitalize="none" autocomplete="username">
            </label>
            <label>Mật khẩu quản trị
                <input name="password" type="password" maxlength="72" autocomplete="new-password">
                <small>Từ 10 ký tự. Tên đã có thì mật khẩu được đổi sang mật khẩu này. Chỉ cập nhật bảng dữ liệu thì bỏ trống cả hai ô.</small>
            </label>
            <button class="primary">Cài đặt</button>
        </form>
    @endif
</main>
</body>
</html>

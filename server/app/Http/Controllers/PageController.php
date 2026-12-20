<?php

namespace App\Http\Controllers;

use App\Models\Account;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Hash;
use Illuminate\Support\Facades\RateLimiter;
use PDOException;

/** Hai trang web: quản trị, và cài đặt lần đầu cho hosting không có dòng lệnh. */
class PageController
{
    private const SETUP_KEY_MIN = 16;

    public function admin(): Response
    {
        return $this->page('admin');
    }

    public function setup(): Response
    {
        $this->assertSetupOpen();

        return $this->page('setup');
    }

    /** Tạo hoặc cập nhật bảng, rồi tạo tài khoản quản trị (hoặc đặt lại mật khẩu nếu đã có). */
    public function runSetup(Request $request): Response
    {
        $this->assertSetupOpen();
        $limit = 'setup:'.$request->ip();
        if (RateLimiter::tooManyAttempts($limit, 10)) {
            return $this->page('setup', ['error' => 'Thử sai quá nhiều lần. Chờ 15 phút rồi thử lại.'], 429);
        }
        $key = (string) config('shoppe.setup_key');
        if (strlen($key) < self::SETUP_KEY_MIN) {
            return $this->page('setup', ['error' => 'SETUP_KEY trong file .env quá ngắn. Đặt ít nhất '.self::SETUP_KEY_MIN.' ký tự.'], 422);
        }
        if (! hash_equals($key, (string) $request->input('key'))) {
            RateLimiter::hit($limit, 900);

            return $this->page('setup', ['error' => 'Mã cài đặt không khớp với SETUP_KEY trong file .env.'], 403);
        }

        $username = mb_strtolower(trim((string) $request->input('username')));
        $password = (string) $request->input('password');
        $error = match (true) {
            $username === '' && $password === '' => '',     // chỉ cập nhật bảng
            ! preg_match('/^[a-z0-9._@+-]{1,100}$/', $username) => 'Tên đăng nhập chỉ gồm chữ không dấu, số và các ký tự . _ - @ +',
            mb_strlen($password) < 10 || strlen($password) > 72 => 'Mật khẩu quản trị phải có từ 10 đến 72 ký tự.',
            default => '',
        };
        if ($error) {
            return $this->page('setup', ['error' => $error, 'username' => $username], 422);
        }

        try {
            Artisan::call('migrate', ['--force' => true]);
            if ($username !== '') {
                $account = Account::query()->firstOrNew(['username' => $username]);
                if ($account->exists && ! $account->isAdmin()) {
                    return $this->page('setup', ['error' => "\"$username\" là tài khoản của khách. Chọn tên khác cho tài khoản quản trị.",
                        'username' => $username], 422);
                }
                $account->fill(['plan' => 'admin', 'password_hash' => Hash::make($password), 'locked' => false,
                    'expires_at' => null, 'full_name' => $account->full_name ?: 'Quản trị viên'])->save();
                $account->tokens()->delete();
            }
        } catch (PDOException $e) {
            report($e);

            return $this->page('setup', ['error' => $this->databaseError($e), 'username' => $username], 500);
        }

        return $this->page('setup', ['done' => true, 'username' => $username]);
    }

    private function databaseError(PDOException $e): string
    {
        $text = $e->getMessage();

        return match (true) {
            str_contains($text, '[1045]'), str_contains($text, '[1698]') => 'MySQL không nhận tên hoặc mật khẩu. Kiểm tra DB_USERNAME, DB_PASSWORD trong file .env.',
            str_contains($text, '[1044]') => 'Tài khoản MySQL chưa được cấp quyền trên database. Vào mục MySQL của hosting, thêm user vào database với toàn bộ quyền.',
            str_contains($text, '[1049]') => 'Không có database tên này. Kiểm tra DB_DATABASE trong file .env.',
            str_contains($text, '[2002]') => 'Không nối được MySQL. Kiểm tra DB_HOST, DB_PORT trong file .env.',
            default => 'MySQL báo lỗi. Xem chi tiết trong storage/logs.',
        };
    }

    private function assertSetupOpen(): void
    {
        abort_if(config('shoppe.setup_key') === '', 404);
    }

    private function page(string $view, array $data = [], int $status = 200): Response
    {
        return response()->view($view, $data, $status)->withHeaders([
            'Content-Security-Policy' => "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            'Cache-Control' => 'no-store', 'Referrer-Policy' => 'no-referrer', 'X-Content-Type-Options' => 'nosniff',
        ]);
    }
}

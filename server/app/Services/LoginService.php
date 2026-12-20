<?php

namespace App\Services;

use App\Exceptions\ApiException;
use App\Models\Account;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Hash;
use Illuminate\Support\Facades\RateLimiter;

/** Kiểm tra tên, mật khẩu và chặn dò mật khẩu. Dùng chung cho app và trang quản trị. */
class LoginService
{
    public function check(Request $request): Account
    {
        $data = $request->validate(['username' => 'required|string|max:100', 'password' => 'required|string|max:200']);
        $username = mb_strtolower(trim($data['username']));
        $keys = [
            'login:'.sha1($username.'|'.$request->ip()) => config('shoppe.login_tries'),
            'login-ip:'.$request->ip() => config('shoppe.login_tries') * 10,     // một máy dò nhiều tên
        ];
        foreach ($keys as $key => $max) {
            if (RateLimiter::tooManyAttempts($key, $max)) {
                $minutes = max(1, (int) ceil(RateLimiter::availableIn($key) / 60));
                throw new ApiException(429, 'RATE_LIMITED', "Thử sai quá nhiều lần. Chờ $minutes phút rồi thử lại.");
            }
        }

        $account = Account::query()->where('username', $username)->first();
        // Tên không có vẫn băm một lần, để thời gian trả lời không lộ tên nào có thật
        $ok = Hash::check($data['password'], $account?->password_hash ?? self::dummyHash());
        if (! $account || ! $ok) {
            foreach (array_keys($keys) as $key) {
                RateLimiter::hit($key, config('shoppe.login_minutes') * 60);
            }
            throw new ApiException(401, 'INVALID_CREDENTIALS', 'Sai tên đăng nhập hoặc mật khẩu.');
        }
        RateLimiter::clear(array_key_first($keys));

        return $account;
    }

    private static function dummyHash(): string
    {
        return '$2y$12$'.str_repeat('a', 22).str_repeat('b', 31);
    }
}

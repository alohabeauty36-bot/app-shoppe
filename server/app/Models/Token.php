<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use Illuminate\Support\Str;

/** Phiên đăng nhập. Database chỉ giữ mã băm, lộ database cũng không dùng được phiên của khách. */
class Token extends Model
{
    public const APP = 'app';

    public const ADMIN = 'admin';

    public $timestamps = false;

    protected $guarded = ['id'];

    protected $casts = ['created_at' => 'datetime', 'expires_at' => 'datetime'];

    public function account(): BelongsTo
    {
        return $this->belongsTo(Account::class);
    }

    public function device(): BelongsTo
    {
        return $this->belongsTo(Device::class);
    }

    public static function hash(string $plain): string
    {
        return hash('sha256', $plain);
    }

    /** Tạo phiên mới, trả về chuỗi gửi cho máy khách (chỉ có lúc này). */
    public static function issue(Account $account, string $scope, ?Device $device = null): string
    {
        $plain = Str::random(64);
        $account->tokens()->create([
            'device_id' => $device?->id, 'scope' => $scope, 'token_hash' => self::hash($plain), 'created_at' => now(),
            'expires_at' => $scope === self::ADMIN ? now()->addHours(config('shoppe.admin_hours')) : null,
        ]);

        return $plain;
    }

    public static function find(?string $plain, string $scope): ?self
    {
        if (! $plain) {
            return null;
        }
        $token = self::query()->with('account')->where('token_hash', self::hash($plain))->where('scope', $scope)->first();

        return $token && ! $token->expires_at?->isPast() ? $token : null;
    }
}

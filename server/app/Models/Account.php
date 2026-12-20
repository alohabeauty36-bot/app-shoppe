<?php

namespace App\Models;

use App\Exceptions\ApiException;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\HasMany;

class Account extends Model
{
    protected $guarded = ['id'];

    protected $hidden = ['password_hash'];

    protected $attributes = ['full_name' => '', 'plan' => 'standard', 'locked' => false, 'note' => ''];

    protected $casts = ['max_shops' => 'integer', 'max_devices' => 'integer', 'locked' => 'boolean',
        'expires_at' => 'datetime'];

    public function devices(): HasMany
    {
        return $this->hasMany(Device::class);
    }

    public function tokens(): HasMany
    {
        return $this->hasMany(Token::class);
    }

    public function plan(): array
    {
        return config('shoppe.plans.'.$this->plan) ?? config('shoppe.plans.standard');
    }

    public function isAdmin(): bool
    {
        return $this->plan === 'admin';
    }

    public function expired(): bool
    {
        return $this->expires_at !== null && $this->expires_at->isPast();
    }

    /** Khóa hoặc hết hạn thì ngắt quyền. */
    public function assertUsable(): void
    {
        if ($this->locked) {
            throw new ApiException(403, 'ACCOUNT_LOCKED', "Tài khoản đang bị khóa. Liên hệ ".Setting::contact().'.');
        }
        if ($this->expired()) {
            throw new ApiException(403, 'ACCOUNT_EXPIRED',
                'Tài khoản đã hết hạn từ '.$this->expires_at->format('d/m/Y').". Liên hệ ".Setting::contact().' để gia hạn.');
        }
    }

    /** Phần "account" trong docs/API.md. */
    public function toApi(): array
    {
        $plan = $this->plan();

        return [
            'id' => (string) $this->id,
            'username' => $this->username,
            'full_name' => $this->full_name,
            'plan' => $this->plan,
            'plan_name' => $plan['name'],
            'expires_at' => $this->expires_at?->toIso8601String(),
            'offline_hours' => config('shoppe.offline_hours'),
            'limits' => [
                'max_shops' => $this->max_shops,
                'max_images' => $plan['max_images'],
                'max_videos' => $plan['max_videos'],
                'multi_content' => $plan['multi_content'],
            ],
        ];
    }
}

<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;

class Device extends Model
{
    public $timestamps = false;

    protected $guarded = ['id'];

    protected $casts = ['first_seen' => 'datetime', 'last_seen' => 'datetime'];

    /** Mã máy rút gọn như trang đăng nhập của app: 5F0C-9A3B. */
    public function shortCode(): string
    {
        $v = strtoupper(substr($this->device_id, 0, 8));

        return substr($v, 0, 4).'-'.substr($v, 4);
    }
}

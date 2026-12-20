<?php

namespace App\Models;

use Illuminate\Support\Facades\DB;

/** Cài đặt đổi được trong trang quản trị: câu liên hệ, bản mới của app. */
class Setting
{
    public const DEFAULTS = ['contact' => '', 'app_version' => '', 'app_url' => '', 'app_sha256' => '',
        'app_notes' => '', 'app_published_at' => '', 'min_version' => ''];

    public static function all(): array
    {
        return array_merge(self::DEFAULTS,
            array_map(strval(...), DB::table('settings')->pluck('value', 'name')->all()));
    }

    public static function put(array $values): void
    {
        foreach (array_intersect_key($values, self::DEFAULTS) as $name => $value) {
            DB::table('settings')->updateOrInsert(['name' => $name], ['value' => (string) $value]);
        }
    }

    public static function contact(): string
    {
        return self::all()['contact'] ?: 'người bán phần mềm';
    }
}

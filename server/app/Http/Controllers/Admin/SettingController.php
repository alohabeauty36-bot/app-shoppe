<?php

namespace App\Http\Controllers\Admin;

use App\Exceptions\ApiException;
use App\Models\Setting;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class SettingController
{
    public function show(): JsonResponse
    {
        return response()->json(Setting::all() + [
            'google_api_key_set' => config('shoppe.google_api_key') !== '',
            'setup_open' => config('shoppe.setup_key') !== '',
            'plans' => config('shoppe.plans'),
            'product_lines' => config('shoppe.product_lines'),
        ]);
    }

    public function update(Request $request): JsonResponse
    {
        $version = ['nullable', 'string', 'max:20', 'regex:/^\d+(\.\d+){1,3}$/'];
        $data = $request->validate([
            'contact' => 'nullable|string|max:200',
            'app_version' => $version,
            'app_url' => 'nullable|string|max:1000|url:https',
            'app_sha256' => ['nullable', 'string', 'regex:/^[0-9a-fA-F]{64}$/'],
            'app_notes' => 'nullable|string|max:5000',
            'min_version' => $version,
        ]);
        if (isset($data['app_sha256'])) {
            $data['app_sha256'] = strtolower($data['app_sha256']);
        }
        $old = Setting::all();
        $new = array_merge($old, array_map(strval(...), $data));
        if ($new['app_version'] !== '' && ($new['app_url'] === '' || $new['app_sha256'] === '')) {
            throw ApiException::invalid('Có số phiên bản mới thì phải có cả link tải và mã SHA256, thiếu thì app không cài.');
        }
        // Chặn bản cũ mà chưa có bản mới để tải thì khách bị khóa ngoài
        if ($new['min_version'] !== '' && version_compare($new['app_version'] ?: '0', $new['min_version'], '<')) {
            throw ApiException::invalid('Phiên bản tối thiểu không được cao hơn bản mới đang phát hành.');
        }
        if ($new['app_version'] !== $old['app_version']) {
            $new['app_published_at'] = $new['app_version'] === '' ? '' : now()->toIso8601String();
        }
        Setting::put($new);

        return $this->show();
    }
}

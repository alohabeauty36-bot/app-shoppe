<?php

namespace App\Http\Middleware;

use App\Exceptions\ApiException;
use App\Models\Setting;
use Closure;
use Illuminate\Http\Request;

/** Bắt buộc lên bản mới khi app cũ hơn "phiên bản tối thiểu" trong Cài đặt. */
class CheckAppVersion
{
    public function handle(Request $request, Closure $next)
    {
        $version = ltrim((string) $request->header('X-App-Version'), 'vV');
        if ($version !== '') {
            $s = Setting::all();
            if ($s['min_version'] !== '' && version_compare($version, $s['min_version'], '<')) {
                throw new ApiException(426, 'APP_OUTDATED',
                    "Bản $version đã cũ. Hãy cài bản mới để tiếp tục.", ['url' => $s['app_url']]);
            }
        }

        return $next($request);
    }
}

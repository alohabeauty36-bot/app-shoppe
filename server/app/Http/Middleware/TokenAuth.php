<?php

namespace App\Http\Middleware;

use App\Exceptions\ApiException;
use App\Models\Token;
use Closure;
use Illuminate\Http\Request;

/** token:app cho phần mềm của khách, token:admin cho trang quản trị. Hai loại không dùng lẫn được. */
class TokenAuth
{
    public function handle(Request $request, Closure $next, string $scope)
    {
        $token = Token::find($request->bearerToken(), $scope);
        if (! $token || ($scope === Token::ADMIN && ! $token->account->isAdmin())) {
            throw ApiException::tokenInvalid();
        }
        $token->account->assertUsable();

        $device = $token->device;
        if ($device && $device->last_seen->lt(now()->subMinutes(10))) {
            $device->update(['last_seen' => now(),
                'app_version' => mb_substr((string) $request->header('X-App-Version', $device->app_version), 0, 20)]);
        }
        $request->attributes->set('token', $token);
        $request->attributes->set('account', $token->account);

        return $next($request);
    }
}

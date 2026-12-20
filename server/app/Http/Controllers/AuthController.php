<?php

namespace App\Http\Controllers;

use App\Exceptions\ApiException;
use App\Models\Account;
use App\Models\Device;
use App\Models\Setting;
use App\Models\Token;
use App\Services\LoginService;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Facades\DB;

class AuthController
{
    public function login(Request $request, LoginService $login): JsonResponse
    {
        $data = $request->validate([
            'device_id' => ['required', 'string', 'max:64', 'regex:/^[A-Za-z0-9_-]+$/'],
            'device_name' => 'nullable|string', 'app_version' => 'nullable|string',
        ]);
        $account = $login->check($request);
        $account->assertUsable();

        $token = DB::transaction(function () use ($account, $data) {
            // Khóa dòng tài khoản: hai máy đăng nhập cùng lúc không lách được giới hạn số máy
            Account::query()->whereKey($account->id)->lockForUpdate()->first();
            $device = $this->device($account, $data);
            $account->tokens()->where('device_id', $device->id)->delete();   // mỗi máy một phiên

            return Token::issue($account, Token::APP, $device);
        });

        return response()->json(['token' => $token, 'account' => $account->toApi()]);
    }

    private function device(Account $account, array $data): Device
    {
        $device = $account->devices()->where('device_id', $data['device_id'])->first();
        if (! $device) {
            $max = $account->max_devices;
            if ($max !== null && $account->devices()->count() >= $max) {
                throw new ApiException(403, 'DEVICE_LIMIT',
                    "Tài khoản đã dùng đủ $max máy. Liên hệ ".Setting::contact().' để đổi máy.');
            }
            $device = $account->devices()->make(['device_id' => $data['device_id'], 'first_seen' => now()]);
        }
        $device->fill(['device_name' => mb_substr($data['device_name'] ?? '', 0, 100),
            'app_version' => mb_substr($data['app_version'] ?? '', 0, 20), 'last_seen' => now()])->save();

        return $device;
    }

    public function me(Request $request): JsonResponse
    {
        return response()->json(['account' => $request->attributes->get('account')->toApi()]);
    }

    /** Luôn trả 204, kể cả khi phiên đã mất hay tài khoản bị khóa, để khách thoát ra được. */
    public function logout(Request $request): Response
    {
        Token::find($request->bearerToken(), Token::APP)?->delete();

        return response()->noContent();
    }
}

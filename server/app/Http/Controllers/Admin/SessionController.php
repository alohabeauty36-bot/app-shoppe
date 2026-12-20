<?php

namespace App\Http\Controllers\Admin;

use App\Exceptions\ApiException;
use App\Models\Token;
use App\Services\LoginService;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;

class SessionController
{
    public function login(Request $request, LoginService $login): JsonResponse
    {
        $account = $login->check($request);
        if (! $account->isAdmin()) {
            throw new ApiException(403, 'ADMIN_ONLY', 'Trang này chỉ dành cho tài khoản quản trị.');
        }
        $account->assertUsable();
        $account->tokens()->where('scope', Token::ADMIN)->where('expires_at', '<', now())->delete();

        return response()->json(['token' => Token::issue($account, Token::ADMIN), 'account' => $account->toApi()]);
    }

    public function logout(Request $request): Response
    {
        $request->attributes->get('token')->delete();

        return response()->noContent();
    }
}

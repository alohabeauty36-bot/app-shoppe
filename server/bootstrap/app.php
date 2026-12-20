<?php

use App\Exceptions\ApiException;
use App\Exceptions\ErrorRenderer;
use App\Http\Middleware\CheckAppVersion;
use App\Http\Middleware\TokenAuth;
use Illuminate\Foundation\Application;
use Illuminate\Foundation\Configuration\Exceptions;
use Illuminate\Foundation\Configuration\Middleware;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Route;

return Application::configure(basePath: dirname(__DIR__))
    ->withRouting(
        api: __DIR__.'/../routes/api.php',
        apiPrefix: 'v1',
        // Trang quản trị và trang cài đặt: không dùng phiên, cookie nên không cần nhóm "web"
        then: fn () => Route::group([], base_path('routes/pages.php')),
    )
    ->withMiddleware(function (Middleware $middleware): void {
        $middleware->alias(['token' => TokenAuth::class, 'app.version' => CheckAppVersion::class]);
        // Mật khẩu giữ nguyên dấu cách khách gõ
        $middleware->trimStrings(except: ['password']);
    })
    ->withExceptions(function (Exceptions $exceptions): void {
        $exceptions->dontReport(ApiException::class);
        $exceptions->render(fn (Throwable $e, Request $request) => $request->is('v1', 'v1/*')
            ? ErrorRenderer::render($e) : null);
    })
    ->create();

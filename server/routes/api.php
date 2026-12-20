<?php

use App\Http\Controllers\Admin\AccountController;
use App\Http\Controllers\Admin\BatchController;
use App\Http\Controllers\Admin\ProductController;
use App\Http\Controllers\Admin\SessionController;
use App\Http\Controllers\Admin\SettingController;
use App\Http\Controllers\AuthController;
use App\Http\Controllers\LibraryController;
use Illuminate\Support\Facades\Route;

// ---------------------------------------------------------------- app của khách (docs/API.md)
Route::get('app/latest', [LibraryController::class, 'latestApp']);
Route::post('auth/logout', [AuthController::class, 'logout']);
Route::middleware('app.version')->group(function () {
    Route::post('auth/login', [AuthController::class, 'login']);
    Route::middleware('token:app')->group(function () {
        Route::get('me', [AuthController::class, 'me']);
        Route::get('products', [LibraryController::class, 'index']);
        Route::get('products/{id}/media', [LibraryController::class, 'media']);
    });
});

// ---------------------------------------------------------------- quản trị (server/README.md)
Route::prefix('admin')->group(function () {
    Route::post('login', [SessionController::class, 'login']);
    Route::middleware('token:admin')->group(function () {
        Route::post('logout', [SessionController::class, 'logout']);

        Route::apiResource('accounts', AccountController::class);
        Route::post('accounts/{account}/renew', [AccountController::class, 'renew']);
        Route::delete('accounts/{account}/devices/{device}', [AccountController::class, 'removeDevice']);

        Route::apiResource('batches', BatchController::class)->except('show');
        Route::post('batches/{batch}/activate', [BatchController::class, 'activate']);

        Route::apiResource('products', ProductController::class);
        Route::put('products/{product}/contents/{batch}', [ProductController::class, 'contents']);
        Route::put('products/{product}/media', [ProductController::class, 'media']);
        Route::post('products/{product}/drive', [ProductController::class, 'drive']);

        Route::get('settings', [SettingController::class, 'show']);
        Route::put('settings', [SettingController::class, 'update']);
    });
});

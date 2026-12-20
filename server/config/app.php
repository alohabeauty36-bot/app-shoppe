<?php

// Chỉ ghi các mục khác mặc định của Laravel
return [
    'name' => env('APP_NAME', 'App Shoppe'),
    'env' => env('APP_ENV', 'production'),
    'debug' => (bool) env('APP_DEBUG', false),
    'url' => env('APP_URL', 'http://localhost'),
    'timezone' => 'Asia/Ho_Chi_Minh',
    'locale' => 'vi',
    'fallback_locale' => 'en',
];

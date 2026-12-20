<?php

// Chỉ dùng để đếm số lần đăng nhập sai, lưu ra file là đủ và chạy được trên mọi hosting
return [
    'default' => env('CACHE_STORE', 'file'),
    'prefix' => 'shoppe_',
];

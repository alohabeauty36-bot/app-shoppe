<?php

return [
    // Mở trang /cai-dat. Trống = tắt.
    'setup_key' => (string) env('SETUP_KEY', ''),
    'google_api_key' => (string) env('GOOGLE_API_KEY', ''),

    // Số giờ khách được dùng tạm khi app không nối được máy chủ
    'offline_hours' => 24,
    // Đăng nhập sai quá số lần này trong số phút này thì phải chờ
    'login_tries' => 5,
    'login_minutes' => 5,
    // Phiên của trang quản trị
    'admin_hours' => 12,

    // Các gói. null = không giới hạn. max_shops, max_devices là mức điền sẵn khi tạo tài khoản,
    // sau đó đổi được cho từng tài khoản.
    'plans' => [
        'standard' => ['name' => 'Thường', 'max_shops' => 3, 'max_devices' => 1,
            'max_images' => 9, 'max_videos' => 2, 'multi_content' => false],
        'vip' => ['name' => 'VIP', 'max_shops' => null, 'max_devices' => 3,
            'max_images' => null, 'max_videos' => null, 'multi_content' => true],
        'admin' => ['name' => 'Quản trị', 'max_shops' => null, 'max_devices' => null,
            'max_images' => null, 'max_videos' => null, 'multi_content' => true],
    ],

    'product_lines' => ['Trà', 'Cà phê', 'Ngũ cốc', 'Khác'],
    'name_max' => 120,
    'description_max' => 3000,
    'gallery_need' => 8,
    'file_max_bytes' => 30 * 1024 * 1024,
];

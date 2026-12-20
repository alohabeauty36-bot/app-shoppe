<?php

namespace Tests;

use App\Models\Account;
use App\Models\Batch;
use App\Models\Product;
use App\Models\ProductMedia;
use App\Models\Token;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Foundation\Testing\TestCase as BaseTestCase;
use Illuminate\Support\Facades\Hash;
use Illuminate\Testing\TestResponse;

abstract class TestCase extends BaseTestCase
{
    use RefreshDatabase;

    protected function account(string $username = 'thuong', string $plan = 'standard', array $with = []): Account
    {
        $p = config("shoppe.plans.$plan");

        return Account::query()->create(array_merge(['username' => $username, 'full_name' => 'Nguyễn Văn An',
            'plan' => $plan, 'password_hash' => Hash::make('demo1234'), 'max_shops' => $p['max_shops'],
            'max_devices' => $p['max_devices'], 'expires_at' => $plan === 'admin' ? null : now()->addDays(30)], $with));
    }

    protected function product(string $id = 'tra-hoa-cuc', int $contents = 4, int $covers = 4, int $images = 24, int $videos = 5): Product
    {
        Batch::query()->firstOrCreate(['id' => '2026-12'], ['name' => 'Đợt tháng 12/2026']);
        $product = Product::query()->create(['id' => $id, 'batch_id' => '2026-12', 'weight' => '100 g',
            'price' => 125000, 'stock' => 100, 'brand' => 'Trà Mộc Tâm', 'product_line' => 'Trà']);
        for ($i = 0; $i < $contents; $i++) {
            $product->contents()->create(['batch_id' => '2026-12', 'position' => $i, 'name' => "Trà hoa cúc số $i", 'description' => "Mô tả $i"]);
        }
        foreach (array_combine(ProductMedia::KINDS, [$covers, $images, $videos]) as $kind => $n) {
            for ($i = 1; $i <= $n; $i++) {
                $product->media()->create(['kind' => $kind, 'source' => 'manual', 'media_key' => "$id-$kind-$i",
                    'name' => "$kind-$i", 'url' => "https://anh.vn/$id/$kind-$i", 'position' => $i]);
            }
        }

        return $product;
    }

    protected function login(string $username = 'thuong', string $device = 'may-1', string $password = 'demo1234'): TestResponse
    {
        return $this->postJson('/v1/auth/login', ['username' => $username, 'password' => $password,
            'device_id' => $device, 'device_name' => 'PC', 'app_version' => '0.18.0']);
    }

    protected function assertApiError(TestResponse $res, int $status, string $code): void
    {
        $res->assertStatus($status)->assertJsonPath('error.code', $code);
        $this->assertNotSame('', $res->json('error.message'));
    }

    protected function adminHeaders(): array
    {
        $admin = Account::query()->firstWhere('username', 'chu') ?? $this->account('chu', 'admin');

        return ['Authorization' => 'Bearer '.Token::issue($admin, Token::ADMIN)];
    }
}

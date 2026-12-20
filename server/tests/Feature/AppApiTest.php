<?php

namespace Tests\Feature;

use App\Models\Setting;
use App\Models\Token;
use Tests\TestCase;

/** Các API app gọi, theo danh sách kiểm tra cuối docs/API.md. */
class AppApiTest extends TestCase
{
    public function test_dang_nhap_tra_dung_cau_truc(): void
    {
        $this->account(with: ['expires_at' => '2027-01-31 23:59:59']);
        $this->travelTo('2026-12-20 10:00:00');
        $res = $this->login(' THUONG ')->assertOk()->assertJson(['account' => ['username' => 'thuong',
            'plan' => 'standard', 'plan_name' => 'Thường', 'expires_at' => '2027-01-31T23:59:59+07:00', 'offline_hours' => 24,
            'limits' => ['max_shops' => 3, 'max_images' => 9, 'max_videos' => 2, 'multi_content' => false]]]);
        $this->assertIsString($res->json('account.id'));
        $this->assertDatabaseMissing('tokens', ['token_hash' => $res->json('token')]);

        $this->withToken($res->json('token'))->getJson('/v1/me')->assertOk()
            ->assertExactJson(['account' => $res->json('account')]);
    }

    public function test_goi_vip_khong_gioi_han(): void
    {
        $this->account('vip', 'vip');
        $limits = $this->login('vip')->assertOk()->json('account.limits');
        $this->assertSame(['max_shops' => null, 'max_images' => null, 'max_videos' => null, 'multi_content' => true], $limits);
    }

    public function test_sai_mat_khau_roi_bi_chan(): void
    {
        $this->account();
        $this->assertApiError($this->login('khong-co'), 401, 'INVALID_CREDENTIALS');
        for ($i = 0; $i < 5; $i++) {
            $this->assertApiError($this->login(password: 'sai'), 401, 'INVALID_CREDENTIALS');
        }
        $this->assertApiError($this->login(), 429, 'RATE_LIMITED');
        $this->travel(6)->minutes();
        $this->login()->assertOk();
    }

    public function test_khoa_va_het_han_chan_ca_dang_nhap_va_me(): void
    {
        $account = $this->account();
        $token = $this->login()->json('token');
        foreach ([['locked' => true, 'ACCOUNT_LOCKED'], ['expires_at' => now()->subMinute(), 'ACCOUNT_EXPIRED']] as $case) {
            $code = array_pop($case);
            $account->update($case + ['locked' => false, 'expires_at' => null]);
            $this->assertApiError($this->login(), 403, $code);
            $this->assertApiError($this->withToken($token)->getJson('/v1/me'), 403, $code);
        }
        $account->update(['expires_at' => null]);
        $this->withToken($token)->getJson('/v1/me')->assertOk();
    }

    public function test_gioi_han_so_may(): void
    {
        $account = $this->account();
        $first = $this->login(device: 'may-1')->assertOk()->json('token');
        $second = $this->login(device: 'may-1')->assertOk()->json('token');     // cùng máy đăng nhập lại
        $this->assertApiError($this->login(device: 'may-2'), 403, 'DEVICE_LIMIT');
        $this->assertApiError($this->withToken($first)->getJson('/v1/me'), 401, 'TOKEN_INVALID');

        $account->devices()->first()->delete();
        $this->assertApiError($this->withToken($second)->getJson('/v1/me'), 401, 'TOKEN_INVALID');
        $this->login(device: 'may-2')->assertOk();
    }

    public function test_dang_xuat(): void
    {
        $account = $this->account();
        $token = $this->login()->json('token');
        $account->update(['locked' => true]);       // bị khóa vẫn đăng xuất được
        $this->withToken($token)->postJson('/v1/auth/logout')->assertNoContent();
        $account->update(['locked' => false]);
        $this->assertApiError($this->withToken($token)->getJson('/v1/me'), 401, 'TOKEN_INVALID');
        $this->assertSame(1, $account->devices()->count());
    }

    public function test_kho_goi_thuong_bi_cat(): void
    {
        $this->account();
        $this->product();
        $this->withToken($this->login()->json('token'));
        $item = $this->getJson('/v1/products?page=1&per_page=100')->assertOk()
            ->assertJson(['page' => 1, 'total_pages' => 1])->json('items.0');
        $this->assertCount(1, $item['contents']);
        $this->assertSame(['covers' => 1, 'images' => 8, 'videos' => 2], $item['media_counts']);
        $this->assertSame(['id' => '2026-12', 'name' => 'Đợt tháng 12/2026'], $item['batch']);
        $this->assertSame(125000, $item['price']);

        $media = $this->getJson('/v1/products/tra-hoa-cuc/media')->assertOk()->json();
        $this->assertSame([1, 8, 2], [count($media['covers']), count($media['images']), count($media['videos'])]);
        $this->assertStringNotContainsString('image-9', json_encode($media));
    }

    public function test_kho_goi_vip_du_het_va_chi_dot_dang_dung(): void
    {
        $this->account('vip', 'vip');
        $p = $this->product();
        \App\Models\Batch::query()->create(['id' => 'cu', 'name' => 'Cũ']);
        $p->contents()->create(['batch_id' => 'cu', 'position' => 0, 'name' => 'Tên cũ', 'description' => 'x']);
        $this->withToken($this->login('vip')->json('token'));
        $item = $this->getJson('/v1/products')->json('items.0');
        $this->assertCount(4, $item['contents']);
        $this->assertSame(['covers' => 4, 'images' => 24, 'videos' => 5], $item['media_counts']);
        $this->assertCount(24, $this->getJson('/v1/products/tra-hoa-cuc/media')->json('images'));
    }

    public function test_phan_trang_va_san_pham_an(): void
    {
        $this->account();
        $this->product('a');
        $this->product('b');
        $this->product('c', contents: 0);       // chưa có tên
        $this->product('d')->update(['active' => false]);
        $this->withToken($this->login()->json('token'));
        $this->getJson('/v1/products?page=2&per_page=1')->assertJson(['page' => 2, 'total_pages' => 2])
            ->assertJsonPath('items.0.id', 'b')->assertJsonCount(1, 'items');
        foreach (['c', 'd', 'khong-co'] as $id) {
            $this->assertApiError($this->getJson("/v1/products/$id/media"), 404, 'NOT_FOUND');
        }
    }

    public function test_bat_buoc_len_ban_moi(): void
    {
        $this->account();
        $this->getJson('/v1/app/latest')->assertOk()->assertJson(['version' => '', 'notes' => []]);
        Setting::put(['app_version' => '0.19.0', 'app_url' => 'https://tai.vn/a.zip', 'app_sha256' => str_repeat('a', 64),
            'app_notes' => "Thêm A\n\nSửa B", 'min_version' => '0.18.5']);
        $this->getJson('/v1/app/latest')->assertJson(['version' => '0.19.0', 'notes' => ['Thêm A', 'Sửa B']]);
        $res = $this->withHeader('X-App-Version', '0.18.0')->login();
        $this->assertApiError($res, 426, 'APP_OUTDATED');
        $res->assertJsonPath('error.url', 'https://tai.vn/a.zip');
        $this->withHeader('X-App-Version', '0.18.10')->login()->assertOk();
    }

    public function test_loi_luon_la_json(): void
    {
        $this->assertApiError($this->get('/v1/khong-co'), 404, 'NOT_FOUND');
        $this->assertApiError($this->get('/v1/me'), 401, 'TOKEN_INVALID');
        $this->assertApiError($this->get('/v1/auth/login'), 405, 'METHOD_NOT_ALLOWED');
        $this->assertApiError($this->postJson('/v1/auth/login', []), 422, 'INVALID_INPUT');
        $this->assertApiError($this->postJson('/v1/auth/login', ['username' => ['a'], 'password' => 'b', 'device_id' => 'c']), 422, 'INVALID_INPUT');
    }

    public function test_phien_app_khong_vao_duoc_quan_tri(): void
    {
        $admin = $this->account('chu', 'admin');
        $app = $this->login('chu')->json('token');
        $this->assertApiError($this->withToken($app)->getJson('/v1/admin/accounts'), 401, 'TOKEN_INVALID');
        $this->assertApiError($this->withToken(Token::issue($admin, Token::ADMIN))->getJson('/v1/me'), 401, 'TOKEN_INVALID');
    }
}

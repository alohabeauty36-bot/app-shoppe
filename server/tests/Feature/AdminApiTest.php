<?php

namespace Tests\Feature;

use App\Models\Account;
use App\Models\Product;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

class AdminApiTest extends TestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        $this->withHeaders($this->adminHeaders());
    }

    public function test_chi_quan_tri_dang_nhap_duoc(): void
    {
        $this->account('vip', 'vip');
        $this->assertApiError($this->postJson('/v1/admin/login', ['username' => 'vip', 'password' => 'demo1234']), 403, 'ADMIN_ONLY');
        $token = $this->postJson('/v1/admin/login', ['username' => 'chu', 'password' => 'demo1234'])->assertOk()->json('token');
        $this->withToken($token)->getJson('/v1/admin/accounts')->assertOk();
        $this->travel(13)->hours();
        $this->assertApiError($this->getJson('/v1/admin/accounts'), 401, 'TOKEN_INVALID');
    }

    public function test_tao_gia_han_khoa_tai_khoan(): void
    {
        $this->travelTo('2026-12-20 10:00:00');
        $id = $this->postJson('/v1/admin/accounts', ['username' => 'Khach@Gmail.com', 'password' => 'matkhau1',
            'plan' => 'standard', 'expires_at' => '2027-01-31'])->assertCreated()
            ->assertJson(['username' => 'khach@gmail.com', 'limits' => ['max_shops' => 3], 'max_devices' => 1,
                'expires_at' => '2027-01-31T23:59:59+07:00'])->json('id');
        $this->postJson("/v1/admin/accounts/$id/renew", ['months' => 1])
            ->assertJsonPath('expires_at', '2027-02-28T23:59:59+07:00');
        $this->travelTo('2027-05-10 08:00:00');     // hết hạn lâu rồi thì tính từ hôm nay
        $this->withHeaders($this->adminHeaders())->postJson("/v1/admin/accounts/$id/renew", ['months' => 3])
            ->assertJsonPath('expires_at', '2027-08-10T23:59:59+07:00');

        $this->patchJson("/v1/admin/accounts/$id", ['plan' => 'vip'])->assertOk()
            ->assertJson(['limits' => ['max_shops' => null], 'max_devices' => 3]);
        $this->patchJson("/v1/admin/accounts/$id", ['plan' => 'standard', 'max_shops' => 10])
            ->assertJson(['limits' => ['max_shops' => 10], 'max_devices' => 1]);

        $token = $this->login('khach@gmail.com', password: 'matkhau1')->assertOk()->json('token');
        $this->patchJson("/v1/admin/accounts/$id", ['password' => 'matkhau2'])->assertOk();
        $this->withToken($token);
        $this->assertApiError($this->getJson('/v1/me'), 401, 'TOKEN_INVALID');
        $this->login('khach@gmail.com', password: 'matkhau2')->assertOk();
    }

    public function test_tao_tai_khoan_sai_thi_bao_ro(): void
    {
        $this->account();
        $this->assertApiError($res = $this->postJson('/v1/admin/accounts', ['username' => 'thuong', 'password' => 'matkhau1', 'plan' => 'vip']), 422, 'INVALID_INPUT');
        $this->assertSame('Tên đăng nhập đã có, hãy dùng tên khác.', $res->json('error.message'));
        $this->assertApiError($this->postJson('/v1/admin/accounts', ['username' => 'có dấu', 'password' => 'matkhau1', 'plan' => 'vip']), 422, 'INVALID_INPUT');
        $this->assertApiError($this->postJson('/v1/admin/accounts', ['username' => 'a', 'password' => '123', 'plan' => 'vip']), 422, 'INVALID_INPUT');
    }

    public function test_khong_tu_khoa_minh(): void
    {
        $id = Account::query()->firstWhere('username', 'chu')->id;
        $this->assertApiError($this->patchJson("/v1/admin/accounts/$id", ['locked' => true]), 422, 'INVALID_INPUT');
        $this->assertApiError($this->patchJson("/v1/admin/accounts/$id", ['plan' => 'vip']), 422, 'INVALID_INPUT');
        $this->assertApiError($this->deleteJson("/v1/admin/accounts/$id"), 422, 'INVALID_INPUT');
    }

    public function test_xoa_may_cu(): void
    {
        $account = $this->account();
        $other = $this->account('khac');
        $this->login(device: '5f0c9a3be1d2')->assertOk();
        $device = $this->getJson("/v1/admin/accounts/$account->id")->assertJsonPath('devices.0.code', '5F0C-9A3B')->json('devices.0.id');
        $this->assertApiError($this->deleteJson("/v1/admin/accounts/$other->id/devices/$device"), 404, 'NOT_FOUND');
        $this->deleteJson("/v1/admin/accounts/$account->id/devices/$device")->assertNoContent();
        $this->login(device: 'may-moi')->assertOk();
    }

    public function test_san_pham_noi_dung_va_dot(): void
    {
        foreach (['2026-12', '2027-01'] as $batch) {
            $this->postJson('/v1/admin/batches', ['id' => $batch, 'name' => "Đợt $batch"])->assertCreated();
        }
        $this->assertApiError($this->postJson('/v1/admin/products', ['id' => 'Trà gừng', 'weight' => '100 g']), 422, 'INVALID_INPUT');
        $this->assertApiError($this->postJson('/v1/admin/products', ['id' => 'tra-gung', 'weight' => 'nhẹ']), 422, 'INVALID_INPUT');
        $this->postJson('/v1/admin/products', ['id' => 'tra-gung', 'weight' => '0,5 kg', 'size' => '10 x 15 x 5', 'price' => 99000,
            'product_line' => 'Trà'])->assertCreated()->assertJsonPath('problems.0', 'Chưa chọn đợt nội dung');

        $this->putJson('/v1/admin/products/tra-gung/contents/2026-12', ['contents' => [['name' => 'Trà gừng A', 'description' => 'Mô tả'],
            ['name' => 'Trà gừng B', 'description' => 'Mô tả']]])->assertOk()->assertJsonPath('batch_id', '2026-12')->assertJsonPath('contents_count', 2);
        $this->putJson('/v1/admin/products/tra-gung/contents/2027-01', ['contents' => [['name' => 'Trà gừng tết', 'description' => 'Mô tả']]])
            ->assertJsonPath('batch_id', '2026-12')->assertJsonPath('contents.2027-01.0.name', 'Trà gừng tết');
        $this->assertApiError($this->putJson('/v1/admin/products/tra-gung/contents/2027-01', ['contents' => [['name' => str_repeat('a', 121), 'description' => 'x']]]), 422, 'INVALID_INPUT');

        $this->postJson('/v1/admin/batches/2027-01/activate')->assertExactJson(['products' => 1]);
        $this->getJson('/v1/admin/products?q=tết')->assertJsonPath('items.0.name', 'Trà gừng tết');
        $this->assertApiError($this->deleteJson('/v1/admin/batches/2027-01'), 422, 'INVALID_INPUT');
        $this->deleteJson('/v1/admin/batches/2026-12')->assertNoContent();
    }

    public function test_do_dai_theo_mau_nhieu_cach_viet(): void
    {
        $this->assertSame(mb_strlen('Trà thảo mộc Mộc Tâm ba mươi túi lọc'),
            Product::longest('{Trà|Trà thảo mộc} Mộc Tâm {hộp 30 gói|{30|ba mươi} túi lọc}'));
        $this->assertSame(5, Product::longest('a{b}c'));
    }

    public function test_dan_link_anh(): void
    {
        $this->product('tra', covers: 0, images: 0, videos: 0);
        $drive = 'https://drive.google.com/file/d/1AbCxyz_0123456/view?usp=sharing';
        $this->putJson('/v1/admin/products/tra/media', ['covers' => [$drive, $drive], 'images' => ['https://anh.vn/1.jpg'], 'videos' => []])
            ->assertOk()->assertJsonPath('media_counts', ['covers' => 1, 'images' => 1, 'videos' => 0])
            ->assertJsonPath('media.covers.0.url', 'https://drive.google.com/file/d/1AbCxyz_0123456/view');
        foreach (['http://anh.vn/1.jpg', 'https://drive.google.com/drive/folders/1AbCxyz_0123456', 'abc'] as $bad) {
            $this->assertApiError($this->putJson('/v1/admin/products/tra/media', ['covers' => [$bad], 'images' => [], 'videos' => []]), 422, 'INVALID_INPUT');
        }
    }

    public function test_doc_thu_muc_google_drive(): void
    {
        config(['shoppe.google_api_key' => 'khoa-thu']);
        $this->product('tra', covers: 0, images: 1, videos: 0);
        $this->patchJson('/v1/admin/products/tra', ['drive_folder' => 'https://drive.google.com/drive/folders/THUMUC_goc_01?usp=sharing'])
            ->assertJsonPath('drive_folder_id', 'THUMUC_goc_01');
        $folder = fn ($id, $name) => ['id' => $id, 'name' => $name, 'mimeType' => 'application/vnd.google-apps.folder'];
        $file = fn ($id, $name, $type = 'image/jpeg', $size = 1000, $more = []) => ['id' => $id, 'name' => $name, 'mimeType' => $type, 'size' => (string) $size] + $more;
        $tree = [
            'THUMUC_goc_01' => [$folder('c', 'Ảnh đại diện'), $folder('i', 'anh-san-pham'), $folder('v', 'video')],
            'c' => [$file('c1', 'bia.jpg', more: ['resourceKey' => '0-abc'])],
            'i' => [$file('i10', 'anh-10.jpg'), $file('i2', 'anh-2.png', 'image/png'), $file('x1', 'ghi-chu.txt', 'text/plain'), $file('x2', 'to.jpg', size: 31 * 1024 * 1024)],
            'v' => [$file('v1', 'v.mp4', 'video/mp4')],
        ];
        Http::fake(function ($req) use (&$tree) {
            $this->assertSame(['khoa-thu'], $req->header('X-Goog-Api-Key'));
            $this->assertStringNotContainsString('khoa-thu', $req->url());
            preg_match("/'(.+)' in parents/", $req['q'], $m);

            return $tree === null ? Http::response(['error' => ['message' => 'File not found']], 404) : Http::response(['files' => $tree[$m[1]]]);
        });
        $res = $this->postJson('/v1/admin/products/tra/drive')->assertOk()
            ->assertJsonPath('media_counts', ['covers' => 1, 'images' => 3, 'videos' => 1])
            ->assertJsonPath('media.covers.0.url', 'https://drive.google.com/file/d/c1/view?resourcekey=0-abc');
        $this->assertCount(2, $res->json('skipped'));
        $names = collect($res->json('media.images'))->where('source', 'drive')->pluck('name')->all();
        $this->assertSame(['anh-2.png', 'anh-10.jpg'], $names);

        $tree = null;       // thư mục bị tắt chia sẻ: báo lỗi, giữ nguyên ảnh cũ
        $this->assertApiError($this->postJson('/v1/admin/products/tra/drive'), 502, 'DRIVE_ERROR');
        $this->getJson('/v1/admin/products/tra')->assertJsonPath('media_counts.images', 3);
        $this->artisan('kho:dong-bo')->assertFailed();
    }

    public function test_cai_dat_ban_moi(): void
    {
        $this->assertApiError($this->putJson('/v1/admin/settings', ['app_version' => '0.19.0']), 422, 'INVALID_INPUT');
        $this->assertApiError($this->putJson('/v1/admin/settings', ['min_version' => '0.19.0']), 422, 'INVALID_INPUT');
        $this->putJson('/v1/admin/settings', ['app_version' => '0.19.0', 'app_url' => 'https://tai.vn/a.zip', 'app_sha256' => str_repeat('AB', 32),
            'min_version' => '0.19.0', 'contact' => 'Zalo 0900'])->assertOk()->assertJsonPath('app_sha256', str_repeat('ab', 32));
        $this->assertNotNull($this->getJson('/v1/app/latest')->json('published_at'));
        $this->account(with: ['locked' => true]);
        $this->assertStringContainsString('Zalo 0900', $this->withoutHeader('X-App-Version')->login()->json('error.message'));
    }
}

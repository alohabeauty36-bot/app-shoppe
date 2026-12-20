<?php

namespace App\Console\Commands;

use App\Exceptions\ApiException;
use App\Models\Product;
use App\Services\DriveSync;
use Illuminate\Console\Command;

/** Đặt Cron Job trên hosting chạy lệnh này mỗi giờ. */
class SyncDrive extends Command
{
    protected $signature = 'kho:dong-bo {id? : Mã một sản phẩm, bỏ trống là tất cả}';

    protected $description = 'Đọc lại danh sách ảnh, video từ Google Drive';

    public function handle(DriveSync $drive): int
    {
        $failed = 0;
        $query = Product::query()->where('drive_folder_id', '!=', '')
            ->when($this->argument('id'), fn ($q, $id) => $q->whereKey($id));
        foreach ($query->orderBy('id')->get() as $product) {
            try {
                $skipped = $drive->sync($product);
                $this->line("$product->id: xong".($skipped ? ', bỏ qua '.implode('; ', $skipped) : ''));
            } catch (ApiException $e) {
                $failed++;
                $this->error("$product->id: ".$e->getMessage());
            }
        }

        return $failed ? self::FAILURE : self::SUCCESS;
    }
}

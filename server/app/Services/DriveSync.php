<?php

namespace App\Services;

use App\Exceptions\ApiException;
use App\Models\Product;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Str;

/**
 * Đọc danh sách ảnh, video trong thư mục Google Drive của sản phẩm:
 * thư mục sản phẩm / anh-dai-dien, anh-san-pham, video. Chỉ lấy danh sách, không tải file về máy chủ.
 */
class DriveSync
{
    private const URL = 'https://www.googleapis.com/drive/v3/files';

    private const FOLDERS = ['anh-dai-dien' => 'cover', 'anh-san-pham' => 'image', 'video' => 'video'];

    private const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp'];

    private const FOLDER_TYPE = 'application/vnd.google-apps.folder';

    /**
     * Lỗi giữa chừng thì giữ nguyên danh sách cũ, chỉ ghi lỗi lại để trang quản trị hiện.
     *
     * @return list<string> các file bị bỏ qua kèm lý do
     */
    public function sync(Product $product): array
    {
        if ($product->drive_folder_id === '') {
            throw ApiException::invalid('Sản phẩm chưa có thư mục Google Drive.');
        }
        try {
            [$rows, $skipped] = $this->read($product->drive_folder_id);
        } catch (ApiException $e) {
            $product->update(['drive_error' => mb_substr('Google Drive: '.$e->getMessage(), 0, 500)]);
            throw $e;
        }
        DB::transaction(function () use ($product, $rows) {
            $manual = $product->media()->where('source', 'manual')->get()->map(fn ($m) => "$m->kind|$m->media_key")->all();
            $product->media()->where('source', 'drive')->delete();
            foreach ($rows as $row) {
                if (! in_array("{$row['kind']}|{$row['media_key']}", $manual, true)) {
                    $product->media()->create($row);
                }
            }
            $product->update(['drive_synced_at' => now(), 'drive_error' => '']);
        });

        return $skipped;
    }

    private function read(string $folderId): array
    {
        $found = [];
        foreach ($this->list($folderId) as $item) {
            $kind = self::FOLDERS[Str::slug($item['name'])] ?? null;
            if ($kind && $item['mimeType'] === self::FOLDER_TYPE) {
                $found[$kind] = $item['id'];
            }
        }
        $missing = array_keys(array_diff_key(array_flip(self::FOLDERS), $found, ['video' => 1]));
        if ($missing) {
            $names = implode(', ', array_intersect_key(array_flip(self::FOLDERS), array_flip($missing)));
            throw ApiException::invalid("Không thấy thư mục con $names. Kiểm tra tên thư mục, và thư mục đã chia sẻ "
                .'"Bất kỳ ai có đường liên kết" chưa.');
        }

        $rows = $skipped = [];
        foreach ($found as $kind => $id) {
            $files = $this->list($id);
            usort($files, fn ($a, $b) => strnatcasecmp($a['name'], $b['name']));
            foreach ($files as $i => $file) {
                if ($reason = $this->unusable($kind, $file)) {
                    $skipped[] = "{$file['name']}: $reason";

                    continue;
                }
                $rows[] = ['kind' => $kind, 'source' => 'drive', 'media_key' => $file['id'],
                    'name' => mb_substr($file['name'], 0, 255), 'size' => $file['size'] ?? null, 'position' => $i,
                    'url' => MediaLink::driveUrl($file['id'], $file['resourceKey'] ?? '')];
            }
        }

        return [$rows, $skipped];
    }

    private function unusable(string $kind, array $file): string
    {
        $types = $kind === 'video' ? ['video/mp4'] : self::IMAGE_TYPES;
        if (! in_array($file['mimeType'], $types, true)) {
            return $kind === 'video' ? 'không phải video MP4' : 'không phải ảnh JPG, PNG, WEBP';
        }

        return ($file['size'] ?? 0) > config('shoppe.file_max_bytes') ? 'nặng quá 30 MB' : '';
    }

    private function list(string $folderId): array
    {
        $key = config('shoppe.google_api_key');
        if ($key === '') {
            throw ApiException::invalid('Máy chủ chưa có khóa Google. Điền GOOGLE_API_KEY trong file .env (xem README.md).');
        }
        $files = [];
        $page = null;
        do {
            try {
                // Khóa đi trong header để không lọt vào log kèm địa chỉ
                $res = Http::withHeaders(['X-Goog-Api-Key' => $key])->acceptJson()->timeout(20)->get(self::URL, array_filter([
                    'q' => "'$folderId' in parents and trashed = false",
                    'fields' => 'nextPageToken, files(id, name, mimeType, size, resourceKey)',
                    'pageSize' => 1000, 'pageToken' => $page,
                    'supportsAllDrives' => 'true', 'includeItemsFromAllDrives' => 'true',
                ]));
            } catch (ConnectionException) {
                throw new ApiException(502, 'DRIVE_ERROR', 'Không kết nối được Google Drive. Thử lại sau ít phút.');
            }
            if ($res->failed()) {
                throw $this->error($res->status(), (string) $res->json('error.message'));
            }
            array_push($files, ...($res->json('files') ?? []));
            $page = $res->json('nextPageToken');
        } while ($page);

        return $files;
    }

    private function error(int $status, string $detail): ApiException
    {
        $message = match (true) {
            $status === 404 => 'Không mở được thư mục. Chia sẻ thư mục ở chế độ "Bất kỳ ai có đường liên kết: Người xem".',
            $status === 400 && str_contains($detail, 'API key') => 'GOOGLE_API_KEY trong file .env không đúng.',
            $status === 403 => "Google từ chối. Kiểm tra đã bật Google Drive API cho khóa chưa. ($detail)",
            $status === 429 => 'Google báo hỏi quá nhiều lần. Thử lại sau ít phút.',
            default => "Google Drive báo lỗi $status. ($detail)",
        };

        return new ApiException(502, 'DRIVE_ERROR', $message);
    }
}

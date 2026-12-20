<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use Illuminate\Database\Eloquent\Relations\HasMany;
use Illuminate\Support\Collection;

class Product extends Model
{
    public const TEXT_FIELDS = ['ingredients', 'pack_spec', 'weight', 'size', 'sku', 'brand', 'origin', 'shelf_life',
        'maker_name', 'maker_address', 'product_line', 'category'];

    public $incrementing = false;

    protected $keyType = 'string';

    protected $guarded = [];

    protected $attributes = ['active' => true, 'drive_folder_id' => '', 'drive_error' => ''];

    protected $casts = ['active' => 'boolean', 'price' => 'integer', 'stock' => 'integer',
        'drive_synced_at' => 'datetime'];

    public function batch(): BelongsTo
    {
        return $this->belongsTo(Batch::class);
    }

    public function contents(): HasMany
    {
        return $this->hasMany(ProductContent::class)->orderBy('position');
    }

    public function media(): HasMany
    {
        return $this->hasMany(ProductMedia::class)->orderBy('position')->orderBy('id');
    }

    /** Sản phẩm gửi được cho app: đang bán và đợt đang dùng có tên, mô tả. */
    public function scopeReady(Builder $q): void
    {
        $q->where('active', true)->whereHas('contents',
            fn (Builder $c) => $c->whereColumn('product_contents.batch_id', 'products.batch_id'));
    }

    public function scopeWithMediaCounts(Builder $q): void
    {
        $q->withCount(array_combine(
            array_map(fn ($k) => "media as {$k}_count", array_keys(ProductMedia::KINDS)),
            array_map(fn ($kind) => fn (Builder $m) => $m->where('kind', $kind), ProductMedia::KINDS)));
    }

    public function currentContents(): Collection
    {
        return $this->contents->where('batch_id', $this->batch_id)->values();
    }

    /** Một dòng của GET /products, đã cắt theo gói của tài khoản. */
    public function toApi(Account $account): array
    {
        $plan = $account->plan();
        $contents = $this->currentContents();
        if (! $plan['multi_content']) {
            $contents = $contents->take(1);
        }
        $out = [
            'id' => $this->id,
            'batch' => ['id' => $this->batch_id, 'name' => $this->batch->name],
            'contents' => $contents->map->only(['name', 'description'])->all(),
            'media_counts' => self::cut($plan, $this->covers_count, $this->images_count, $this->videos_count),
            'price' => $this->price,
            'stock' => $this->stock,
        ];
        foreach (self::TEXT_FIELDS as $field) {
            $out[$field] = (string) $this->$field;
        }

        return $out;
    }

    /** GET /products/{id}/media: chỉ gửi đúng số link mà gói được dùng. */
    public function mediaToApi(Account $account): array
    {
        $byKind = $this->media->groupBy('kind');
        $cut = self::cut($account->plan(), ...array_map(
            fn ($kind) => $byKind->get($kind, collect())->count(), array_values(ProductMedia::KINDS)));
        $out = [];
        foreach (ProductMedia::KINDS as $key => $kind) {
            $out[$key] = $byKind->get($kind, collect())->take($cut[$key])
                ->map(fn ($m) => ['id' => $m->media_key, 'name' => $m->name, 'url' => $m->url])->values()->all();
        }

        return $out;
    }

    /** Số ảnh, video tài khoản được thấy. max_images tính cả ảnh đại diện. */
    private static function cut(array $plan, int $covers, int $images, int $videos): array
    {
        if ($plan['max_images'] !== null) {
            $covers = min(1, $covers);
            $images = min($plan['max_images'] - $covers, $images);
        }

        return ['covers' => $covers, 'images' => $images,
            'videos' => $plan['max_videos'] === null ? $videos : min($plan['max_videos'], $videos)];
    }

    /** Những thứ còn thiếu để khách đăng được, hiện ở trang quản trị. */
    public function problems(): array
    {
        $need = config('shoppe.gallery_need');
        $contents = $this->currentContents();
        $out = [];
        if ($this->batch_id === null) {
            $out[] = 'Chưa chọn đợt nội dung';
        } elseif ($contents->isEmpty()) {
            $out[] = 'Đợt đang dùng chưa có tên, mô tả';
        }
        foreach ($contents as $i => $c) {
            if ($error = $this->contentProblem($c->name, $c->description)) {
                $out[] = 'Bộ '.($i + 1).": $error";
            }
        }
        if (! $this->covers_count) {
            $out[] = 'Chưa có ảnh đại diện';
        }
        if ($this->images_count < $need) {
            $out[] = "Có {$this->images_count} ảnh sản phẩm, cần ít nhất $need";
        }
        if ($this->drive_error !== '') {
            $out[] = $this->drive_error;
        }

        return $out;
    }

    /** Kiểm tra độ dài như app: tên, và mô tả cộng thành phần, quy cách. */
    public function contentProblem(string $name, string $description): string
    {
        $nameMax = config('shoppe.name_max');
        $descMax = config('shoppe.description_max');
        if (($n = self::longest($name)) > $nameMax) {
            return "tên dài $n ký tự, tối đa $nameMax";
        }
        $extra = array_filter([
            trim((string) $this->ingredients) === '' ? '' : 'Thành phần: '.trim($this->ingredients),
            trim((string) $this->pack_spec) === '' ? '' : 'Quy cách: '.trim($this->pack_spec)]);
        $full = implode("\n\n", array_filter([trim($description), implode("\n", $extra)]));
        if (($n = self::longest($full)) > $descMax) {
            return "mô tả cộng thành phần, quy cách dài $n ký tự, tối đa ".number_format($descMax, 0, ',', '.');
        }

        return '';
    }

    /** Độ dài cách viết dài nhất của mẫu {a|b} (xem app_shoppe/variants.py). */
    public static function longest(string $text): int
    {
        $text = str_replace("\r\n", "\n", $text);
        do {
            $text = preg_replace_callback('/\{([^{}]*\|[^{}]*)\}/u', fn ($m) => collect(explode('|', $m[1]))
                ->sortByDesc(fn (string $v) => mb_strlen($v))->first(), $text, -1, $count);
        } while ($count);

        return mb_strlen($text);
    }
}

<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('accounts', function (Blueprint $t) {
            $t->id();
            $t->string('username', 100)->unique();
            $t->string('password_hash');
            $t->string('full_name', 150)->default('');
            $t->string('plan', 20)->default('standard');
            $t->unsignedInteger('max_shops')->nullable();       // null = không giới hạn
            $t->unsignedInteger('max_devices')->nullable();
            $t->dateTime('expires_at')->nullable();             // null = không có hạn
            $t->boolean('locked')->default(false);
            $t->string('note', 1000)->default('');
            $t->dateTimes();
        });

        Schema::create('devices', function (Blueprint $t) {
            $t->id();
            $t->foreignId('account_id')->constrained()->cascadeOnDelete();
            $t->string('device_id', 64);
            $t->string('device_name', 100)->default('');
            $t->string('app_version', 20)->default('');
            $t->dateTime('first_seen');
            $t->dateTime('last_seen');
            $t->unique(['account_id', 'device_id']);
        });

        Schema::create('tokens', function (Blueprint $t) {
            $t->id();
            $t->foreignId('account_id')->constrained()->cascadeOnDelete();
            $t->foreignId('device_id')->nullable()->constrained()->cascadeOnDelete();
            $t->string('scope', 10);                            // app | admin
            $t->char('token_hash', 64)->unique();
            $t->dateTime('created_at');
            $t->dateTime('expires_at')->nullable();
        });

        Schema::create('batches', function (Blueprint $t) {
            $t->string('id', 50)->primary();
            $t->string('name', 150);
            $t->dateTimes();
        });

        Schema::create('products', function (Blueprint $t) {
            $t->string('id', 100)->primary();
            $t->string('batch_id', 50)->nullable();             // đợt nội dung đang dùng
            $t->boolean('active')->default(true);
            $t->string('weight', 50);
            $t->string('size', 100)->default('');
            $t->text('ingredients')->nullable();
            $t->string('pack_spec', 255)->default('');
            $t->unsignedBigInteger('price')->nullable();
            $t->unsignedInteger('stock')->nullable();
            $t->string('sku', 100)->default('');
            $t->string('brand', 100)->default('');
            $t->string('origin', 100)->default('');
            $t->string('shelf_life', 50)->default('');
            $t->string('maker_name', 150)->default('');
            $t->string('maker_address', 255)->default('');
            $t->string('product_line', 20)->default('');
            $t->string('category', 255)->default('');
            $t->string('drive_folder_id', 100)->default('');
            $t->dateTime('drive_synced_at')->nullable();
            $t->string('drive_error', 500)->default('');
            $t->dateTimes();
            $t->foreign('batch_id')->references('id')->on('batches')->restrictOnDelete();
        });

        Schema::create('product_contents', function (Blueprint $t) {
            $t->id();
            $t->string('product_id', 100);
            $t->string('batch_id', 50);
            $t->unsignedInteger('position');
            $t->string('name', 500);
            $t->text('description');
            $t->unique(['product_id', 'batch_id', 'position']);
            $t->foreign('product_id')->references('id')->on('products')->cascadeOnDelete();
            $t->foreign('batch_id')->references('id')->on('batches')->cascadeOnDelete();
        });

        Schema::create('product_media', function (Blueprint $t) {
            $t->id();
            $t->string('product_id', 100);
            $t->string('kind', 10);                             // cover | image | video
            $t->string('source', 10);                           // drive: đọc từ thư mục | manual: dán link
            $t->string('media_key', 100)->collation('utf8mb4_bin'); // mã file Drive phân biệt hoa thường
            $t->string('name', 255)->default('');
            $t->string('url', 1000);
            $t->unsignedBigInteger('size')->nullable();
            $t->unsignedInteger('position');
            $t->unique(['product_id', 'kind', 'media_key']);
            $t->foreign('product_id')->references('id')->on('products')->cascadeOnDelete();
        });

        Schema::create('settings', function (Blueprint $t) {
            $t->string('name', 50)->primary();
            $t->text('value')->nullable();
        });
    }

    public function down(): void
    {
        foreach (['settings', 'product_media', 'product_contents', 'products', 'batches', 'tokens', 'devices',
            'accounts'] as $table) {
            Schema::dropIfExists($table);
        }
    }
};

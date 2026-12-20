<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;

class ProductMedia extends Model
{
    public const KINDS = ['covers' => 'cover', 'images' => 'image', 'videos' => 'video'];

    public $timestamps = false;

    protected $table = 'product_media';

    protected $guarded = ['id'];
}

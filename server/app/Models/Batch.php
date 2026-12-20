<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;

/** Đợt nội dung. */
class Batch extends Model
{
    public $incrementing = false;

    protected $keyType = 'string';

    protected $fillable = ['id', 'name'];
}

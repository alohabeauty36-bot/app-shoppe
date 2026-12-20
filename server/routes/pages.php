<?php

use App\Http\Controllers\PageController;
use Illuminate\Support\Facades\Route;

Route::get('/', fn () => response()->json(['name' => config('app.name').' API']));
Route::get('quan-tri', [PageController::class, 'admin']);
Route::get('cai-dat', [PageController::class, 'setup']);
Route::post('cai-dat', [PageController::class, 'runSetup']);

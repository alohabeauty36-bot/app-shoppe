<?php

namespace App\Http\Controllers;

use App\Exceptions\ApiException;
use App\Models\Product;
use App\Models\Setting;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class LibraryController
{
    public function index(Request $request): JsonResponse
    {
        $account = $request->attributes->get('account');
        $perPage = min(100, max(1, $request->integer('per_page', 100)));
        $page = Product::query()->ready()->with(['batch', 'contents'])->withMediaCounts()
            ->orderBy('id')->paginate($perPage, page: max(1, $request->integer('page', 1)));

        return response()->json([
            'page' => $page->currentPage(),
            'total_pages' => $page->lastPage(),
            'items' => collect($page->items())->map(fn (Product $p) => $p->toApi($account))->all(),
        ]);
    }

    public function media(Request $request, string $id): JsonResponse
    {
        $product = Product::query()->ready()->with('media')->find($id)
            ?? throw ApiException::notFound('Sản phẩm này không còn trong kho. Hãy bấm Đồng bộ kho.');

        return response()->json($product->mediaToApi($request->attributes->get('account')));
    }

    public function latestApp(): JsonResponse
    {
        $s = Setting::all();

        return response()->json([
            'version' => $s['app_version'],
            'url' => $s['app_url'],
            'sha256' => $s['app_sha256'],
            'notes' => array_values(array_filter(array_map(trim(...), explode("\n", $s['app_notes'])), strlen(...))),
            'published_at' => $s['app_published_at'] ?: null,
        ]);
    }
}

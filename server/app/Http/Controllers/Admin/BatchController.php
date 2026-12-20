<?php

namespace App\Http\Controllers\Admin;

use App\Exceptions\ApiException;
use App\Models\Batch;
use App\Models\Product;
use App\Models\ProductContent;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;

class BatchController
{
    public function index(): JsonResponse
    {
        $using = Product::query()->toBase()->whereNotNull('batch_id')->groupBy('batch_id')
            ->selectRaw('batch_id, count(*) as n')->pluck('n', 'batch_id');
        $written = ProductContent::query()->toBase()->groupBy('batch_id')
            ->selectRaw('batch_id, count(distinct product_id) as n')->pluck('n', 'batch_id');

        return response()->json(['items' => Batch::query()->orderByDesc('created_at')->orderByDesc('id')->get()
            ->map(fn (Batch $b) => ['id' => $b->id, 'name' => $b->name,
                'products_using' => (int) ($using[$b->id] ?? 0), 'products_written' => (int) ($written[$b->id] ?? 0)])]);
    }

    public function store(Request $request): JsonResponse
    {
        $batch = Batch::query()->create($request->validate([
            'id' => ['required', 'string', 'max:50', 'regex:/^[A-Za-z0-9._-]+$/', 'unique:batches'],
            'name' => 'required|string|max:150']));

        return response()->json($batch->only(['id', 'name']), 201);
    }

    public function update(Request $request, Batch $batch): JsonResponse
    {
        $batch->update($request->validate(['name' => 'required|string|max:150']));

        return response()->json($batch->only(['id', 'name']));
    }

    /** Chuyển mọi sản phẩm đã viết nội dung cho đợt này sang dùng đợt này. */
    public function activate(Batch $batch): JsonResponse
    {
        $count = Product::query()
            ->whereIn('id', ProductContent::query()->select('product_id')->where('batch_id', $batch->id))
            ->update(['batch_id' => $batch->id]);

        return response()->json(['products' => $count]);
    }

    public function destroy(Batch $batch): Response
    {
        if ($n = Product::query()->where('batch_id', $batch->id)->count()) {
            throw ApiException::invalid("Còn $n sản phẩm đang dùng đợt này. Chuyển sang đợt khác rồi mới xóa được.");
        }
        $batch->delete();

        return response()->noContent();
    }
}

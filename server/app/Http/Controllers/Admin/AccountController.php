<?php

namespace App\Http\Controllers\Admin;

use App\Exceptions\ApiException;
use App\Models\Account;
use App\Models\Device;
use Carbon\CarbonInterface;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Carbon;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Hash;
use Illuminate\Validation\Rule;

class AccountController
{
    private const PER_PAGE = 50;

    public function index(Request $request): JsonResponse
    {
        $q = trim((string) $request->query('q'));
        $page = Account::query()->withCount('devices')
            ->when($q !== '', fn ($query) => $query->whereAny(['username', 'full_name', 'note'], 'like',
                '%'.addcslashes($q, '%_\\').'%'))
            ->when($request->query('status'), fn ($query, $status) => match ($status) {
                'locked' => $query->where('locked', true),
                'expired' => $query->where('expires_at', '<=', now()),
                'soon' => $query->whereBetween('expires_at', [now(), now()->addDays(7)]),
                default => $query,
            })
            ->orderByDesc('id')->paginate(self::PER_PAGE);

        return response()->json(['page' => $page->currentPage(), 'total_pages' => $page->lastPage(),
            'total' => $page->total(), 'items' => collect($page->items())->map(self::toApi(...))->all()]);
    }

    public function show(Account $account): JsonResponse
    {
        return response()->json(self::toApi($account->loadCount('devices')) + [
            'devices' => $account->devices()->orderBy('id')->get()->map(fn (Device $d) => [
                'id' => $d->id, 'code' => $d->shortCode(), 'name' => $d->device_name, 'app_version' => $d->app_version,
                'first_seen' => $d->first_seen->toIso8601String(), 'last_seen' => $d->last_seen->toIso8601String()]),
        ]);
    }

    public function store(Request $request): JsonResponse
    {
        $request->merge(['username' => mb_strtolower(trim((string) $request->input('username')))]);
        $data = $this->validated($request, null);
        $plan = config('shoppe.plans.'.$data['plan']);
        $account = new Account(array_merge(
            ['max_shops' => $plan['max_shops'], 'max_devices' => $plan['max_devices']], $this->columns($data)));
        $this->normalize($account)->save();

        return response()->json(self::toApi($account->loadCount('devices')), 201);
    }

    public function update(Request $request, Account $account): JsonResponse
    {
        if ($request->has('username')) {
            $request->merge(['username' => mb_strtolower(trim((string) $request->input('username')))]);
        }
        $data = $this->validated($request, $account);
        if ($account->is($request->attributes->get('account'))
            && (($data['locked'] ?? false) || ($data['plan'] ?? 'admin') !== 'admin')) {
            throw ApiException::invalid('Không thể khóa hoặc đổi gói tài khoản bạn đang dùng.');
        }
        // Đổi gói mà không nói rõ số shop, số máy thì lấy mức của gói mới
        if (isset($data['plan']) && $data['plan'] !== $account->plan) {
            $plan = config('shoppe.plans.'.$data['plan']);
            $data += ['max_shops' => $plan['max_shops'], 'max_devices' => $plan['max_devices']];
        }
        DB::transaction(function () use ($account, $data) {
            $this->normalize($account->fill($this->columns($data)))->save();
            if (isset($data['password'])) {
                $account->tokens()->delete();       // đổi mật khẩu thì mọi máy phải đăng nhập lại
            }
        });

        return response()->json(self::toApi($account->loadCount('devices')));
    }

    /** Gia hạn thêm số tháng, tính từ ngày hết hạn cũ; đã hết hạn thì tính từ hôm nay. */
    public function renew(Request $request, Account $account): JsonResponse
    {
        $months = (int) $request->validate(['months' => 'required|integer|min:1|max:60'])['months'];
        if ($account->isAdmin()) {
            throw ApiException::invalid('Tài khoản quản trị không có hạn, không cần gia hạn.');
        }
        DB::transaction(function () use ($account, $months) {
            $fresh = Account::query()->whereKey($account->id)->lockForUpdate()->firstOrFail();
            $from = $fresh->expires_at?->isFuture() ? $fresh->expires_at : now();
            $account->update(['expires_at' => self::endOfDay($from->copy()->addMonthsNoOverflow($months))]);
        });

        return response()->json(self::toApi($account->loadCount('devices')));
    }

    public function destroy(Request $request, Account $account): Response
    {
        if ($account->is($request->attributes->get('account'))) {
            throw ApiException::invalid('Không thể xóa tài khoản bạn đang dùng.');
        }
        $account->delete();

        return response()->noContent();
    }

    /** Xóa máy cũ để khách dùng máy mới. Phiên trên máy đó mất theo. */
    public function removeDevice(Account $account, int $device): Response
    {
        $account->devices()->findOrFail($device)->delete();

        return response()->noContent();
    }

    private function validated(Request $request, ?Account $account): array
    {
        $need = $account ? 'sometimes|required' : 'required';

        return $request->validate([
            'username' => [...explode('|', $need), 'string', 'max:100', 'regex:/^[a-z0-9._@+-]+$/',
                Rule::unique('accounts')->ignore($account)],
            'password' => ($account ? 'nullable' : 'required').'|string|min:6|max:72',
            'plan' => [...explode('|', $need), Rule::in(array_keys(config('shoppe.plans')))],
            'full_name' => 'nullable|string|max:150',
            'max_shops' => 'nullable|integer|min:1|max:100000',
            'max_devices' => 'nullable|integer|min:1|max:1000',
            'expires_at' => 'nullable|date',
            'locked' => 'boolean',
            'note' => 'nullable|string|max:1000',
        ]);
    }

    private function columns(array $data): array
    {
        $out = collect($data)->only(['username', 'plan', 'max_shops', 'max_devices', 'locked'])->all();
        foreach (['full_name', 'note'] as $key) {
            if (array_key_exists($key, $data)) {
                $out[$key] = (string) $data[$key];
            }
        }
        if (isset($data['password'])) {
            $out['password_hash'] = Hash::make($data['password']);
        }
        if (array_key_exists('expires_at', $data)) {
            $out['expires_at'] = $data['expires_at'] === null ? null : self::parseExpiry($data['expires_at']);
        }

        return $out;
    }

    private function normalize(Account $account): Account
    {
        if ($account->isAdmin()) {
            $account->fill(['max_shops' => null, 'max_devices' => null, 'expires_at' => null]);
        }

        return $account;
    }

    /** Chỉ ghi ngày thì dùng được hết ngày đó. */
    private static function parseExpiry(string $text): CarbonInterface
    {
        $date = Carbon::parse($text)->setTimezone(config('app.timezone'));

        return preg_match('/^\d{4}-\d{2}-\d{2}$/', $text) ? self::endOfDay($date) : $date;
    }

    private static function endOfDay(CarbonInterface $date): CarbonInterface
    {
        return $date->setTime(23, 59, 59);
    }

    private static function toApi(Account $a): array
    {
        return $a->toApi() + ['max_devices' => $a->max_devices, 'devices_count' => $a->devices_count,
            'locked' => $a->locked, 'expired' => $a->expired(), 'note' => $a->note,
            'created_at' => $a->created_at->toIso8601String()];
    }
}

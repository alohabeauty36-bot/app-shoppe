<?php

namespace App\Exceptions;

use Illuminate\Database\Eloquent\ModelNotFoundException;
use Illuminate\Http\JsonResponse;
use Illuminate\Validation\ValidationException;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Throwable;

/** Mọi lỗi của /v1 đều ra JSON cùng một dạng. */
class ErrorRenderer
{
    public static function render(Throwable $e): JsonResponse
    {
        [$status, $code, $message, $extra] = match (true) {
            $e instanceof ApiException => [$e->status, $e->errorCode, $e->getMessage(), $e->extra],
            $e instanceof ValidationException => [422, 'INVALID_INPUT', $e->validator->errors()->first(),
                ['fields' => $e->errors()]],
            $e instanceof ModelNotFoundException => self::http(404),
            $e instanceof HttpExceptionInterface => $e->getPrevious() instanceof ModelNotFoundException
                ? self::http(404) : self::http($e->getStatusCode()),
            default => self::http(500),
        };
        if ($status >= 500 && config('app.debug')) {
            $extra['debug'] = $e::class.': '.$e->getMessage();
        }

        return response()->json(['error' => ['code' => $code, 'message' => $message] + $extra], $status);
    }

    private static function http(int $status): array
    {
        return match (true) {
            $status === 404 => [404, 'NOT_FOUND', 'Không tìm thấy dữ liệu trên máy chủ.', []],
            $status === 405 => [405, 'METHOD_NOT_ALLOWED', 'Máy chủ không hỗ trợ thao tác này.', []],
            $status === 503 => [503, 'MAINTENANCE', 'Máy chủ đang bảo trì. Thử lại sau ít phút.', []],
            $status >= 500 => [$status, 'SERVER_ERROR', 'Máy chủ đang lỗi. Thử lại sau ít phút.', []],
            default => [$status, "HTTP_$status", "Máy chủ từ chối yêu cầu ($status).", []],
        };
    }
}

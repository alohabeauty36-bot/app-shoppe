<?php

namespace App\Exceptions;

use RuntimeException;

/** Lỗi trả cho app theo docs/API.md: {"error": {"code", "message"}}. App hiện nguyên văn message cho khách. */
class ApiException extends RuntimeException
{
    public function __construct(
        public readonly int $status,
        public readonly string $errorCode,
        string $message = '',
        public readonly array $extra = [],
    ) {
        parent::__construct($message);
    }

    public static function tokenInvalid(): self
    {
        return new self(401, 'TOKEN_INVALID', 'Phiên đăng nhập đã hết hiệu lực. Hãy đăng nhập lại.');
    }

    public static function notFound(string $message = 'Không tìm thấy dữ liệu trên máy chủ.'): self
    {
        return new self(404, 'NOT_FOUND', $message);
    }

    public static function invalid(string $message): self
    {
        return new self(422, 'INVALID_INPUT', $message);
    }
}

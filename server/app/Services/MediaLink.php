<?php

namespace App\Services;

use App\Exceptions\ApiException;

/** Đọc link ảnh, video, thư mục người quản trị dán vào. */
final class MediaLink
{
    private const DRIVE_HOSTS = ['drive.google.com', 'docs.google.com', 'drive.usercontent.google.com'];

    private function __construct(public readonly string $key, public readonly string $url) {}

    public static function parse(string $url): self
    {
        $url = trim($url);
        $parts = parse_url($url);
        if (($parts['scheme'] ?? '') !== 'https' || empty($parts['host']) || preg_match('/\s/', $url)) {
            throw ApiException::invalid("Link phải bắt đầu bằng https:// : $url");
        }
        if (! in_array(strtolower($parts['host']), self::DRIVE_HOSTS, true)) {
            return new self(sha1($url), $url);
        }
        parse_str($parts['query'] ?? '', $query);
        if (str_contains($parts['path'] ?? '', '/folders/')) {
            throw ApiException::invalid("Đây là link thư mục, cần link từng file: $url");
        }
        $id = preg_match('~/d/([A-Za-z0-9_-]+)~', $parts['path'] ?? '', $m) ? $m[1] : ($query['id'] ?? '');
        if (! is_string($id) || ! preg_match('/^[A-Za-z0-9_-]{10,100}$/', $id)) {
            throw ApiException::invalid("Link Google Drive không có mã file: $url");
        }
        $key = is_string($query['resourcekey'] ?? null) ? $query['resourcekey'] : '';

        return new self($id, self::driveUrl($id, $key));
    }

    public static function driveUrl(string $id, string $resourceKey = ''): string
    {
        return "https://drive.google.com/file/d/$id/view".($resourceKey === '' ? '' : '?resourcekey='.urlencode($resourceKey));
    }

    /** Nhận cả link thư mục lẫn mã thư mục. Trống = bỏ. */
    public static function folderId(string $text): string
    {
        $text = trim($text);
        if ($text === '') {
            return '';
        }
        $id = preg_match('~/folders/([A-Za-z0-9_-]+)~', $text, $m) ? $m[1] : $text;
        if (! preg_match('/^[A-Za-z0-9_-]{10,100}$/', $id)) {
            throw ApiException::invalid('Link thư mục Google Drive không đúng. Mở thư mục trên Drive rồi chép link ở thanh địa chỉ.');
        }

        return $id;
    }
}

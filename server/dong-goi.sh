#!/usr/bin/env bash
# Đóng gói máy chủ thành may-chu-app-shoppe.zip để tải lên hosting (đã kèm thư viện, không cần Composer trên hosting).
# GitHub Actions chạy file này; tự chạy thì cần PHP 8.3, Composer, git, zip.
set -euo pipefail
cd "$(dirname "$0")"
out="$PWD/may-chu-app-shoppe.zip"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git archive HEAD . | tar x -C "$tmp"
rm -rf "$tmp"/{tests,phpunit.xml,dong-goi.sh,.gitignore}
composer install --working-dir="$tmp" --no-dev --prefer-dist --no-interaction --no-progress --optimize-autoloader
rm -f "$out"
(cd "$tmp" && zip -qr "$out" .)
echo "Xong: $out"

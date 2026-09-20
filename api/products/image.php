<?php
/**
 * LilyJoe Textiles ERP - Product Image Streaming Endpoint
 * Serves product images directly as raw binary JPEG/PNG/WebP streams with aggressive browser HTTP caching.
 * Decouples heavy binary media from JSON API responses for instant text loading.
 */

// Enable CORS for image embedding
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: GET, OPTIONS');
header('Access-Control-Allow-Headers: If-None-Match, Cache-Control');

if ($_SERVER['REQUEST_METHOD'] === 'OPTIONS') {
    exit(0);
}

if ($_SERVER['REQUEST_METHOD'] !== 'GET') {
    http_response_code(405);
    exit;
}

$productId = isset($_GET['id']) ? (int)$_GET['id'] : 0;
if ($productId <= 0) {
    http_response_code(400);
    exit;
}

require_once '../config/database.php';

try {
    $db = getDB();
    $product = $db->fetchOne(
        "SELECT id, image, image_url, updated_at FROM products WHERE id = ?",
        [$productId]
    );

    if (!$product) {
        http_response_code(404);
        exit;
    }

    $rawImage = !empty($product['image']) ? $product['image'] : (!empty($product['image_url']) ? $product['image_url'] : null);

    if (!$rawImage) {
        // Output 1x1 transparent PNG if no image exists
        header('Content-Type: image/png');
        header('Cache-Control: public, max-age=86400');
        echo base64_decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=');
        exit;
    }

    // If it is an external URL, redirect directly
    if (preg_match('/^https?:\/\//i', $rawImage)) {
        header('Location: ' . $rawImage, true, 302);
        exit;
    }

    // Parse Base64 data URI
    $mimeType = 'image/jpeg';
    $binaryData = null;

    if (preg_match('/^data:image\/([a-zA-Z0-9\+\-]+);base64,(.+)$/s', $rawImage, $matches)) {
        $subType = strtolower($matches[1]);
        if ($subType === 'jpg') $subType = 'jpeg';
        $mimeType = 'image/' . $subType;
        $binaryData = base64_decode($matches[2]);
    } elseif (preg_match('/^data:([^;]+);base64,(.+)$/s', $rawImage, $matches)) {
        $mimeType = $matches[1];
        $binaryData = base64_decode($matches[2]);
    } else {
        // Raw base64 without data URI prefix
        $decoded = base64_decode($rawImage, true);
        if ($decoded !== false) {
            $binaryData = $decoded;
            // Detect mime type from binary magic bytes
            if (substr($binaryData, 0, 3) === "\xFF\xD8\xFF") {
                $mimeType = 'image/jpeg';
            } elseif (substr($binaryData, 0, 8) === "\x89PNG\r\n\x1a\n") {
                $mimeType = 'image/png';
            } elseif (substr($binaryData, 0, 4) === "RIFF" && substr($binaryData, 8, 4) === "WEBP") {
                $mimeType = 'image/webp';
            } elseif (substr($binaryData, 0, 6) === "GIF87a" || substr($binaryData, 0, 6) === "GIF89a") {
                $mimeType = 'image/gif';
            }
        }
    }

    if (!$binaryData) {
        http_response_code(404);
        exit;
    }

    // Generate ETag from ID, updated_at timestamp, and data length
    $version = !empty($product['updated_at']) ? strtotime($product['updated_at']) : 1;
    $etag = '"prd-img-' . $productId . '-' . $version . '-' . strlen($binaryData) . '"';

    header('ETag: ' . $etag);
    header('Cache-Control: public, max-age=604800, immutable'); // Cache for 7 days in browser

    // Handle conditional If-None-Match header (HTTP 304 Not Modified)
    $ifNoneMatch = $_SERVER['HTTP_IF_NONE_MATCH'] ?? '';
    if (!empty($ifNoneMatch) && (trim($ifNoneMatch) === $etag || trim($ifNoneMatch, '"') === trim($etag, '"'))) {
        http_response_code(304);
        exit;
    }

    // Stream the binary image
    header('Content-Type: ' . $mimeType);
    header('Content-Length: ' . strlen($binaryData));
    echo $binaryData;
    exit;

} catch (Throwable $e) {
    http_response_code(500);
    error_log('[image.php] Error: ' . $e->getMessage());
    exit;
}

<?php
/**
 * Universal CORS and Preflight Handler for LilyJoe Textiles API
 */
if (!headers_sent()) {
    $reqHeaders = isset($_SERVER['HTTP_ACCESS_CONTROL_REQUEST_HEADERS'])
        ? trim($_SERVER['HTTP_ACCESS_CONTROL_REQUEST_HEADERS'])
        : '';

    $allowedHeaders = 'Content-Type, Authorization, X-Requested-With, X-Device-Time, Cache-Control, Pragma, Accept, Origin, If-None-Match, If-Modified-Since';
    if (!empty($reqHeaders)) {
        $allowedHeaders = $reqHeaders . ', ' . $allowedHeaders;
    }

    header('Access-Control-Allow-Origin: *');
    header('Access-Control-Allow-Methods: GET, POST, PUT, PATCH, DELETE, OPTIONS');
    header("Access-Control-Allow-Headers: {$allowedHeaders}");
    header('Access-Control-Expose-Headers: ETag, Content-Length, Content-Type');
    header('Access-Control-Max-Age: 86400');
}

if (isset($_SERVER['REQUEST_METHOD']) && strtoupper($_SERVER['REQUEST_METHOD']) === 'OPTIONS') {
    http_response_code(200);
    exit(0);
}

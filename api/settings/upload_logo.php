<?php
/**
 * LilyJoe Textiles ERP - Company Logo & App Icon Upload API
 * Handles uploading the company logo and synchronizing all PWA app icons
 */

require_once '../config/database.php';

// Handle preflight requests
if ($_SERVER['REQUEST_METHOD'] === 'OPTIONS') {
    header('Access-Control-Allow-Origin: *');
    header('Access-Control-Allow-Methods: POST, OPTIONS');
    header('Access-Control-Allow-Headers: Content-Type, Authorization');
    exit(0);
}

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    jsonResponse(['success' => false, 'message' => 'Method not allowed'], 405);
}

try {
    $db = getDB();
    $currentAuthUserId = requireAuth($db);
    
    $publicDir = realpath(__DIR__ . '/../../public');
    if (!$publicDir || !is_dir($publicDir)) {
        $publicDir = __DIR__ . '/../../public';
        if (!is_dir($publicDir)) {
            mkdir($publicDir, 0755, true);
        }
    }
    
    $masterImageData = null;
    $preRenderedIcons = [];
    
    // 1. Check if multipart/form-data upload
    if (isset($_FILES['logo']) && $_FILES['logo']['error'] === UPLOAD_ERR_OK) {
        $tmpName = $_FILES['logo']['tmp_name'];
        $masterImageData = file_get_contents($tmpName);
    }
    
    // 2. Check if JSON payload with base64 images
    $rawInput = file_get_contents('php://input');
    if ($rawInput) {
        $json = json_decode($rawInput, true);
        if (isset($json['logo_data']) && is_string($json['logo_data'])) {
            $data = $json['logo_data'];
            if (preg_match('/^data:image\/(\w+);base64,/', $data)) {
                $data = substr($data, strpos($data, ',') + 1);
            }
            $decoded = base64_decode($data);
            if ($decoded !== false) {
                $masterImageData = $decoded;
            }
        }
        if (isset($json['icons']) && is_array($json['icons'])) {
            $preRenderedIcons = $json['icons'];
        }
    }
    
    if (!$masterImageData) {
        jsonResponse(['success' => false, 'message' => 'No image data provided'], 400);
    }
    
    // Save master company logo
    $companyLogoPath = $publicDir . '/company-logo.png';
    file_put_contents($companyLogoPath, $masterImageData);
    
    // Save pre-rendered icons if provided from client canvas
    $hasSavedIcons = false;
    if (!empty($preRenderedIcons)) {
        $iconMap = [
            '512'          => 'icon-512x512.png',
            '512_maskable' => 'icon-512x512-maskable.png',
            '192'          => 'icon-192x192.png',
            '192_maskable' => 'icon-192x192-maskable.png',
            '180'          => 'apple-icon.png',
            '144'          => 'icon-144x144.png',
            '96'           => 'icon-96x96.png',
            'pos'          => 'pos-shortcut.png',
            'inventory'    => 'inventory-shortcut.png'
        ];
        
        foreach ($iconMap as $key => $filename) {
            if (isset($preRenderedIcons[$key]) && is_string($preRenderedIcons[$key])) {
                $b64 = $preRenderedIcons[$key];
                if (preg_match('/^data:image\/(\w+);base64,/', $b64)) {
                    $b64 = substr($b64, strpos($b64, ',') + 1);
                }
                $decoded = base64_decode($b64);
                if ($decoded !== false) {
                    file_put_contents($publicDir . '/' . $filename, $decoded);
                    $hasSavedIcons = true;
                }
            }
        }
    }
    
    // Fallback: If pre-rendered icons were not sent, check GD extension or copy master
    if (!$hasSavedIcons) {
        if (extension_loaded('gd') && function_exists('imagecreatefromstring')) {
            $src = @imagecreatefromstring($masterImageData);
            if ($src !== false) {
                $sizes = [
                    'icon-512x512.png' => 512,
                    'icon-512x512-maskable.png' => 512,
                    'icon-192x192.png' => 192,
                    'icon-192x192-maskable.png' => 192,
                    'apple-icon.png' => 180,
                    'icon-144x144.png' => 144,
                    'icon-96x96.png' => 96,
                    'pos-shortcut.png' => 96,
                    'inventory-shortcut.png' => 96
                ];
                $sw = imagesx($src);
                $sh = imagesy($src);
                foreach ($sizes as $filename => $dim) {
                    $dst = imagecreatetruecolor($dim, $dim);
                    imagealphablending($dst, false);
                    imagesavealpha($dst, true);
                    imagecopyresampled($dst, $src, 0, 0, 0, 0, $dim, $dim, $sw, $sh);
                    imagepng($dst, $publicDir . '/' . $filename);
                    imagedestroy($dst);
                }
                imagedestroy($src);
            }
        } else {
            @copy($companyLogoPath, $publicDir . '/apple-icon.png');
            @copy($companyLogoPath, $publicDir . '/icon-512x512.png');
            @copy($companyLogoPath, $publicDir . '/icon-192x192.png');
        }
    }
    
    $timestamp = time();
    $logoUrl = 'public/company-logo.png?v=' . $timestamp;
    
    // Persist to company_settings
    $keysToUpdate = ['logo_url', 'company_logo'];
    foreach ($keysToUpdate as $k) {
        $existing = $db->fetchOne("SELECT id FROM company_settings WHERE setting_key = ?", [$k]);
        if ($existing) {
            $db->query("UPDATE company_settings SET setting_value = ?, updated_at = NOW() WHERE setting_key = ?", [$logoUrl, $k]);
        } else {
            $db->query("INSERT INTO company_settings (setting_key, setting_value, setting_type, created_at, updated_at) VALUES (?, ?, 'string', NOW(), NOW())", [$k, $logoUrl]);
        }
    }
    
    // Log activity
    logActivity($currentAuthUserId, 'document_uploaded', 'Company logo uploaded and app icon updated');
    
    jsonResponse([
        'success' => true,
        'logo_url' => $logoUrl,
        'message' => 'Company logo uploaded and app icon updated successfully'
    ]);
} catch (Exception $e) {
    jsonResponse(['success' => false, 'message' => 'Upload failed: ' . $e->getMessage()], 500);
}

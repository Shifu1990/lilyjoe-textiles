<?php
/**
 * LilyJoe Textiles ERP - Settings API
 * Handles company settings CRUD operations
 */

require_once '../config/database.php';

// Handle preflight requests
if ($_SERVER['REQUEST_METHOD'] === 'OPTIONS') {
    header('Access-Control-Allow-Origin: *');
    header('Access-Control-Allow-Methods: GET, POST, PUT, DELETE, OPTIONS');
    header('Access-Control-Allow-Headers: Content-Type, Authorization');
    exit(0);
}

$method = $_SERVER['REQUEST_METHOD'];

try {
    $db = getDB();
    $currentAuthUserId = requireAuth($db);
    
    switch ($method) {
        case 'GET':
            // Load all settings from company_settings table
            $settings = $db->fetchAll("SELECT setting_key, setting_value FROM company_settings");
            $result = [];
            foreach ($settings as $row) {
                $result[$row['setting_key']] = $row['setting_value'];
            }
            if (isset($result['company_mobile']) && !isset($result['company_phone'])) {
                $result['company_phone'] = $result['company_mobile'];
            }
            if (isset($result['company_phone']) && !isset($result['company_mobile'])) {
                $result['company_mobile'] = $result['company_phone'];
            }
            if (isset($result['company_phone']) && !isset($result['phone'])) {
                $result['phone'] = $result['company_phone'];
            }
            if (isset($result['company_email']) && !isset($result['email'])) {
                $result['email'] = $result['company_email'];
            }
            if (isset($result['company_address']) && !isset($result['address'])) {
                $result['address'] = $result['company_address'];
            }
            if (isset($result['receipt_footer']) && !isset($result['branding'])) {
                $result['branding'] = $result['receipt_footer'];
            }
            if (isset($result['branding']) && !isset($result['receipt_footer'])) {
                $result['receipt_footer'] = $result['branding'];
            }
            if (isset($result['twitter']) && !isset($result['x_url'])) {
                $result['x_url'] = $result['twitter'];
            }

            // Decode preferences if stored as json
            if (isset($result['preferences']) && is_string($result['preferences'])) {
                $decoded = json_decode($result['preferences'], true);
                if (is_array($decoded)) {
                    $result['preferences_data'] = $decoded;
                }
            }
            
            $posUsers = $db->fetchOne("SELECT COUNT(*) as count FROM users WHERE status = 'active' AND JSON_CONTAINS(modules, '\"pos\"')");
            $result['pos_user_count'] = $posUsers ? $posUsers['count'] : 1;
            
            jsonResponse(['success' => true, 'data' => $result, 'settings' => $result]);
            break;
            
        case 'POST':
            // Save settings
            $input = json_decode(file_get_contents('php://input'), true);
            
            if (!$input) {
                jsonResponse(['success' => false, 'message' => 'Invalid JSON data'], 400);
            }
            
            $companyPhone = $input['phone'] ?? $input['company_phone'] ?? $input['company_mobile'] ?? null;
            $companyEmail = $input['email'] ?? $input['company_email'] ?? null;
            $companyAddress = $input['address'] ?? $input['company_address'] ?? null;
            $companyName = $input['companyName'] ?? $input['company_name'] ?? null;
            $phoneCode = $input['phoneCode'] ?? $input['phone_code'] ?? null;
            $branding = $input['branding'] ?? $input['receipt_footer'] ?? null;
            $mpesaMode = $input['mpesa_mode'] ?? $input['mpesaMode'] ?? null;
            $darajaShortcode = $input['daraja_shortcode'] ?? $input['darajaShortcode'] ?? null;
            $darajaPasskey = $input['daraja_passkey'] ?? $input['darajaPasskey'] ?? null;
            $darajaConsumerKey = $input['daraja_consumer_key'] ?? $input['darajaConsumerKey'] ?? null;
            $darajaConsumerSecret = $input['daraja_consumer_secret'] ?? $input['darajaConsumerSecret'] ?? null;
            $facebook = $input['facebook'] ?? null;
            $xUrl = $input['x_url'] ?? $input['twitter'] ?? null;
            $linkedin = $input['linkedin'] ?? null;
            $instagram = $input['instagram'] ?? null;
            $supportEmail = $input['supportEmail'] ?? $input['support_email'] ?? null;
            $currency = $input['currency'] ?? null;
            $notificationFreq = $input['notification_frequency'] ?? $input['notificationFrequency'] ?? null;
            $receiptDelivery = $input['receipt_delivery_mode'] ?? $input['receiptDeliveryMode'] ?? null;

            // POS Operating Hours settings
            $posWorkHoursEnabled = isset($input['pos_work_hours_enabled']) 
                ? (($input['pos_work_hours_enabled'] === true || $input['pos_work_hours_enabled'] === 'true' || $input['pos_work_hours_enabled'] === '1' || $input['pos_work_hours_enabled'] === 1) ? 'true' : 'false') 
                : null;
            $posWorkHoursDays = $input['pos_work_hours_days'] ?? null;
            $posWorkHoursStart = $input['pos_work_hours_start'] ?? null;
            $posWorkHoursEnd = $input['pos_work_hours_end'] ?? null;
            $posWorkHoursMessage = $input['pos_work_hours_message'] ?? null;

            // Handle preferences if passed
            $preferencesJson = null;
            if (isset($input['preferences'])) {
                $preferencesJson = is_array($input['preferences']) ? json_encode($input['preferences']) : (string)$input['preferences'];
            }
            
            $rawLogo = $input['logo_url'] ?? $input['logoUrl'] ?? null;
            if ($rawLogo !== null && (strpos($rawLogo, 'data:') === 0 || strlen($rawLogo) > 500)) {
                $rawLogo = null;
            }
            $rawCompanyLogo = $input['company_logo'] ?? $input['companyLogo'] ?? $rawLogo ?? null;
            if ($rawCompanyLogo !== null && (strpos($rawCompanyLogo, 'data:') === 0 || strlen($rawCompanyLogo) > 500)) {
                $rawCompanyLogo = null;
            }

            $settingsMap = [
                'company_name' => $companyName,
                'company_phone' => $companyPhone,
                'company_mobile' => $companyPhone,
                'phone_code' => $phoneCode,
                'company_email' => $companyEmail,
                'company_address' => $companyAddress,
                'currency' => $currency,
                'support_email' => $supportEmail,
                'timezone' => $input['timezone'] ?? null,
                'daily_target' => $input['dailyTarget'] ?? $input['daily_target'] ?? null,
                'sync_interval' => $input['syncInterval'] ?? $input['sync_interval'] ?? null,
                'tax_enabled' => isset($input['taxEnabled']) ? ($input['taxEnabled'] ? 'true' : 'false') : (isset($input['tax_enabled']) ? ($input['tax_enabled'] ? 'true' : 'false') : null),
                'tax_rate' => $input['taxRate'] ?? $input['tax_rate'] ?? null,
                'receipt_header' => $input['receiptHeader'] ?? $input['receipt_header'] ?? null,
                'receipt_footer' => $branding,
                'branding' => $branding,
                'facebook' => $facebook,
                'twitter' => $xUrl,
                'x_url' => $xUrl,
                'linkedin' => $linkedin,
                'instagram' => $instagram,
                'mpesa_mode' => $mpesaMode,
                'daraja_shortcode' => $darajaShortcode,
                'daraja_passkey' => $darajaPasskey,
                'daraja_consumer_key' => $darajaConsumerKey,
                'daraja_consumer_secret' => $darajaConsumerSecret,
                'pos_work_hours_enabled' => $posWorkHoursEnabled,
                'pos_work_hours_days' => $posWorkHoursDays,
                'pos_work_hours_start' => $posWorkHoursStart,
                'pos_work_hours_end' => $posWorkHoursEnd,
                'pos_work_hours_message' => $posWorkHoursMessage,
                'preferences' => $preferencesJson,
                'notification_frequency' => $notificationFreq,
                'receipt_delivery_mode' => $receiptDelivery,
                'logo_url' => $rawLogo,
                'company_logo' => $rawCompanyLogo
            ];
            
            foreach ($settingsMap as $key => $value) {
                if ($value !== null) {
                    $existing = $db->fetchOne("SELECT id FROM company_settings WHERE setting_key = ?", [$key]);
                    
                    if ($existing) {
                        $db->query(
                            "UPDATE company_settings SET setting_value = ?, updated_at = NOW() WHERE setting_key = ?",
                            [$value, $key]
                        );
                    } else {
                        $db->query(
                            "INSERT INTO company_settings (setting_key, setting_value, setting_type, created_at, updated_at) VALUES (?, ?, 'string', NOW(), NOW())",
                            [$key, $value]
                        );
                    }
                }
            }
            
            $allSettings = $db->fetchAll("SELECT setting_key, setting_value FROM company_settings");
            $savedSettings = [];
            foreach ($allSettings as $row) {
                $savedSettings[$row['setting_key']] = $row['setting_value'];
            }
            if (isset($savedSettings['company_phone']) && !isset($savedSettings['phone'])) {
                $savedSettings['phone'] = $savedSettings['company_phone'];
            }
            if (isset($savedSettings['company_email']) && !isset($savedSettings['email'])) {
                $savedSettings['email'] = $savedSettings['company_email'];
            }
            if (isset($savedSettings['company_address']) && !isset($savedSettings['address'])) {
                $savedSettings['address'] = $savedSettings['company_address'];
            }
            if (isset($savedSettings['receipt_footer']) && !isset($savedSettings['branding'])) {
                $savedSettings['branding'] = $savedSettings['receipt_footer'];
            }
            if (isset($savedSettings['preferences']) && is_string($savedSettings['preferences'])) {
                $decoded = json_decode($savedSettings['preferences'], true);
                if (is_array($decoded)) {
                    $savedSettings['preferences_data'] = $decoded;
                }
            }

            logActivity($currentAuthUserId, 'settings_updated', 'Updated company settings and preferences');

            jsonResponse([
                'success' => true,
                'message' => 'Settings saved successfully',
                'settings' => $savedSettings,
                'data' => $savedSettings
            ]);
            break;
            
        default:
            jsonResponse(['success' => false, 'message' => 'Method not allowed'], 405);
    }
    
} catch (Exception $e) {
    jsonResponse(['success' => false, 'message' => 'Error: ' . $e->getMessage()], 500);
}
?>

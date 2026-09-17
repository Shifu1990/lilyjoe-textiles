<?php
/**
 * LilyJoe Textiles ERP - Empty Database Reset Script
 * 
 * Purges all records from tables and resets the system to clean empty state.
 * Preserves ONLY the single Super Admin account ('superadmin' / 'super123')
 * and essential company configuration.
 * 
 * Usage:
 *   CLI: php scripts/reset_database.php
 *   Web: https://<domain>/scripts/reset_database.php?key=lilyjoe_reset_secret_2026
 */

require_once __DIR__ . '/../api/config/database.php';

// CLI check or secret token check if accessed via browser
if (php_sapi_name() !== 'cli') {
    header('Content-Type: application/json; charset=utf-8');
    $authKey = $_GET['key'] ?? '';
    if ($authKey !== 'lilyjoe_reset_secret_2026') {
        http_response_code(403);
        echo json_encode(['success' => false, 'error' => 'Unauthorized access. Valid key required.']);
        exit;
    }
}

$tables = [
    'user_activity',
    'support_messages',
    'deleted_items',
    'debt_payments',
    'debt_orders',
    'stock_movements',
    'sale_items',
    'sales',
    'product_units',
    'customers',
    'products',
    'units',
    'categories',
    'notifications',
    'sessions',
    'users',
    'company_settings'
];

try {
    $db = getDB();
    $conn = Database::getInstance()->getConnection();
    $driver = DB_DRIVER;

    if ($driver === 'pgsql') {
        // PostgreSQL cascade truncate
        $tableList = implode(', ', array_map(function($t) { return '"' . $t . '"'; }, $tables));
        $conn->exec("TRUNCATE TABLE $tableList RESTART IDENTITY CASCADE;");
    } else {
        // MySQL truncate with foreign key checks temporarily disabled
        $conn->exec("SET FOREIGN_KEY_CHECKS = 0;");
        foreach ($tables as $t) {
            try {
                $conn->exec("TRUNCATE TABLE `$t`;");
            } catch (Exception $te) {
                // Fallback to delete
                $conn->exec("DELETE FROM `$t`;");
            }
        }
        $conn->exec("SET FOREIGN_KEY_CHECKS = 1;");
    }

    // 1. Insert ONLY the single Super Admin user
    $superadminQuery = "INSERT INTO users (id, username, password, full_name, email, mobile, phone, role, modules, profile_image, status, created_at)
        VALUES (1, 'superadmin', 'super123', 'Caleb Magaju', 'calebmagaju@lilyjoetextiles.com', '+254707516393', '+254707516393', 'Super Admin', '[\"erp\",\"pos\",\"inventory\"]', NULL, 'active', NOW())";
    $conn->exec($superadminQuery);

    // 2. Insert Essential Company Settings
    $settings = [
        ['company_name', 'LilyJoe Textiles', 'string'],
        ['company_address', 'LilyJoe Plaza, Biashara Street, Nairobi, Kenya', 'string'],
        ['company_mobile', '+254712345678', 'string'],
        ['company_phone', '+254712345678', 'string'],
        ['company_email', 'info@lilyjoetextiles.com', 'string'],
        ['company_website', 'www.lilyjoetextiles.com', 'string'],
        ['tax_rate', '16', 'number'],
        ['currency', 'KES', 'string'],
        ['daily_target', '75000', 'number'],
        ['support_email', 'support@lilyjoetextiles.com', 'string'],
        ['receipt_footer', 'Thank you for choosing LilyJoe Textiles!', 'string']
    ];

    $stmt = $conn->prepare("INSERT INTO company_settings (setting_key, setting_value, setting_type) VALUES (?, ?, ?)");
    foreach ($settings as $setting) {
        $stmt->execute($setting);
    }

    // Output results
    $res = [
        'success' => true,
        'message' => 'Database successfully reset to pure empty state. Only Super Admin preserved.',
        'retained_user' => [
            'username' => 'superadmin',
            'role' => 'Super Admin',
            'modules' => ['erp', 'pos', 'inventory']
        ],
        'tables_cleared' => count($tables),
        'timestamp' => date('c')
    ];

    if (php_sapi_name() === 'cli') {
        echo "====================================================\n";
        echo " LILYJOE TEXTILES - DATABASE RESET COMPLETE\n";
        echo "====================================================\n";
        echo "Status: SUCCESS\n";
        echo "Tables Cleared: " . count($tables) . "\n";
        echo "Super Admin Preserved: superadmin (Password: super123)\n";
        echo "Company Settings Seeded: " . count($settings) . "\n";
        echo "====================================================\n";
    } else {
        echo json_encode($res, JSON_PRETTY_PRINT);
    }

} catch (Exception $e) {
    if (php_sapi_name() === 'cli') {
        echo "ERROR: " . $e->getMessage() . "\n";
    } else {
        http_response_code(500);
        echo json_encode(['success' => false, 'error' => $e->getMessage()]);
    }
}

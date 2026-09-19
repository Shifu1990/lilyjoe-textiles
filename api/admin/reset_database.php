<?php
/**
 * LilyJoe Textiles ERP - Database Reset Maintenance API
 * Wipes transactional and operational data to zero data (empty states)
 * while strictly preserving catalog, users, categories, units, and company settings.
 * Strictly restricted to Super Admin.
 */

require_once '../config/database.php';

if ($_SERVER['REQUEST_METHOD'] === 'OPTIONS') {
    header('Access-Control-Allow-Origin: *');
    header('Access-Control-Allow-Methods: POST, OPTIONS');
    header('Access-Control-Allow-Headers: Content-Type, Authorization, X-Device-Time');
    exit(0);
}

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    jsonResponse(['success' => false, 'message' => 'Method not allowed. Only POST is accepted.'], 405);
}

try {
    $db = getDB();
    $userId = requireAuth($db);

    // Verify Super Admin role
    $user = $db->fetchOne("SELECT id, username, full_name, role FROM users WHERE id = ?", [$userId]);
    if (!$user || $user['role'] !== 'Super Admin') {
        jsonResponse(['success' => false, 'message' => 'Forbidden: Only Super Admin can perform a database reset.'], 403);
    }

    $input = json_decode(file_get_contents('php://input'), true) ?? [];
    if (!isset($input['confirm']) || ($input['confirm'] !== true && $input['confirm'] !== 'RESET_ALL_DATA' && $input['confirm'] !== 'true')) {
        jsonResponse([
            'success' => false,
            'message' => 'Confirmation required. Pass {"confirm": true} in request body to execute database reset.'
        ], 400);
    }

    // Keep the current active session so the caller is not logged out
    $currentToken = getBearerToken();
    $currentSession = null;
    if ($currentToken) {
        $currentSession = $db->fetchOne("SELECT * FROM sessions WHERE session_token = ?", [$currentToken]);
    }

    // 1. Truncate tables based on driver
    if (DB_DRIVER === 'pgsql') {
        // Supabase / PostgreSQL: Truncate with RESTART IDENTITY CASCADE
        $db->query("TRUNCATE TABLE 
            sale_items, 
            debt_payments, 
            debt_orders, 
            sales, 
            stock_movements, 
            customers, 
            user_activity, 
            deleted_items, 
            support_messages, 
            sessions 
        RESTART IDENTITY CASCADE");
    } else {
        // MySQL / MariaDB
        $db->query("SET FOREIGN_KEY_CHECKS = 0");
        $tables = [
            'sale_items',
            'debt_payments',
            'debt_orders',
            'sales',
            'stock_movements',
            'customers',
            'user_activity',
            'deleted_items',
            'support_messages',
            'sessions'
        ];
        foreach ($tables as $t) {
            $db->query("TRUNCATE TABLE {$t}");
        }
        $db->query("SET FOREIGN_KEY_CHECKS = 1");
    }

    // 2. Restore active session for caller
    if ($currentSession) {
        $db->query(
            "INSERT INTO sessions (user_id, session_token, ip_address, user_agent, expires_at) VALUES (?, ?, ?, ?, ?)",
            [
                $currentSession['user_id'],
                $currentSession['session_token'],
                $currentSession['ip_address'] ?? ($_SERVER['REMOTE_ADDR'] ?? '127.0.0.1'),
                $currentSession['user_agent'] ?? ($_SERVER['HTTP_USER_AGENT'] ?? ' LilyJoe Textiles Client'),
                $currentSession['expires_at']
            ]
        );
    }

    // 3. Reset total_sold on all products to 0
    $db->query("UPDATE products SET total_sold = 0");

    // 4. Update category product_count to match existing catalog
    if (DB_DRIVER === 'pgsql') {
        $db->query("UPDATE categories c SET product_count = (SELECT COUNT(*) FROM products WHERE category_id = c.id)");
    } else {
        $db->query("UPDATE categories c SET product_count = (SELECT COUNT(*) FROM products WHERE category_id = c.id)");
    }

    // 5. Log the reset event in user_activity
    $deviceTime = getDeviceClientTime();
    $deviceTimestamp = $deviceTime ? $deviceTime->format('Y-m-d H:i:s') : date('Y-m-d H:i:s');
    $db->query(
        "INSERT INTO user_activity (user_id, action, description, ip_address, created_at) VALUES (?, ?, ?, ?, ?)",
        [
            $user['id'],
            'system_event',
            'System database initialized to zero data (empty states) by Super Admin ' . $user['full_name'],
            $_SERVER['REMOTE_ADDR'] ?? '127.0.0.1',
            $deviceTimestamp
        ]
    );

    // 6. Gather row counts for verification
    $counts = [
        'wiped' => [
            'sales' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM sales")['c'] ?? 0),
            'sale_items' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM sale_items")['c'] ?? 0),
            'customers' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM customers")['c'] ?? 0),
            'debt_orders' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM debt_orders")['c'] ?? 0),
            'debt_payments' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM debt_payments")['c'] ?? 0),
            'stock_movements' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM stock_movements")['c'] ?? 0),
            'deleted_items' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM deleted_items")['c'] ?? 0),
            'support_messages' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM support_messages")['c'] ?? 0),
        ],
        'preserved' => [
            'products' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM products")['c'] ?? 0),
            'users' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM users")['c'] ?? 0),
            'categories' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM categories")['c'] ?? 0),
            'units' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM units")['c'] ?? 0),
            'product_units' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM product_units")['c'] ?? 0),
            'company_settings' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM company_settings")['c'] ?? 0),
        ],
        'activity_logs' => (int)($db->fetchOne("SELECT COUNT(*) as c FROM user_activity")['c'] ?? 0),
    ];

    jsonResponse([
        'success' => true,
        'message' => 'Database successfully reset to empty states. Products, users, categories, units, and company settings preserved.',
        'counts' => $counts
    ]);

} catch (Throwable $e) {
    jsonResponse([
        'success' => false,
        'message' => 'Database reset failed: ' . $e->getMessage()
    ], 500);
}

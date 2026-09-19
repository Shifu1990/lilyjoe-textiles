<?php
/**
 * LilyJoe Textiles ERP - Logout API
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

// Get token using centralized helper
$token = getBearerToken();

if (!$token) {
    jsonResponse(['success' => false, 'message' => 'No token provided'], 400);
}

try {
    $db = getDB();
    
    // Get session
    $session = $db->fetchOne(
        "SELECT s.*, u.id as user_id FROM sessions s JOIN users u ON s.user_id = u.id WHERE s.session_token = ?",
        [$token]
    );
    
    if ($session) {
        // Fetch user info for clearer activity description
        $user = $db->fetchOne("SELECT full_name, username FROM users WHERE id = ?", [$session['user_id']]);
        $displayName = $user ? (!empty($user['full_name']) ? $user['full_name'] : $user['username']) : 'User';
        
        // Log logout activity
        $input = json_decode(file_get_contents('php://input'), true) ?? [];
        $deviceTime = $input['device_time'] ?? $input['created_at'] ?? $_SERVER['HTTP_X_DEVICE_TIME'] ?? null;
        logActivity($session['user_id'], 'logout', "{$displayName} signed out of terminal", $deviceTime);
        
        // Delete session
        $db->query("DELETE FROM sessions WHERE session_token = ?", [$token]);
    }
    
    jsonResponse(['success' => true, 'message' => 'Logged out successfully']);
    
} catch (Exception $e) {
    jsonResponse(['success' => false, 'message' => 'Logout failed: ' . $e->getMessage()], 500);
}
?>

-- ================================================
-- LILYJOE TEXTILES ERP - EMPTY DATABASE INITIALIZATION
-- ================================================
-- Description: Resets all database tables to pure empty states.
-- Retains ONLY the single superadmin user account and default company settings.
-- All products, categories, units, customers, sales, stock, and logs are cleared.
-- ================================================

USE lilyjoe_textiles;

-- Disable foreign key constraints during table truncation
SET FOREIGN_KEY_CHECKS = 0;

TRUNCATE TABLE user_activity;
TRUNCATE TABLE support_messages;
TRUNCATE TABLE deleted_items;
TRUNCATE TABLE debt_payments;
TRUNCATE TABLE debt_orders;
TRUNCATE TABLE stock_movements;
TRUNCATE TABLE sale_items;
TRUNCATE TABLE sales;
TRUNCATE TABLE product_units;
TRUNCATE TABLE customers;
TRUNCATE TABLE products;
TRUNCATE TABLE units;
TRUNCATE TABLE categories;
TRUNCATE TABLE notifications;
TRUNCATE TABLE sessions;
TRUNCATE TABLE users;
TRUNCATE TABLE company_settings;

SET FOREIGN_KEY_CHECKS = 1;

-- ================================================
-- 1. SINGLE SUPERADMIN ACCOUNT
-- ================================================
-- Username: superadmin
-- Password: super123
INSERT INTO users (id, username, password, full_name, email, mobile, phone, role, modules, profile_image, status, created_at) VALUES
(1, 'superadmin', 'super123', 'Caleb Magaju', 'calebmagaju@lilyjoetextiles.com', '+254707516393', '+254707516393', 'Super Admin', '["erp","pos","inventory"]', NULL, 'active', NOW());

-- ================================================
-- 2. ESSENTIAL COMPANY SETTINGS
-- ================================================
INSERT INTO company_settings (setting_key, setting_value, setting_type) VALUES
('company_name', 'LilyJoe Textiles', 'string'),
('company_address', 'LilyJoe Plaza, Biashara Street, Nairobi, Kenya', 'string'),
('company_mobile', '+254712345678', 'string'),
('company_phone', '+254712345678', 'string'),
('company_email', 'info@lilyjoetextiles.com', 'string'),
('company_website', 'www.lilyjoetextiles.com', 'string'),
('tax_rate', '16', 'number'),
('currency', 'KES', 'string'),
('daily_target', '75000', 'number'),
('support_email', 'support@lilyjoetextiles.com', 'string'),
('receipt_footer', 'Thank you for choosing LilyJoe Textiles!', 'string');

-- ================================================
-- VERIFICATION CONFIRMATION
-- ================================================
SELECT '==================================================' AS '';
SELECT 'DATABASE RESET TO EMPTY STATE COMPLETED' AS message;
SELECT '==================================================' AS '';
SELECT COUNT(*) AS total_users, 'superadmin only' AS note FROM users;
SELECT COUNT(*) AS total_products FROM products;
SELECT COUNT(*) AS total_sales FROM sales;
SELECT COUNT(*) AS total_customers FROM customers;

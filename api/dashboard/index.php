<?php
/**
 * LilyJoe Textiles ERP - Dashboard API
 * Enhanced with cashier performance, unexpected profit tracking, and date range filtering support
 */

error_reporting(0);
ini_set('display_errors', 0);

header('Content-Type: application/json');
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: GET, OPTIONS');
header('Access-Control-Allow-Headers: Content-Type, Authorization');

if ($_SERVER['REQUEST_METHOD'] === 'OPTIONS') {
    exit(0);
}

try {
    require_once '../config/database.php';

    if ($_SERVER['REQUEST_METHOD'] !== 'GET') {
        echo json_encode(['success' => false, 'message' => 'Method not allowed']);
        exit;
    }

    $db = getDB();
    $currentAuthUserId = requireAuth($db);
    
    $todayDate       = date('Y-m-d');
    $rawStart        = !empty($_GET['start']) ? trim($_GET['start']) : null;
    $rawEnd          = !empty($_GET['end']) ? trim($_GET['end']) : null;

    // Validate dates with guaranteed fallback to today's date
    $start = ($rawStart && strtotime($rawStart) !== false) ? date('Y-m-d', strtotime($rawStart)) : $todayDate;
    $end   = ($rawEnd && strtotime($rawEnd) !== false) ? date('Y-m-d', strtotime($rawEnd)) : $todayDate;
    
    // S-argable datetime bounds (leverages B-Tree indexes on sale_date)
    $startDateTime   = $start . ' 00:00:00';
    $endDateTime     = $end . ' 23:59:59';
    $todayStart      = $todayDate . ' 00:00:00';
    $todayEnd        = $todayDate . ' 23:59:59';
    $yesterdayDate   = date('Y-m-d', strtotime('-1 day'));
    $yesterdayStart  = $yesterdayDate . ' 00:00:00';
    $yesterdayEnd    = $yesterdayDate . ' 23:59:59';
    $sevenDaysAgo    = date('Y-m-d 00:00:00', strtotime('-7 days'));
    $firstDayOfMonth = date('Y-m-01 00:00:00');
    $lastDayOfMonth  = date('Y-m-t 23:59:59');
    
    // Range-specific statistics for KPI cards
    $rangeStats = $db->fetchOne(
        "SELECT 
            COUNT(*) as total_orders,
            COALESCE(SUM(total), 0) as total_revenue,
            COALESCE(SUM(profit), 0) as total_profit,
            COALESCE(SUM(unexpected_profit), 0) as unexpected_profit,
            COALESCE(SUM(CASE WHEN payment_status IN ('debt', 'partial', 'pending') OR payment_method = 'debt' THEN (total - COALESCE(amount_paid, 0)) ELSE 0 END), 0) as active_debts,
            COALESCE(AVG(total), 0) as avg_order
         FROM sales 
         WHERE sale_date >= ? AND sale_date <= ?",
        [$startDateTime, $endDateTime]
    ) ?: ['total_orders' => 0, 'total_revenue' => 0, 'total_profit' => 0, 'unexpected_profit' => 0, 'active_debts' => 0, 'avg_order' => 0];

    // Today's statistics with unexpected profit
    $todayStats = $db->fetchOne(
        "SELECT 
            COUNT(*) as orders_count,
            COALESCE(SUM(total), 0) as revenue,
            COALESCE(SUM(profit), 0) as profit,
            COALESCE(SUM(unexpected_profit), 0) as unexpected_profit
         FROM sales 
         WHERE sale_date >= ? AND sale_date <= ?",
        [$todayStart, $todayEnd]
    ) ?: ['orders_count' => 0, 'revenue' => 0, 'profit' => 0, 'unexpected_profit' => 0];
    
    // Yesterday's statistics for comparison
    $yesterdayStats = $db->fetchOne(
        "SELECT COALESCE(SUM(total), 0) as revenue FROM sales WHERE sale_date >= ? AND sale_date <= ?",
        [$yesterdayStart, $yesterdayEnd]
    ) ?: ['revenue' => 0];
    
    // This week statistics
    $weekStats = $db->fetchOne(
        "SELECT 
            COUNT(*) as orders_count,
            COALESCE(SUM(total), 0) as revenue,
            COALESCE(SUM(profit), 0) as profit,
            COALESCE(SUM(unexpected_profit), 0) as unexpected_profit
         FROM sales 
         WHERE sale_date >= ?",
        [$sevenDaysAgo]
    ) ?: ['orders_count' => 0, 'revenue' => 0, 'profit' => 0, 'unexpected_profit' => 0];
    
    // This month statistics
    $monthStats = $db->fetchOne(
        "SELECT 
            COUNT(*) as orders_count,
            COALESCE(SUM(total), 0) as revenue,
            COALESCE(SUM(profit), 0) as profit,
            COALESCE(SUM(unexpected_profit), 0) as unexpected_profit
         FROM sales 
         WHERE sale_date >= ? AND sale_date <= ?",
        [$firstDayOfMonth, $lastDayOfMonth]
    ) ?: ['orders_count' => 0, 'revenue' => 0, 'profit' => 0, 'unexpected_profit' => 0];
    
    // Inventory statistics with potential sales value
    $inventoryStats = $db->fetchOne(
        "SELECT 
            COUNT(*) as total_products,
            COALESCE(SUM(current_stock * cost_price), 0) as inventory_value,
            COALESCE(SUM(current_stock * selling_price), 0) as potential_sales_value,
            COALESCE(SUM(CASE WHEN current_stock <= minimum_stock THEN 1 ELSE 0 END), 0) as low_stock_count,
            COALESCE(SUM(CASE WHEN current_stock = 0 THEN 1 ELSE 0 END), 0) as out_of_stock_count
         FROM products WHERE status = 'active'"
    ) ?: ['total_products' => 0, 'inventory_value' => 0, 'potential_sales_value' => 0, 'low_stock_count' => 0, 'out_of_stock_count' => 0];
    
    $margin = 0;
    if ($rangeStats['total_revenue'] > 0) {
        $margin = ($rangeStats['total_profit'] / $rangeStats['total_revenue']) * 100;
    }

    // Cashier performance data
    $cashierPerformance = $db->fetchAll(
        "SELECT 
            u.id as user_id,
            u.full_name,
            u.username,
            COUNT(s.id) as total_sales,
            COALESCE(SUM(s.total), 0) as total_revenue,
            COALESCE(SUM(s.profit), 0) as total_profit,
            COALESCE(SUM(s.unexpected_profit), 0) as unexpected_profit,
            COALESCE(AVG(s.total), 0) as avg_order_value
         FROM users u
         LEFT JOIN sales s ON u.id = s.user_id AND s.sale_date >= ? AND s.sale_date <= ?
         WHERE u.role IN ('Cashier', 'Manager', 'Admin', 'Super Admin') AND u.status = 'active'
         GROUP BY u.id, u.full_name, u.username
         ORDER BY total_revenue DESC",
        [$todayStart, $todayEnd]
    ) ?: [];
    
    // Cashier performance for selected date range
    $cashierPerf = $db->fetchAll(
        "SELECT 
            u.full_name as name,
            COALESCE(SUM(s.total), 0) as sales
         FROM users u
         LEFT JOIN sales s ON u.id = s.user_id 
         AND s.sale_date >= ? AND s.sale_date <= ?
         WHERE u.role IN ('Cashier', 'Manager', 'Admin', 'Super Admin') AND u.status = 'active'
         GROUP BY u.id, u.full_name
         ORDER BY 2 DESC
         LIMIT 10",
        [$startDateTime, $endDateTime]
    ) ?: [];
    
    // Recent sales for selected date range (lean projection: omit heavy html blobs)
    $recentSales = $db->fetchAll(
        "SELECT s.id, s.order_number, s.customer_id, s.customer_name, s.user_id, 
                s.subtotal, s.tax, s.discount, s.total, s.profit, s.unexpected_profit, 
                s.payment_method, s.payment_status, s.amount_paid, s.amount_due, 
                s.sale_date, s.created_at, u.full_name as cashier_name 
         FROM sales s 
         LEFT JOIN users u ON s.user_id = u.id 
         WHERE s.sale_date >= ? AND s.sale_date <= ?
         ORDER BY s.sale_date DESC 
         LIMIT 20",
        [$startDateTime, $endDateTime]
    ) ?: [];
    
    // Recent orders (lean projection: omit heavy html blobs)
    $recentOrders = $db->fetchAll(
        "SELECT s.id, s.order_number, s.customer_id, s.customer_name, s.user_id, 
                s.subtotal, s.tax, s.discount, s.total, s.profit, s.unexpected_profit, 
                s.payment_method, s.payment_status, s.amount_paid, s.amount_due, 
                s.sale_date, s.created_at, u.full_name as cashier_name,
         CASE 
            WHEN s.payment_status = 'paid' THEN 'Completed'
            WHEN s.payment_status = 'partial' THEN 'Partial Payment'
            WHEN s.payment_status = 'debt' THEN 'Debt'
            ELSE 'Pending'
         END as status_display
         FROM sales s 
         LEFT JOIN users u ON s.user_id = u.id 
         WHERE s.sale_date >= ? AND s.sale_date <= ?
         ORDER BY s.sale_date DESC 
         LIMIT 10",
        [$startDateTime, $endDateTime]
    ) ?: [];
    
    // Low stock products (critical: exclude large base64 image data to keep payload fast and light)
    $lowStockProducts = $db->fetchAll(
        "SELECT p.id, p.name, p.sku, p.current_stock, p.minimum_stock, p.selling_price, c.name as category_name 
         FROM products p 
         LEFT JOIN categories c ON p.category_id = c.id 
         WHERE p.current_stock <= p.minimum_stock AND p.status = 'active' 
         ORDER BY p.current_stock ASC 
         LIMIT 10"
    ) ?: [];
    
    // Top selling products for selected date range
    $topProducts = $db->fetchAll(
        "SELECT si.product_id as id, COALESCE(p.name, si.product_name) as name, COALESCE(p.sku, '') as sku,
                SUM(si.quantity) as sold_quantity, SUM(si.total) as sold_value
         FROM sale_items si
         INNER JOIN sales s ON si.sale_id = s.id
         LEFT JOIN products p ON si.product_id = p.id
         WHERE s.sale_date >= ? AND s.sale_date <= ?
         GROUP BY si.product_id, p.name, si.product_name, p.sku
         ORDER BY sold_quantity DESC
         LIMIT 5",
        [$startDateTime, $endDateTime]
    ) ?: [];
    
    // Add rank to top products
    foreach ($topProducts as $idx => &$product) {
        $product['rank'] = $idx + 1;
    }
    
    $priceAdjustments = $db->fetchAll(
        "SELECT 
            si.id,
            si.sale_id,
            s.order_number,
            si.product_id,
            si.product_name,
            p.selling_price as original_price,
            si.unit_price as adjusted_price,
            si.quantity,
            (si.unit_price - p.selling_price) * si.quantity as price_difference,
            s.sale_date
         FROM sale_items si
         JOIN sales s ON si.sale_id = s.id
         JOIN products p ON si.product_id = p.id
         WHERE s.sale_date >= ? AND s.sale_date <= ?
         AND si.unit_price != p.selling_price
         ORDER BY s.sale_date DESC",
        [$startDateTime, $endDateTime]
    ) ?: [];
    
    // Calculate total unexpected profit/loss from price adjustments
    $totalUnexpectedProfit = 0;
    $totalUnexpectedLoss = 0;
    foreach ($priceAdjustments as $adj) {
        $diff = floatval($adj['price_difference']);
        if ($diff > 0) {
            $totalUnexpectedProfit += $diff;
        } else {
            $totalUnexpectedLoss += abs($diff);
        }
    }
    
    // Pending debts
    $pendingDebts = $db->fetchOne(
        "SELECT COUNT(*) as count, COALESCE(SUM(total - COALESCE(amount_paid, 0)), 0) as total 
         FROM sales WHERE payment_status IN ('debt', 'partial', 'pending') OR payment_method = 'debt'"
    ) ?: ['count' => 0, 'total' => 0];

    // Debt status breakdown (Paid / Pending / Overdue) for the selected range - powers the donut chart
    $debtBreakdown = $db->fetchOne(
        "SELECT 
            COALESCE(SUM(CASE WHEN payment_status = 'paid' THEN 1 ELSE 0 END), 0) as paid_count,
            COALESCE(SUM(CASE WHEN payment_status IN ('partial', 'pending', 'debt') THEN 1 ELSE 0 END), 0) as pending_count,
            COALESCE(SUM(CASE WHEN payment_status = 'cancelled' THEN 1 ELSE 0 END), 0) as overdue_count,
            COALESCE(SUM(CASE WHEN payment_status = 'paid' THEN total ELSE 0 END), 0) as paid_amount,
            COALESCE(SUM(CASE WHEN payment_status IN ('partial', 'pending', 'debt') THEN (total - COALESCE(amount_paid, 0)) ELSE 0 END), 0) as pending_amount,
            COALESCE(SUM(CASE WHEN payment_status = 'cancelled' THEN (total - COALESCE(amount_paid, 0)) ELSE 0 END), 0) as overdue_amount
         FROM sales 
         WHERE sale_date >= ? AND sale_date <= ?",
        [$startDateTime, $endDateTime]
    ) ?: ['paid_count' => 0, 'pending_count' => 0, 'overdue_count' => 0, 'paid_amount' => 0, 'pending_amount' => 0, 'overdue_amount' => 0];

    // Inventory turnover ratio = revenue generated relative to inventory value on hand
    $inventoryTurnover = 0;
    if (floatval($inventoryStats['inventory_value']) > 0) {
        $inventoryTurnover = floatval($rangeStats['total_revenue']) / floatval($inventoryStats['inventory_value']);
    }
    
    // Revenue growth calculation
    $revenueGrowth = 0;
    if ($yesterdayStats['revenue'] > 0) {
        $revenueGrowth = (($todayStats['revenue'] - $yesterdayStats['revenue']) / $yesterdayStats['revenue']) * 100;
    }
    
    // Daily sales for chart (for selected date range) - ANSI SQL compatible with PostgreSQL & MySQL
    $dailySalesRange = $db->fetchAll(
        "SELECT CAST(sale_date AS DATE) as date, COUNT(*) as orders, 
         COALESCE(SUM(total), 0) as revenue,
         COALESCE(SUM(profit), 0) as profit
         FROM sales 
         WHERE sale_date >= ? AND sale_date <= ?
         GROUP BY CAST(sale_date AS DATE) 
         ORDER BY 1 ASC",
        [$startDateTime, $endDateTime]
    ) ?: [];
    
    $salesLabels = [];
    $salesData = [];
    $profitData = [];
    foreach ($dailySalesRange as $day) {
        $salesLabels[] = date('M d', strtotime($day['date']));
        $salesData[] = floatval($day['revenue']);
        $profitData[] = floatval($day['profit']);
    }
    
    // Sales by category for selected date range
    $categoryData = $db->fetchAll(
        "SELECT COALESCE(c.name, 'Uncategorized') as name, COALESCE(SUM(si.total), 0) as value
         FROM sale_items si
         INNER JOIN sales s ON si.sale_id = s.id
         INNER JOIN products p ON si.product_id = p.id
         LEFT JOIN categories c ON p.category_id = c.id
         WHERE s.sale_date >= ? AND s.sale_date <= ?
         GROUP BY COALESCE(c.name, 'Uncategorized')
         HAVING COALESCE(SUM(si.total), 0) > 0
         ORDER BY 2 DESC",
        [$startDateTime, $endDateTime]
    ) ?: [];
    
    // Payment methods breakdown for selected date range
    $paymentMethodsRange = $db->fetchAll(
        "SELECT payment_method as name, COALESCE(SUM(total), 0) as value
         FROM sales 
         WHERE sale_date >= ? AND sale_date <= ?
         GROUP BY payment_method",
        [$startDateTime, $endDateTime]
    ) ?: [];
    
    // Hourly sales for today (used when single day is selected)
    $startDayStart = $start . ' 00:00:00';
    $startDayEnd   = $start . ' 23:59:59';
    $hourlySales = $db->fetchAll(
        "SELECT EXTRACT(HOUR FROM sale_date) as hour, COUNT(*) as orders, COALESCE(SUM(total), 0) as revenue
         FROM sales 
         WHERE sale_date >= ? AND sale_date <= ?
         GROUP BY EXTRACT(HOUR FROM sale_date)
         ORDER BY 1 ASC",
        [$startDayStart, $startDayEnd]
    ) ?: [];
    
    // Total customers
    $customerStats = $db->fetchOne(
        "SELECT 
            COUNT(*) as total_customers,
            (SELECT COUNT(*) FROM customers WHERE created_at >= ? AND created_at <= ?) as new_today
         FROM customers",
        [$todayStart, $todayEnd]
    ) ?: ['total_customers' => 0, 'new_today' => 0];
    
    echo json_encode([
        'success' => true,
        'total_revenue' => floatval($rangeStats['total_revenue']),
        'total_profit' => floatval($rangeStats['total_profit']),
        'total_orders' => intval($rangeStats['total_orders']),
        'active_debts' => floatval($rangeStats['active_debts']),
        'inventory_value' => floatval($inventoryStats['inventory_value']),
        'low_stock_count' => intval($inventoryStats['low_stock_count']),
        'product_count' => intval($inventoryStats['total_products']),
        'margin' => round($margin, 1),
        'inventory_turnover' => round($inventoryTurnover, 2),
        'avg_order' => floatval($rangeStats['avg_order']),
        'total_unexpected_profit' => $totalUnexpectedProfit,
        'total_unexpected_loss' => $totalUnexpectedLoss,
        'outstanding_debts' => floatval($pendingDebts['total']),
        'data' => [
            'today' => [
                'revenue' => floatval($todayStats['revenue']),
                'orders' => intval($todayStats['orders_count']),
                'profit' => floatval($todayStats['profit']),
                'unexpected_profit' => floatval($todayStats['unexpected_profit'] ?? 0),
                'growth' => round($revenueGrowth, 1)
            ],
            'week' => [
                'revenue' => floatval($weekStats['revenue']),
                'orders' => intval($weekStats['orders_count']),
                'profit' => floatval($weekStats['profit']),
                'unexpected_profit' => floatval($weekStats['unexpected_profit'] ?? 0)
            ],
            'month' => [
                'revenue' => floatval($monthStats['revenue']),
                'orders' => intval($monthStats['orders_count']),
                'profit' => floatval($monthStats['profit']),
                'unexpected_profit' => floatval($monthStats['unexpected_profit'] ?? 0)
            ],
            'inventory' => [
                'total_products' => intval($inventoryStats['total_products']),
                'inventory_value' => floatval($inventoryStats['inventory_value']),
                'potential_sales_value' => floatval($inventoryStats['potential_sales_value']),
                'low_stock_count' => intval($inventoryStats['low_stock_count']),
                'out_of_stock_count' => intval($inventoryStats['out_of_stock_count'])
            ],
            'customers' => [
                'total' => intval($customerStats['total_customers']),
                'new_today' => intval($customerStats['new_today'])
            ],
            'debts' => [
                'count' => intval($pendingDebts['count']),
                'total' => floatval($pendingDebts['total'])
            ],
            'debt_breakdown' => [
                'paid_count' => intval($debtBreakdown['paid_count']),
                'pending_count' => intval($debtBreakdown['pending_count']),
                'overdue_count' => intval($debtBreakdown['overdue_count']),
                'paid_amount' => floatval($debtBreakdown['paid_amount']),
                'pending_amount' => floatval($debtBreakdown['pending_amount']),
                'overdue_amount' => floatval($debtBreakdown['overdue_amount'])
            ],
            'cashier_performance' => $cashierPerformance,
            'cashier_performance_range' => $cashierPerf,
            'recent_sales' => $recentSales,
            'recent_orders' => $recentOrders,
            'low_stock_products' => $lowStockProducts,
            'top_products' => $topProducts,
            'price_adjustments' => $priceAdjustments,
            'daily_sales' => $dailySalesRange,
            'hourly_sales' => $hourlySales,
            'payment_methods' => $paymentMethodsRange,
            'payment_methods_range' => $paymentMethodsRange,
            'sales_trend' => [
                'labels' => $salesLabels,
                'data' => $salesData
            ],
            'category_distribution' => $categoryData,
            'rev_profit_trend' => [
                'labels' => $salesLabels,
                'revenue' => $salesData,
                'profit' => $profitData
            ]
        ]
    ]);
    
} catch (Exception $e) {
    echo json_encode(['success' => false, 'message' => 'Error: ' . $e->getMessage()]);
}
?>

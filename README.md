# LilyJoe Textiles ERP System

A complete, production-ready Enterprise Resource Planning (ERP) system designed for textile and retail businesses. Features Point of Sale (POS), Inventory Management, and Admin Dashboard modules.

## Version 2.0.0 — Zero-Cost Hybrid Python Architecture

- **100% Python Backend (FastAPI on Vercel Serverless Free)**: Replaced all legacy PHP endpoints and eliminated Railway hosting completely. POS frontend and `/api/*` run on the same origin for zero CORS preflight overhead.
- **Offline-First POS PWA (`pos.html` + `offline-queue.js`)**: `IndexedDB` local catalog caching and offline sales queue with `client_order_id` idempotency keys, local stock updates, instant thermal receipt printing offline, and automatic reconnection sync.
- **Streamlit Admin ERP & Inventory Hub (`streamlit_app/`)**: Dedicated Python management portal hosted on Streamlit Community Cloud Free featuring Executive Dashboard (Plotly), Inventory & Multi-Unit CRUD, Code128 SVG Printable Barcodes, Sales & Debt Settlement, Multi-Sheet Excel/CSV Reports, Staff Roles, Audit Logs, and Company Settings.
- **Supabase Free-Tier Keep-Alive**: Automated GitHub Actions cron (`.github/workflows/supabase-keepalive.yml`) pings `/api/health` every 3 days to prevent 7-day inactivity auto-pausing, paired with SQLAlchemy + `psycopg` tuned for Supavisor Transaction Pooler (port `6543`).

### Local Development

```bash
# 1. Start POS PWA + FastAPI Backend (http://localhost:8000)
.venv/Scripts/uvicorn backend.main:app --reload --port 8000

# 2. Start Streamlit Admin ERP Hub (http://localhost:8501)
.venv/Scripts/streamlit run streamlit_app/app.py
```

## Version 1.2.1 Features

- **Self-Healing Transparent Database Reconnection**: Added automated query-level detection and reconnect handling in `api/config/database.php` for PostgreSQL `57P01` (Admin Shutdown) and pooler disconnects (`08006`, `08001`), ensuring transient Supabase/Supavisor socket recycles never crash frontend requests.

## Version 1.2.0 Features

- **Supabase High-Availability & Pooler Resilience**: Added fast-fail connection timeout guards (`PDO::ATTR_TIMEOUT`) in `api/config/database.php` preventing PHP worker saturation during Supabase auto-pausing or database maintenance restarts.
- **Connection Diagnostics & Realtime Decoupling**: Hardened against Supabase 57P01 administrator connection terminations and Supavisor tenant queue timeouts.

## Version 1.0.8 Features

- **Universal Preflight & Full CORS Header Resolution**: Eliminated `TypeError: Failed to fetch` on cross-origin setups (Vercel frontend communicating with Railway backend) by dynamically reflecting requested headers (`Access-Control-Request-Headers`) and allowing all browser headers (`Cache-Control`, `Pragma`, `X-Device-Time`, `X-Requested-With`, `If-None-Match`, `Accept`, `Origin`).
- **Resilient Dashboard Network Recovery**: Added automatic 3-stage retry mechanism with exponential backoff in `erp-hub.html` to smoothly handle transient network hiccups or backend container cold-starts.
- **Graceful Dashboard Fallbacks**: Ensured the ERP Hub never falls into a blank screen or error lock state by seamlessly falling back to cached metrics or zero-state displays while reconnecting in the background.

## Version 1.0.6 Features

- **Supabase (PostgreSQL), Railway & Vercel Compatibility**: Fully resolved all SQL dialect incompatibilities in dashboard, sales, and sessions queries, making analytics 100% ANSI/PostgreSQL-compliant.
- **Ultra-Lean Dashboard Payload**: Optimized data projections in `api/dashboard/index.php` by stripping heavy multi-megabyte base64 image strings and receipt HTML blobs, reducing dashboard API payload size from 4.6MB+ down to ~20KB (99.6% reduction in transfer time).
- **LocalStorage Quota Protection**: Sanitized user session objects and dashboard caches to prevent browser `QuotaExceededError` crashes on login, module switching, and page refresh.
- **Self-Healing Authentication Sessions**: Auto-provisions the `sessions` table in Supabase (PostgreSQL) and MySQL on the fly, with case-insensitive FastCGI/Nginx header resolution.
- **Accurate Local Timezone Formatting**: Replaced UTC `.toISOString()` with device local calendar dates so default date filters align with local Kenyan business hours.
- **POS Error Resilience**: Silenced intrusive interface error boundary alerts for smooth operation
- **Zero-Payment Debt Orders**: Fully supported 0 KES payment received across Cash, M-Pesa, and Split Pay to seamlessly track full debt sales with debtor details
- **Cart Cleanup**: Cleaned cart action controls next to split payments
- **ERP Hub Instant Data Loading**: Bulletproofed module switching, default date initialization, and responsive data resolution across KPI cards and charts
- **Barcode Scanner Support**: Native camera barcode scanning for mobile & desktop connected cameras, plus handheld USB/Bluetooth scanner support
- **Barcode Management & Printing**: Auto-generated unique barcode tags for products and printable/downloadable barcode label sheets
- **Multi-Module System**: ERP Dashboard, Point of Sale, and Inventory Management
- **Optimized Performance**: Instant cached dashboard loading, full skeleton screens, and client-side media compression
- **Role-Based Access**: Super Admin, Admin, Cashier, and Inventory Manager roles
- **Real-Time Sync**: Automatic data synchronization across sessions and tabs
- **Dark/Light Mode**: Full theme support across all modules
- **PWA Ready**: Installable on mobile devices with offline support
- **Responsive Design**: Works on desktop, tablet, and mobile devices
- **Invoice & Receipt Generation**: Professional PDF invoices and thermal receipts

## License

Proprietary - LilyJoe Textiles Ltd.

---

© 2026 LilyJoe Textiles. All rights reserved.

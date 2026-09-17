/**
 * LilyJoe Textiles ERP - Frontend Configuration
 * Resolves the backend API URL dynamically for Local, Railway, and Vercel environments.
 */
window.LILYJOE_CONFIG = {
    // Live production Railway backend API
    PRODUCTION_API: 'https://lilyjoe-textiles-production.up.railway.app/api',

    /**
     * Resolves the active API base URL.
     * 1. If an override is set in localStorage ('lilyjoe_api_url' or 'flowtive_api_url'), use it.
     * 2. If running locally (localhost / 127.0.0.1 / file://) on XAMPP, use relative 'api'.
     * 3. In cloud production (e.g. Vercel), directly use the live Railway backend API.
     */
    getApiBase: function() {
        const customUrl = localStorage.getItem('lilyjoe_api_url') || localStorage.getItem('flowtive_api_url');
        if (customUrl && customUrl !== 'api' && customUrl !== '/api') {
            return customUrl.replace(/\/+$/, '');
        }

        // Detect local environment (XAMPP / local Apache)
        const hostname = (window.location && window.location.hostname) ? window.location.hostname : '';
        if (hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '') {
            return 'api';
        }

        // Production environment (Vercel) directly calls Railway backend
        return this.PRODUCTION_API;
    },

    /**
     * Helper to configure the backend API URL at runtime from the browser console or settings.
     * Example: LILYJOE_CONFIG.setApiBase('https://lilyjoe-api.up.railway.app/api')
     */
    setApiBase: function(url) {
        if (!url || url.trim() === '') {
            localStorage.removeItem('lilyjoe_api_url');
            console.log('[Config] Reset API base to default relative "api"');
        } else {
            const clean = url.trim().replace(/\/+$/, '');
            localStorage.setItem('lilyjoe_api_url', clean);
            console.log('[Config] API base set to:', clean);
        }
    }
};

// Global 401 Unauthorized interceptor: automatically handles expired sessions across all modules
if (typeof window !== 'undefined' && window.fetch) {
    const _originalFetch = window.fetch;
    window.fetch = async function(...args) {
        const response = await _originalFetch.apply(this, args);
        if (response && response.status === 401) {
            const url = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url ? args[0].url : '');
            if (!url.includes('auth/login.php')) {
                console.warn('[Auth] 401 Unauthorized received for', url, '- redirecting to login');
                localStorage.removeItem('lilyjoe_token');
                localStorage.removeItem('lilyjoe_user');
                localStorage.removeItem('lilyjoe_user_modules');
                localStorage.removeItem('lilyjoe_current_module');
                localStorage.removeItem('flowtive_token');
                localStorage.removeItem('flowtive_user');
                localStorage.removeItem('flowtive_user_modules');
                localStorage.removeItem('flowtive_current_module');
                if (!window.location.pathname.endsWith('login.html')) {
                    window.location.href = 'login.html?expired=1';
                }
            }
        }
        return response;
    };
}

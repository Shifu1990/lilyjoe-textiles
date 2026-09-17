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
    },

    /**
     * Synchronize app icons across the DOM (favicon, apple-touch-icon, and UI logos)
     */
    syncAppIcons: function(customLogoUrl) {
        try {
            let logoUrl = customLogoUrl || localStorage.getItem('lilyjoe_company_logo') || 'public/company-logo.png';
            if (logoUrl && (logoUrl.startsWith('data:') || logoUrl.length > 1000)) {
                logoUrl = 'public/company-logo.png';
            }
            if (!logoUrl) return;

            // Favicon and apple-touch-icon
            let iconLink = document.querySelector('link[rel="icon"][sizes="192x192"]');
            if (!iconLink) {
                iconLink = document.createElement('link');
                iconLink.rel = 'icon';
                iconLink.type = 'image/png';
                iconLink.sizes = '192x192';
                document.head.appendChild(iconLink);
            }
            iconLink.href = logoUrl;

            let appleLink = document.querySelector('link[rel="apple-touch-icon"]');
            if (!appleLink) {
                appleLink = document.createElement('link');
                appleLink.rel = 'apple-touch-icon';
                document.head.appendChild(appleLink);
            }
            appleLink.href = logoUrl;

            // Update page header brand logos
            const logoSelectors = ['#hubHeaderLogoImg', '#posHeaderLogoImg', '#invHeaderLogoImg', '#loginBrandLogo', '.brand-logo-img'];
            logoSelectors.forEach(sel => {
                document.querySelectorAll(sel).forEach(img => {
                    img.src = logoUrl;
                    img.classList.remove('hidden');
                    if (img.nextElementSibling && (img.nextElementSibling.tagName === 'I' || img.nextElementSibling.classList.contains('fa'))) {
                        img.nextElementSibling.classList.add('hidden');
                    }
                });
            });
        } catch(e) {
            console.warn('[PWA] syncAppIcons warning:', e);
        }
    },

    /**
     * Check if currently running inside an installed PWA window
     */
    isStandalone: function() {
        return window.matchMedia('(display-mode: standalone)').matches 
            || window.navigator.standalone === true 
            || Boolean(window.navigator.userAgent.match(/wv/))
            || document.referrer.includes('android-app://');
    },

    /**
     * Open interactive modal to install app on device home screen
     */
    openInstallGuideModal: function() {
        if (this.isStandalone()) {
            if (typeof showToast === 'function') {
                showToast('LilyJoe Textiles is already installed and running as a standalone app!', 'info');
            } else {
                alert('LilyJoe Textiles is already installed on your device!');
            }
            return;
        }

        let modal = document.getElementById('lilyjoeInstallModal');
        if (!modal) {
            modal = document.createElement('div');
            modal.id = 'lilyjoeInstallModal';
            modal.style.position = 'fixed';
            modal.style.inset = '0';
            modal.style.zIndex = '999999';
            modal.style.display = 'flex';
            modal.style.alignItems = 'center';
            modal.style.justifyContent = 'center';
            modal.style.padding = '16px';
            modal.style.backgroundColor = 'rgba(0, 0, 0, 0.75)';
            modal.style.backdropFilter = 'blur(6px)';
            modal.style.webkitBackdropFilter = 'blur(6px)';
            document.body.appendChild(modal);
        }

        let logoUrl = localStorage.getItem('lilyjoe_company_logo') || 'public/company-logo.png';
        if (logoUrl && (logoUrl.startsWith('data:') || logoUrl.length > 1000)) {
            logoUrl = 'public/company-logo.png';
        }
        const ua = navigator.userAgent.toLowerCase();
        const isIOS = /iphone|ipad|ipod/.test(ua) && !window.MSStream;
        const isAndroid = /android/.test(ua);
        const hasNativePrompt = Boolean(window.deferredPrompt);

        modal.innerHTML = `
            <div style="background:#111827; color:#f3f4f6; border:1px solid #374151; border-radius:18px; max-width:440px; width:100%; overflow:hidden; box-shadow:0 25px 50px -12px rgba(0,0,0,0.5); font-family:Inter,system-ui,sans-serif;">
                <div style="padding:20px 20px 14px; display:flex; align-items:flex-start; justify-content:space-between; border-bottom:1px solid #1f2937;">
                    <div style="display:flex; align-items:center; gap:14px;">
                        <img src="${logoUrl}" onerror="this.src='public/icon-192x192.png'" alt="App Icon" style="width:52px; height:52px; border-radius:13px; object-fit:cover; box-shadow:0 4px 10px rgba(0,0,0,0.3); border:1px solid #374151;">
                        <div>
                            <h3 style="margin:0; font-size:16px; font-weight:700; color:#fff;">Install LilyJoe Textiles</h3>
                            <p style="margin:3px 0 0; font-size:12px; color:#9ca3af;">Add to your device home screen</p>
                        </div>
                    </div>
                    <button onclick="document.getElementById('lilyjoeInstallModal').remove()" style="background:transparent; border:none; color:#9ca3af; font-size:22px; cursor:pointer; padding:0 6px; line-height:1;" title="Close">&times;</button>
                </div>

                <div style="padding:18px 20px;">
                    ${hasNativePrompt ? `
                    <div style="background:rgba(16,185,129,0.12); border:1px solid rgba(16,185,129,0.3); border-radius:12px; padding:12px 14px; margin-bottom:16px; display:flex; align-items:center; justify-content:space-between; gap:10px;">
                        <div>
                            <p style="margin:0; font-size:13px; font-weight:600; color:#34d399;">1-Click Instant Install</p>
                            <p style="margin:2px 0 0; font-size:11px; color:#a7f3d0;">Browser prompt is ready to install</p>
                        </div>
                        <button onclick="LILYJOE_CONFIG.triggerNativePrompt()" style="background:#10b981; color:#fff; border:none; padding:8px 14px; border-radius:9px; font-size:12px; font-weight:600; cursor:pointer; flex-shrink:0;">
                            Install Now
                        </button>
                    </div>
                    ` : ''}

                    <p style="margin:0 0 12px; font-size:12px; font-weight:600; color:#d1d5db; text-transform:uppercase; letter-spacing:0.5px;">
                        ${isIOS ? 'Install on iPhone / iPad' : (isAndroid ? 'Install on Android' : 'Install on Desktop / Laptop')}
                    </p>

                    ${isIOS ? `
                    <div style="display:flex; flex-direction:column; gap:10px; font-size:13px; color:#e5e7eb;">
                        <div style="display:flex; align-items:center; gap:12px; background:#1f2937; padding:10px 12px; border-radius:10px;">
                            <span style="background:#374151; color:#60a5fa; width:26px; height:26px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-size:11px; font-weight:700;">1</span>
                            <span>Tap the <strong>Share</strong> button <i class="fas fa-arrow-up-from-bracket" style="color:#60a5fa; margin:0 4px;"></i> at bottom of Safari</span>
                        </div>
                        <div style="display:flex; align-items:center; gap:12px; background:#1f2937; padding:10px 12px; border-radius:10px;">
                            <span style="background:#374151; color:#34d399; width:26px; height:26px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-size:11px; font-weight:700;">2</span>
                            <span>Scroll down and tap <strong>"Add to Home Screen"</strong> <i class="fas fa-square-plus" style="color:#34d399; margin:0 4px;"></i></span>
                        </div>
                        <div style="display:flex; align-items:center; gap:12px; background:#1f2937; padding:10px 12px; border-radius:10px;">
                            <span style="background:#374151; color:#fbbf24; width:26px; height:26px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-size:11px; font-weight:700;">3</span>
                            <span>Tap <strong>"Add"</strong> in top-right corner</span>
                        </div>
                    </div>
                    ` : (isAndroid ? `
                    <div style="display:flex; flex-direction:column; gap:10px; font-size:13px; color:#e5e7eb;">
                        <div style="display:flex; align-items:center; gap:12px; background:#1f2937; padding:10px 12px; border-radius:10px;">
                            <span style="background:#374151; color:#60a5fa; width:26px; height:26px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-size:11px; font-weight:700;">1</span>
                            <span>Tap the <strong>three dots</strong> menu <i class="fas fa-ellipsis-vertical" style="color:#60a5fa; margin:0 4px;"></i> in Chrome top-right</span>
                        </div>
                        <div style="display:flex; align-items:center; gap:12px; background:#1f2937; padding:10px 12px; border-radius:10px;">
                            <span style="background:#374151; color:#34d399; width:26px; height:26px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-size:11px; font-weight:700;">2</span>
                            <span>Tap <strong>"Install app"</strong> or <strong>"Add to Home screen"</strong></span>
                        </div>
                        <div style="display:flex; align-items:center; gap:12px; background:#1f2937; padding:10px 12px; border-radius:10px;">
                            <span style="background:#374151; color:#fbbf24; width:26px; height:26px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-size:11px; font-weight:700;">3</span>
                            <span>Confirm <strong>"Install"</strong> to place the app on your home screen</span>
                        </div>
                    </div>
                    ` : `
                    <div style="display:flex; flex-direction:column; gap:10px; font-size:13px; color:#e5e7eb;">
                        <div style="display:flex; align-items:center; gap:12px; background:#1f2937; padding:10px 12px; border-radius:10px;">
                            <span style="background:#374151; color:#60a5fa; width:26px; height:26px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-size:11px; font-weight:700;">1</span>
                            <span>In browser address bar at top right, click the <strong>Install</strong> icon <i class="fas fa-desktop" style="color:#34d399; margin:0 4px;"></i></span>
                        </div>
                        <div style="display:flex; align-items:center; gap:12px; background:#1f2937; padding:10px 12px; border-radius:10px;">
                            <span style="background:#374151; color:#34d399; width:26px; height:26px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-size:11px; font-weight:700;">2</span>
                            <span>Click <strong>"Install"</strong> to add to Desktop & Taskbar</span>
                        </div>
                    </div>
                    `)}
                </div>

                <div style="padding:14px 20px; background:#0f172a; border-top:1px solid #1f2937; display:flex; justify-content:flex-end; gap:10px;">
                    <button onclick="document.getElementById('lilyjoeInstallModal').remove()" style="background:#374151; color:#f3f4f6; border:none; padding:8px 16px; border-radius:8px; font-size:12px; font-weight:600; cursor:pointer;">
                        Got It
                    </button>
                </div>
            </div>
        `;
    },

    triggerNativePrompt: async function() {
        const promptEvent = window.deferredPrompt;
        if (promptEvent) {
            try {
                promptEvent.prompt();
                const choice = await promptEvent.userChoice;
                if (choice && choice.outcome === 'accepted') {
                    localStorage.setItem('lilyjoe_pwa_installed', 'true');
                    const modal = document.getElementById('lilyjoeInstallModal');
                    if (modal) modal.remove();
                    if (typeof showToast === 'function') {
                        showToast('Thank you for installing LilyJoe Textiles!', 'success');
                    }
                }
            } catch(e) {
                console.error('[PWA] triggerNativePrompt error:', e);
            }
        }
    }
};

// Universal PWA Install Prompt Function callable anywhere
window.installPWA = async function() {
    if (window.LILYJOE_CONFIG && window.LILYJOE_CONFIG.isStandalone()) {
        if (typeof showToast === 'function') {
            showToast('LilyJoe Textiles is already running as an installed standalone app!', 'info');
        } else {
            alert('LilyJoe Textiles is already installed on your device!');
        }
        return;
    }

    if (window.deferredPrompt) {
        try {
            window.deferredPrompt.prompt();
            const choiceResult = await window.deferredPrompt.userChoice;
            if (choiceResult && choiceResult.outcome === 'accepted') {
                localStorage.setItem('lilyjoe_pwa_installed', 'true');
                if (typeof showToast === 'function') {
                    showToast('LilyJoe Textiles installed to device home screen successfully!', 'success');
                }
                const card = document.getElementById('inlineInstallCard');
                if (card) card.remove();
                const pwaPrompt = document.getElementById('pwaPrompt');
                if (pwaPrompt) pwaPrompt.classList.remove('show');
                const modal = document.getElementById('lilyjoeInstallModal');
                if (modal) modal.remove();
                return;
            }
        } catch(e) {
            console.warn('[PWA] Prompt error:', e);
        }
    }

    // Open guided install modal
    if (window.LILYJOE_CONFIG && window.LILYJOE_CONFIG.openInstallGuideModal) {
        window.LILYJOE_CONFIG.openInstallGuideModal();
    }
};

// Capture beforeinstallprompt globally
window.deferredPrompt = window.deferredPrompt || null;
window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    window.deferredPrompt = e;
    try { localStorage.removeItem('lilyjoe_pwa_installed'); } catch(ex){}
    console.log('[PWA] beforeinstallprompt captured in config.js');
});

// Capture appinstalled globally
window.addEventListener('appinstalled', () => {
    console.log('[PWA] appinstalled event fired');
    try { localStorage.setItem('lilyjoe_pwa_installed', 'true'); } catch(ex){}
    window.deferredPrompt = null;
    const card = document.getElementById('inlineInstallCard');
    if (card) card.remove();
    const pwaPrompt = document.getElementById('pwaPrompt');
    if (pwaPrompt) pwaPrompt.classList.remove('show');
    const modal = document.getElementById('lilyjoeInstallModal');
    if (modal) modal.remove();
    if (typeof showToast === 'function') {
        showToast('LilyJoe Textiles installed to device home screen successfully!', 'success');
    }
});

// Auto-sync company logo icons on DOMContentLoaded
if (typeof document !== 'undefined') {
    document.addEventListener('DOMContentLoaded', () => {
        if (window.LILYJOE_CONFIG && window.LILYJOE_CONFIG.syncAppIcons) {
            window.LILYJOE_CONFIG.syncAppIcons();
        }
    });
}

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

/**
 * LilyJoe Textiles ERP - Frontend Configuration
 * Resolves the backend API URL dynamically for Local, Railway, and Vercel environments.
 */

// Register Service Worker early for PWA installability, offline caching, and browser tab icon activation
if (typeof navigator !== 'undefined' && 'serviceWorker' in navigator) {
    navigator.serviceWorker.register('sw.js', { scope: './' })
        .then(reg => {
            console.log('[PWA] Service Worker registered with scope:', reg.scope);
            if (reg.update) reg.update();
        })
        .catch(err => {
            console.warn('[PWA] Service Worker registration failed:', err);
        });
}

window.LILYJOE_CONFIG = {
    // Current application version
    VERSION: '2.0.0',

    // Same-origin FastAPI backend (Vercel Serverless Python & local uvicorn)
    PRODUCTION_API: '/api',

    // Streamlit Admin ERP Hub URL (override via localStorage 'lilyjoe_streamlit_url')
    STREAMLIT_ERP_URL: 'https://lilyjoe-textiles-devmevngidyks5z3sjzsrg.streamlit.app',

    /**
     * Resolves the active API base URL.
     * 1. If a custom override is set in localStorage ('lilyjoe_api_url'), use it.
     * 2. Otherwise use same-origin '/api' (works identically on local uvicorn and Vercel Serverless FastAPI).
     */
    getApiBase: function() {
        const customUrl = localStorage.getItem('lilyjoe_api_url');
        if (customUrl && customUrl.trim() !== '') {
            // Auto-clear deprecated Railway URL if lingering in browser storage
            if (customUrl.includes('up.railway.app')) {
                localStorage.removeItem('lilyjoe_api_url');
                localStorage.removeItem('flowtive_api_url');
            } else {
                return customUrl.trim().replace(/\/+$/, '');
            }
        }
        return '/api';
    },

    /**
     * Resolves the Streamlit Admin ERP & Inventory URL.
     */
    getStreamlitUrl: function(page) {
        const custom = localStorage.getItem('lilyjoe_streamlit_url');
        const base = (custom && custom.trim() ? custom.trim() : this.STREAMLIT_ERP_URL).replace(/\/+$/, '');
        return page ? `${base}/?page=${encodeURIComponent(page)}` : base;
    },

    setStreamlitUrl: function(url) {
        if (!url || !url.trim()) {
            localStorage.removeItem('lilyjoe_streamlit_url');
        } else {
            localStorage.setItem('lilyjoe_streamlit_url', url.trim().replace(/\/+$/, ''));
        }
    },

    /**
     * Helper to configure the backend API URL at runtime from the browser console or settings.
     * Example: LILYJOE_CONFIG.setApiBase('https://lilyjoe-textiles.vercel.app/api')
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
     * Format client device's local clock as "YYYY-MM-DD HH:mm:ss"
     */
    getDeviceTimestamp: function() {
        const d = new Date();
        const year = d.getFullYear();
        const month = String(d.getMonth() + 1).padStart(2, '0');
        const day = String(d.getDate()).padStart(2, '0');
        const hours = String(d.getHours()).padStart(2, '0');
        const minutes = String(d.getMinutes()).padStart(2, '0');
        const seconds = String(d.getSeconds()).padStart(2, '0');
        return `${year}-${month}-${day} ${hours}:${minutes}:${seconds}`;
    },
    /**
     * Resolve image URLs to absolute backend URLs or local assets.
     * Passes through base64 data URIs and absolute http/https URLs.
     */
    resolveImageUrl: function(url) {
        if (!url || typeof url !== 'string') return '';
        const clean = url.trim();
        if (clean.startsWith('data:') || clean.startsWith('blob:') || clean.startsWith('http://') || clean.startsWith('https://')) {
            return clean;
        }
        const base = this.getApiBase().replace(/\/+$/, '');
        if (clean.startsWith('api/')) {
            if (base === 'api' || base === '/api') return '/' + clean;
            return `${base}/${clean.substring(4)}`;
        }
        if (clean.startsWith('products/image')) {
            return `${base}/${clean}`;
        }
        return clean;
    },
    /**
     * Client-side media compression utility (v1.0.4)
     * Resizes large images (camera photos) and compresses them to high-efficiency WebP/JPEG.
     * Shrinks 5-10MB files to ~30-60KB, eliminating upload/download lag and blank state delays.
     */
    compressImage: function(input, maxDim = 800, quality = 0.82) {
        return new Promise((resolve, reject) => {
            const processDataUrl = (dataUrl) => {
                const img = new Image();
                img.onload = () => {
                    let w = img.width;
                    let h = img.height;
                    if (w > maxDim || h > maxDim) {
                        if (w > h) {
                            h = Math.round((h * maxDim) / w);
                            w = maxDim;
                        } else {
                            w = Math.round((w * maxDim) / h);
                            h = maxDim;
                        }
                    }
                    const canvas = document.createElement('canvas');
                    canvas.width = w;
                    canvas.height = h;
                    const ctx = canvas.getContext('2d');
                    ctx.imageSmoothingEnabled = true;
                    ctx.imageSmoothingQuality = 'high';
                    ctx.drawImage(img, 0, 0, w, h);
                    
                    let compressed = '';
                    try {
                        compressed = canvas.toDataURL('image/webp', quality);
                        if (!compressed.startsWith('data:image/webp')) {
                            compressed = canvas.toDataURL('image/jpeg', quality);
                        }
                    } catch (_) {
                        compressed = canvas.toDataURL('image/jpeg', quality);
                    }
                    resolve(compressed);
                };
                img.onerror = (err) => reject(err);
                img.src = dataUrl;
            };

            if (typeof input === 'string') {
                processDataUrl(input);
            } else if (input instanceof Blob || input instanceof File) {
                const reader = new FileReader();
                reader.onload = (e) => processDataUrl(e.target.result);
                reader.onerror = (err) => reject(err);
                reader.readAsDataURL(input);
            } else {
                reject(new Error('Invalid image input'));
            }
        });
    },
    /**
     * Synchronize app icons across the DOM (favicon, apple-touch-icon, and UI logos)
     */
    syncAppIcons: function(customLogoUrl) {
        try {
            let logoUrl = customLogoUrl || localStorage.getItem('lilyjoe_company_logo') || 'public/company-logo.png';
            if (!logoUrl || logoUrl.startsWith('[') || logoUrl === 'null' || logoUrl === 'undefined') {
                logoUrl = 'public/company-logo.png';
            }

            // Favicon for browser tabs
            let favIcon = document.querySelector('link[rel="icon"]:not([sizes])');
            if (!favIcon) {
                favIcon = document.createElement('link');
                favIcon.rel = 'icon';
                favIcon.type = 'image/png';
                document.head.appendChild(favIcon);
            }
            favIcon.href = logoUrl;

            // Shortcut icon for legacy/desktop browsers
            let shortcut = document.querySelector('link[rel="shortcut icon"]');
            if (!shortcut) {
                shortcut = document.createElement('link');
                shortcut.rel = 'shortcut icon';
                shortcut.type = 'image/png';
                document.head.appendChild(shortcut);
            }
            shortcut.href = logoUrl;

            // 192x192 icon
            let iconLink = document.querySelector('link[rel="icon"][sizes="192x192"]');
            if (!iconLink) {
                iconLink = document.createElement('link');
                iconLink.rel = 'icon';
                iconLink.type = 'image/png';
                iconLink.sizes = '192x192';
                document.head.appendChild(iconLink);
            }
            iconLink.href = logoUrl;

            // Apple touch icon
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
     * Normal popup for PWA apps
     */
    showPwaInstallPopup: function() {
        if (this.isStandalone()) return;
        if (sessionStorage.getItem('pwa_popup_dismissed') === 'true') return;
        if (localStorage.getItem('lilyjoe_pwa_installed') === 'true' && !window.deferredPrompt) return;

        let popup = document.getElementById('pwaInstallPopup');
        if (!popup) {
            popup = document.createElement('div');
            popup.id = 'pwaInstallPopup';
            popup.style.position = 'fixed';
            popup.style.bottom = '20px';
            popup.style.right = '20px';
            popup.style.zIndex = '999999';
            popup.style.maxWidth = '380px';
            popup.style.width = 'calc(100% - 32px)';
            popup.style.boxSizing = 'border-box';
            popup.style.fontFamily = 'Inter, system-ui, -apple-system, sans-serif';
            popup.style.transition = 'all 0.35s cubic-bezier(0.16, 1, 0.3, 1)';
            popup.style.transform = 'translateY(30px)';
            popup.style.opacity = '0';
            document.body.appendChild(popup);
        }

        let logoUrl = localStorage.getItem('lilyjoe_company_logo') || 'public/company-logo.png';
        if (!logoUrl || logoUrl.startsWith('[') || logoUrl === 'null' || logoUrl === 'undefined') {
            logoUrl = 'public/company-logo.png';
        }

        popup.innerHTML = `
            <div style="background:#0f172a; color:#f8fafc; border:1px solid rgba(255,255,255,0.12); border-radius:16px; padding:16px; box-shadow:0 20px 35px -8px rgba(0,0,0,0.6), 0 0 0 1px rgba(255,255,255,0.06); backdrop-filter:blur(12px); -webkit-backdrop-filter:blur(12px);">
                <div style="display:flex; align-items:flex-start; gap:12px; margin-bottom:14px;">
                    <img src="${logoUrl}" onerror="this.src='public/icon-192x192.png'" alt="App Icon" style="width:44px; height:44px; border-radius:11px; object-fit:cover; border:1px solid rgba(255,255,255,0.15); box-shadow:0 4px 10px rgba(0,0,0,0.3); flex-shrink:0;">
                    <div style="flex:1; min-width:0;">
                        <h4 style="margin:0; font-size:14px; font-weight:700; color:#ffffff; line-height:1.25;">Install LilyJoe Textiles</h4>
                        <p style="margin:3px 0 0; font-size:12px; color:#94a3b8; line-height:1.35;">Add to your device for quick access, offline mode & standalone window.</p>
                    </div>
                    <button onclick="window.dismissPwaPopup()" style="background:transparent; border:none; color:#94a3b8; font-size:20px; line-height:1; cursor:pointer; padding:2px 4px; margin-top:-4px; margin-right:-4px; border-radius:6px;" title="Close">&times;</button>
                </div>
                <div style="display:flex; align-items:center; justify-content:flex-end; gap:8px;">
                    <button onclick="window.dismissPwaPopup()" style="background:transparent; color:#94a3b8; border:1px solid rgba(255,255,255,0.12); padding:6px 14px; border-radius:8px; font-size:12px; font-weight:600; cursor:pointer; transition:all 0.15s ease;">Not now</button>
                    <button onclick="window.installPWA()" style="background:#10b981; color:#ffffff; border:none; padding:6px 16px; border-radius:8px; font-size:12px; font-weight:600; cursor:pointer; display:inline-flex; align-items:center; gap:6px; box-shadow:0 2px 8px rgba(16,185,129,0.35); transition:all 0.15s ease;">
                        <i class="fas fa-download" style="font-size:11px;"></i> Install
                    </button>
                </div>
            </div>
        `;

        requestAnimationFrame(() => {
            popup.style.transform = 'translateY(0)';
            popup.style.opacity = '1';
        });
    },

    dismissPwaPopup: function(permanent) {
        const popup = document.getElementById('pwaInstallPopup');
        if (popup) {
            popup.style.transform = 'translateY(30px)';
            popup.style.opacity = '0';
            setTimeout(() => popup.remove(), 350);
        }
        sessionStorage.setItem('pwa_popup_dismissed', 'true');
        if (permanent) {
            localStorage.setItem('lilyjoe_pwa_installed', 'true');
        }
    }
};

window.dismissPwaPopup = function(permanent) {
    if (window.LILYJOE_CONFIG && window.LILYJOE_CONFIG.dismissPwaPopup) {
        window.LILYJOE_CONFIG.dismissPwaPopup(permanent);
    }
};

// Safe backward-compatible no-op for any legacy or cached checkPWA callers
window.checkPWA = function() {};

// Global installPWA function for normal popup trigger
window.installPWA = async function() {
    if (window.LILYJOE_CONFIG && window.LILYJOE_CONFIG.isStandalone()) {
        if (typeof showToast === 'function') {
            showToast('LilyJoe Textiles is already running as an installed standalone app!', 'info');
        }
        return;
    }

    if (window.deferredPrompt) {
        try {
            const promptEvent = window.deferredPrompt;
            promptEvent.prompt();
            const choiceResult = await promptEvent.userChoice;
            if (choiceResult && choiceResult.outcome === 'accepted') {
                localStorage.setItem('lilyjoe_pwa_installed', 'true');
                if (typeof showToast === 'function') {
                    showToast('LilyJoe Textiles installed to device successfully!', 'success');
                }
            }
            window.deferredPrompt = null;
            if (window.LILYJOE_CONFIG && window.LILYJOE_CONFIG.dismissPwaPopup) {
                window.LILYJOE_CONFIG.dismissPwaPopup(true);
            }
        } catch(err) {
            console.warn('[PWA] Prompt error:', err);
        }
        return;
    }

    // If deferredPrompt is not yet available, guide the user
    const ua = navigator.userAgent.toLowerCase();
    if (/iphone|ipad|ipod/.test(ua) && !window.MSStream) {
        if (typeof showToast === 'function') {
            showToast('To install: tap Share (⎋) below, then tap "Add to Home Screen" (+)', 'info');
        }
    } else {
        if (typeof showToast === 'function') {
            showToast('To install: click the Install icon in your browser address bar or menu', 'info');
        }
    }
};

// Capture beforeinstallprompt globally
window.deferredPrompt = window.deferredPrompt || null;
window.addEventListener('beforeinstallprompt', (e) => {
    // Prevent the default mini-infobar on mobile so our normal popup and browser tab/address bar install icon take over
    e.preventDefault();
    window.deferredPrompt = e;
    console.log('[PWA] beforeinstallprompt captured in config.js');

    // Show normal PWA popup
    setTimeout(() => {
        if (window.LILYJOE_CONFIG && window.LILYJOE_CONFIG.showPwaInstallPopup) {
            window.LILYJOE_CONFIG.showPwaInstallPopup();
        }
    }, 1200);
});

// Capture appinstalled globally
window.addEventListener('appinstalled', () => {
    console.log('[PWA] appinstalled event fired');
    try { localStorage.setItem('lilyjoe_pwa_installed', 'true'); } catch(ex){}
    window.deferredPrompt = null;
    if (window.LILYJOE_CONFIG && window.LILYJOE_CONFIG.dismissPwaPopup) {
        window.LILYJOE_CONFIG.dismissPwaPopup(true);
    }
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

// Global fetch interceptor: attaches client device timestamp (X-Device-Time) and handles expired sessions (401)
if (typeof window !== 'undefined' && window.fetch) {
    const _originalFetch = window.fetch;
    window.fetch = async function(...args) {
        try {
            const devTime = (window.LILYJOE_CONFIG && window.LILYJOE_CONFIG.getDeviceTimestamp)
                ? window.LILYJOE_CONFIG.getDeviceTimestamp()
                : new Date().toISOString().slice(0, 19).replace('T', ' ');

            if (args[1] && typeof args[1] === 'object') {
                args[1].headers = args[1].headers || {};
                if (args[1].headers instanceof Headers) {
                    if (!args[1].headers.has('X-Device-Time')) {
                        args[1].headers.set('X-Device-Time', devTime);
                    }
                } else if (Array.isArray(args[1].headers)) {
                    args[1].headers.push(['X-Device-Time', devTime]);
                } else {
                    if (!args[1].headers['X-Device-Time']) {
                        args[1].headers['X-Device-Time'] = devTime;
                    }
                }
            } else if (args.length === 1 && typeof args[0] === 'string' && (args[0].includes('/api/') || args[0].includes('api/'))) {
                args[1] = { headers: { 'X-Device-Time': devTime } };
            }
        } catch (e) {}

        const response = await _originalFetch.apply(this, args);
        if (response && response.status === 401) {
            const url = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url ? args[0].url : '');
            if (!url.includes('auth/login')) {
                console.warn('[Auth] 401 Unauthorized received for', url, '- redirecting to login');
                localStorage.removeItem('lilyjoe_token');
                localStorage.removeItem('lilyjoe_user');
                localStorage.removeItem('lilyjoe_user_modules');
                localStorage.removeItem('lilyjoe_current_module');
                localStorage.removeItem('flowtive_token');
                localStorage.removeItem('flowtive_user');
                localStorage.removeItem('flowtive_user_modules');
                localStorage.removeItem('flowtive_current_module');
                const path = (window.location && window.location.pathname) ? window.location.pathname : '';
                if (path !== '/' && !path.endsWith('login.html')) {
                    window.location.href = 'login.html?expired=1';
                }
            }
        }
        return response;
    };
}

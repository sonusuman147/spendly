(function () {
    'use strict';

    const shell = document.querySelector('.app-shell');
    const sidebar = document.getElementById('appSidebar');
    const main = document.querySelector('.app-main');
    const backdrop = document.querySelector('[data-app-backdrop]');
    const sidebarToggle = document.querySelector('[data-sidebar-toggle]');
    const sidebarClose = document.querySelector('[data-sidebar-close]');
    const mobile = matchMedia('(max-width: 768px)');
    const tablet = matchMedia('(max-width: 992px)');
    const profile = document.querySelector('[data-profile-dropdown]');
    const profileToggle = document.querySelector('[data-profile-toggle]');
    const profileMenu = document.getElementById('appProfileMenu');

    function setProfile(open, restoreFocus = false) {
        if (!profileMenu || !profileToggle) return;
        profileMenu.hidden = !open;
        profileToggle.setAttribute('aria-expanded', String(open));
        if (restoreFocus) profileToggle.focus();
    }

    function syncSidebar() {
        if (!shell) return;
        const open = mobile.matches && shell.classList.contains('sidebar-open');
        shell.classList.toggle('sidebar-open', open);
        document.body.classList.toggle('app-drawer-open', open);
        backdrop.hidden = !open;
        backdrop.classList.toggle('visible', open);
        sidebar.inert = mobile.matches && !open;
        main.inert = open;
        if (open) {
            sidebar.setAttribute('role', 'dialog');
            sidebar.setAttribute('aria-modal', 'true');
        } else {
            sidebar.removeAttribute('role');
            sidebar.removeAttribute('aria-modal');
        }
        sidebarToggle.setAttribute('aria-expanded', String(mobile.matches ? open : shell.dataset.sidebar === 'expanded'));
    }

    function applyDesktopPreference() {
        if (!shell) return;
        shell.dataset.sidebar = localStorage.getItem('spendly-sidebar') || (tablet.matches ? 'collapsed' : 'expanded');
        syncSidebar();
    }

    function closeDrawer() {
        if (!shell?.classList.contains('sidebar-open')) return;
        shell.classList.remove('sidebar-open');
        syncSidebar();
        sidebarToggle.focus();
    }

    applyDesktopPreference();
    mobile.addEventListener('change', syncSidebar);
    tablet.addEventListener('change', applyDesktopPreference);
    sidebarToggle?.addEventListener('click', () => {
        if (mobile.matches) {
            setProfile(false);
            shell.classList.add('sidebar-open');
            syncSidebar();
            sidebarClose.focus();
        } else {
            shell.dataset.sidebar = shell.dataset.sidebar === 'expanded' ? 'collapsed' : 'expanded';
            localStorage.setItem('spendly-sidebar', shell.dataset.sidebar);
            syncSidebar();
        }
    });
    sidebarClose?.addEventListener('click', closeDrawer);
    backdrop?.addEventListener('click', closeDrawer);

    profileToggle?.addEventListener('click', () => setProfile(profileMenu.hidden));
    document.addEventListener('click', event => {
        if (profile && !profile.contains(event.target)) setProfile(false);
    });

    const focusable = 'a[href], button:not(:disabled), input:not(:disabled):not([type=hidden]), select:not(:disabled), textarea:not(:disabled), [tabindex="0"]';
    let activeModal;
    let modalTrigger;
    const modals = [...document.querySelectorAll('.txn-modal')];
    if (modals.length) {
        const observer = new MutationObserver(() => {
            const open = modals.find(modal => !modal.hidden);
            if (open === activeModal) return;
            if (open) {
                if (!activeModal) modalTrigger = document.activeElement;
                const panel = open.querySelector('.txn-modal-panel');
                if (panel) {
                    panel.setAttribute('role', 'dialog');
                    panel.setAttribute('aria-modal', 'true');
                    panel.tabIndex = -1;
                    const title = panel.querySelector('h2, h3');
                    if (title) panel.setAttribute('aria-label', title.textContent.trim());
                    panel.focus({preventScroll: true});
                }
            } else if (modalTrigger?.isConnected) {
                modalTrigger.focus({preventScroll: true});
            }
            activeModal = open;
        });
        modals.forEach(modal => observer.observe(modal, {attributeFilter: ['hidden']}));
    }

    document.addEventListener('keydown', event => {
        const drawerOpen = shell?.classList.contains('sidebar-open');
        if (event.key === 'Escape') {
            if (drawerOpen) closeDrawer();
            else if (profileMenu && !profileMenu.hidden) setProfile(false, true);
        }
        if (event.key === 'Tab') {
            const panel = drawerOpen ? sidebar : activeModal?.querySelector('.txn-modal-panel');
            if (!panel) return;
            const controls = [...panel.querySelectorAll(focusable)].filter(control => control.getClientRects().length);
            if (!controls.length) return;
            const first = controls[0];
            const last = controls[controls.length - 1];
            if (event.shiftKey && (document.activeElement === first || document.activeElement === panel)) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        }
        const search = document.querySelector('.app-search-input');
        if (event.key === '/' && search?.getClientRects().length &&
            !activeModal && !drawerOpen && !event.target.closest('input,textarea,select,[contenteditable]')) {
            event.preventDefault();
            search.focus();
        }
    });

    window.Spendly = {
        displayDate(value) {
            if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
            const [year, month, day] = value.split('-');
            if (document.body.dataset.dateFormat === 'DD-MM-YYYY') return [day, month, year].join('-');
            if (document.body.dataset.dateFormat === 'MM-DD-YYYY') return [month, day, year].join('-');
            return value;
        },
        refreshIcons() {
            window.lucide?.createIcons();
        }
    };
})();

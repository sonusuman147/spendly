(function () {
    'use strict';
    const find = selector => document.querySelector(selector);
    const form = find('#settingsForm');
    if (!form) return;
    const bar = find('[data-settings-save-bar]');
    const serialize = () => JSON.stringify([...new FormData(form)]);
    let baseline = serialize();
    let submitting = false;

    function refresh() {
        bar.hidden = !submitting && serialize() === baseline;
        find('[data-save-status]').textContent = submitting ? 'Saving…' : 'You have unsaved changes';
        find('[data-discard-changes]').disabled = submitting;
        document.querySelectorAll('[form="settingsForm"][type="submit"]').forEach(button => {
            button.disabled = submitting || bar.hidden;
        });
    }

    for (const event of ['input', 'change']) {
        document.addEventListener(event, e => {
            if (e.target.form === form) refresh();
        });
    }
    form.addEventListener('submit', () => {
        submitting = true;
        evaluateLoading(form);
        refresh();
    });
    find('[data-discard-changes]').addEventListener('click', () => {
        form.reset();
        refresh();
    });
    window.addEventListener('pageshow', () => {
        submitting = false;
        refresh();
    });
    document.addEventListener('spendly-theme-saved', event => {
        const radios = [...form.elements].filter(el => el.name === 'theme');
        const existingChanges = radios.some(el => el.checked !== el.defaultChecked);
        for (const radio of radios) {
            const checked = radio.value === event.detail;
            const wasChecked = radio.checked;
            radio.defaultChecked = checked;
            radio.checked = existingChanges ? wasChecked : checked;
        }
        const entries = JSON.parse(baseline);
        const entry = entries.find(([name]) => name === 'theme');
        if (entry) entry[1] = event.detail;
        baseline = JSON.stringify(entries);
        refresh();
    });

    function post(url, values = {}) {
        const action = document.createElement('form');
        action.method = 'post';
        action.action = url;
        for (const [name, value] of Object.entries({...values, _csrf: find('meta[name=csrf-token]').content})) {
            const field = document.createElement('input');
            field.type = 'hidden';
            field.name = name;
            field.value = value;
            action.append(field);
        }
        document.body.append(action);
        action.requestSubmit();
    }

    const reset = find('[data-settings-reset]');
    reset.addEventListener('click', () => {
        if (window.confirm('Reset your preferences to their defaults?')) post(reset.dataset.settingsReset);
    });
    for (const [trigger, modal] of [
        ['[data-password-change]', '[data-password-modal]'],
        ['[data-sessions-view]', '[data-sessions-modal]']
    ]) {
        find(trigger).addEventListener('click', () => { find(modal).hidden = false; });
    }
    function closeModals() {
        document.querySelectorAll('.settings-modal:not([hidden])').forEach(modal => {
            modal.hidden = true;
            modal.querySelector('form')?.reset();
        });
    }
    document.querySelectorAll('.settings-modal [data-modal-close]').forEach(button => {
        button.addEventListener('click', closeModals);
    });
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape') closeModals();
    });
    document.querySelectorAll('[data-revoke-session]').forEach(button => {
        button.addEventListener('click', () => {
            if (window.confirm('Sign this device out?')) post(button.dataset.revokeUrl, {session_id: button.dataset.revokeSession});
        });
    });
    for (const [selector, title, word, key, message] of [
        ['[data-clear-data]', 'Clear all data', 'CLEAR', 'clearData', 'Your financial records and support history will be permanently deleted.'],
        ['[data-delete-account]', 'Delete account', 'DELETE', 'deleteAccount', 'Your account and associated data will be permanently deleted.']
    ]) {
        const button = find(selector);
        button.addEventListener('click', () => {
            find('#settingsConfirmForm').action = button.dataset[key];
            find('[data-confirm-title]').textContent = title;
            find('[data-confirm-text]').textContent = message;
            find('[data-confirm-word]').textContent = word;
            find('[data-confirm-modal]').hidden = false;
        });
    }

    function evaluateLoading(target) {
        target.setAttribute('aria-busy', 'true');
    }
    document.querySelectorAll('.settings-photo, .settings-modal form').forEach(action => {
        action.addEventListener('submit', () => {
            evaluateLoading(action);
            action.querySelector('[type=submit]').disabled = true;
        });
    });
    for (const link of document.querySelectorAll('[data-settings-nav]')) {
        link.addEventListener('click', () => {
            document.querySelector('[data-settings-nav].is-active')?.classList.remove('is-active');
            link.classList.add('is-active');
        });
    }
    refresh();
})();

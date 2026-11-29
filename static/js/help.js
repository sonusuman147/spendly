(function () {
    'use strict';

    const search = document.querySelector('[data-help-search]');
    const chips = [...document.querySelectorAll('[data-help-topic]')];
    const items = [...document.querySelectorAll('.help-search-item')];
    const empty = document.querySelector('[data-help-empty]');
    const contactModal = document.querySelector('[data-help-contact-modal]');
    const ticketModal = document.querySelector('[data-help-ticket-modal]');
    const form = document.querySelector('[data-help-contact-form]');
    const error = document.querySelector('[data-help-form-error]');
    const success = document.querySelector('[data-help-form-success]');
    let topic = 'all';

    function filterHelp() {
        const query = search.value.trim().toLocaleLowerCase();
        let count = 0;
        for (const item of items) {
            const matches = (topic === 'all' || item.dataset.helpTopicMatch === topic)
                && item.textContent.toLocaleLowerCase().includes(query);
            item.hidden = !matches;
            if (matches) count++;
        }
        empty.hidden = count > 0;
    }

    search.addEventListener('input', filterHelp);
    for (const chip of chips) {
        chip.addEventListener('click', () => {
            topic = chip.dataset.helpTopic;
            for (const button of chips) button.classList.toggle('is-active', button === chip);
            filterHelp();
        });
    }

    function closeModals() {
        contactModal.hidden = true;
        ticketModal.hidden = true;
        document.body.classList.remove('help-modal-open');
    }

    function openModal(modal) {
        closeModals();
        modal.hidden = false;
        document.body.classList.add('help-modal-open');
        modal.querySelector('button, input')?.focus();
    }

    document.querySelectorAll('[data-help-modal-close]').forEach(button => {
        button.addEventListener('click', closeModals);
    });
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape') closeModals();
    });
    document.querySelectorAll('[data-help-contact-open]').forEach(button => {
        button.addEventListener('click', () => {
            form.hidden = false;
            success.hidden = true;
            error.hidden = true;
            form.elements.topic.value = button.dataset.helpKind || '';
            openModal(contactModal);
        });
    });

    form.addEventListener('submit', async event => {
        event.preventDefault();
        error.hidden = true;
        if (!form.reportValidity()) return;
        if (form.elements.screenshot.files[0]?.size > 2 * 1024 * 1024) {
            error.textContent = 'Screenshot must be 2 MB or smaller.';
            error.hidden = false;
            return;
        }
        const button = form.querySelector('[type=submit]');
        button.disabled = true;
        button.textContent = 'Submitting…';
        try {
            const response = await fetch(form.action, {
                method: 'POST',
                body: new FormData(form),
                headers: {'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest'}
            });
            const result = await response.json();
            if (!response.ok || !result.ok) throw new Error(result.error || 'Could not submit request.');
            form.hidden = true;
            success.hidden = false;
            success.querySelector('[data-help-success-text]').textContent = `Ticket ${result.ticket_no} was created. You can find it in My Support Requests.`;
            setTimeout(() => window.location.reload(), 2200);
        } catch (failure) {
            error.textContent = failure.message || 'Network error. Please try again.';
            error.hidden = false;
        } finally {
            button.disabled = false;
            button.textContent = 'Submit request';
        }
    });

    document.querySelectorAll('[data-help-view-ticket]').forEach(button => {
        button.addEventListener('click', async () => {
            const detail = document.querySelector('[data-help-ticket-detail]');
            detail.replaceChildren();
            detail.textContent = 'Loading request…';
            openModal(ticketModal);
            try {
                const response = await fetch(`/help/tickets/${button.dataset.helpViewTicket}`);
                if (!response.ok) throw new Error('Could not load this request.');
                const data = await response.json();
                detail.replaceChildren();
                const heading = document.createElement('h3');
                heading.textContent = `${data.ticket.ticket_no} · ${data.ticket.subject}`;
                detail.append(heading);
                const meta = document.createElement('p');
                meta.className = 'help-ticket-desc';
                meta.textContent = `Status: ${data.ticket.status.replace('_', ' ')} · Submitted ${data.ticket.created_at}`;
                detail.append(meta);
                for (const message of data.messages) {
                    const entry = document.createElement('div');
                    entry.className = 'help-ticket-reply';
                    const author = document.createElement('strong');
                    author.textContent = `${message.author} · ${message.created_at}`;
                    const body = document.createElement('p');
                    body.textContent = message.body;
                    entry.append(author, body);
                    detail.append(entry);
                }
                if (data.has_attachment) {
                    const link = document.createElement('a');
                    link.href = `/help/tickets/${data.ticket.id}/screenshot`;
                    link.target = '_blank';
                    link.rel = 'noopener';
                    link.textContent = 'View attached screenshot';
                    detail.append(link);
                }
            } catch (failure) {
                detail.textContent = failure.message;
            }
        });
    });
})();

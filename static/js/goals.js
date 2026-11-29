const confirmation = document.querySelector("[data-goal-confirm]");
if (confirmation && typeof confirmation.showModal === "function") {
    const cancelLink = confirmation.querySelector("[data-goal-cancel]");
    confirmation.removeAttribute("open");
    confirmation.showModal();
    confirmation.addEventListener("cancel", event => {
        event.preventDefault();
        window.location.assign(cancelLink.href);
    });
}

const receipt = document.querySelector("[data-receipt]");
if (receipt) {
    const file = receipt.querySelector("input[type=file]");
    const button = receipt.querySelector("button");
    const status = receipt.querySelector("[role=status]");
    button.addEventListener("click", async () => {
        if (!file.files.length) {
            status.textContent = "Choose a receipt image first.";
            return;
        }
        button.disabled = true;
        status.textContent = "Reading receipt…";
        const body = new FormData();
        body.append("receipt", file.files[0]);
        try {
            const response = await fetch(receipt.dataset.receipt, {
                method: "POST",
                headers: {
                    "Accept": "application/json",
                    "X-CSRF-Token": document.querySelector("meta[name=csrf-token]").content
                },
                body
            });
            const result = await response.json();
            if (!response.ok) {
                status.textContent = result.error;
                return;
            }
            if (result.amount) document.querySelector("#amount").value = result.amount;
            if (result.date) document.querySelector("#date").value = result.date;
            status.textContent = "Review the suggested values before saving.";
        } catch {
            status.textContent = "Scanning failed. You can enter the expense manually.";
        } finally {
            button.disabled = false;
        }
    });
}

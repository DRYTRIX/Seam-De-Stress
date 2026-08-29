document.addEventListener("DOMContentLoaded", () => {
    const grid = document.getElementById("planning-grid");
    if (!grid) return;

    const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content;

    const showError = (message) => {
        const existing = grid.parentElement.querySelector("[data-role='planning-drag-error']");
        existing?.remove();
        const alert = document.createElement("div");
        alert.className = "alert alert-danger";
        alert.setAttribute("data-role", "planning-drag-error");
        alert.textContent = message;
        grid.parentElement.insertBefore(alert, grid);
    };

    let draggedId = null;

    grid.querySelectorAll("[data-order-id]").forEach((item) => {
        item.addEventListener("dragstart", () => {
            draggedId = item.dataset.orderId;
        });
    });

    grid.querySelectorAll("[data-role='planning-day']").forEach((day) => {
        day.addEventListener("dragover", (event) => {
            event.preventDefault();
            day.classList.add("border-primary");
        });
        day.addEventListener("dragleave", () => {
            day.classList.remove("border-primary");
        });
        day.addEventListener("drop", async (event) => {
            event.preventDefault();
            day.classList.remove("border-primary");
            if (!draggedId) return;

            try {
                const response = await fetch(`/orders/${draggedId}/reschedule`, {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrfToken || "",
                    },
                    body: JSON.stringify({ scheduled_date: day.dataset.date }),
                });
                if (!response.ok) {
                    const data = await response.json().catch(() => ({}));
                    showError(data.error || "Could not reschedule this order.");
                    return;
                }
                window.location.reload();
            } catch {
                showError("Could not reach the server — please try again.");
            } finally {
                draggedId = null;
            }
        });
    });
});

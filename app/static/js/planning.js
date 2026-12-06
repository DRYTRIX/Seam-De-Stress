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

    const scriptRoot =
        document.querySelector('meta[name="sds-script-root"]')?.content || "";
    const reschedule = async (orderId, scheduledDate) => {
        const response = await fetch(`${scriptRoot}/orders/${orderId}/reschedule`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": csrfToken || "",
            },
            body: JSON.stringify({ scheduled_date: scheduledDate }),
        });
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            const fallback =
                (window.SDS_I18N && window.SDS_I18N.planning_error) ||
                "Could not reschedule this order.";
            throw new Error(data.error || fallback);
        }
        window.location.reload();
    };

    grid.querySelectorAll("[data-role='planning-move']").forEach((input) => {
        input.addEventListener("change", async () => {
            const orderId = input.dataset.orderId;
            const scheduledDate = input.value;
            if (!orderId || !scheduledDate) return;
            try {
                await reschedule(orderId, scheduledDate);
            } catch (err) {
                const fallback =
                    (window.SDS_I18N && window.SDS_I18N.planning_error) ||
                    "Could not reschedule this order.";
                showError(err.message || fallback);
                input.value = input.dataset.currentDate || "";
            }
        });
    });

    let activeCard = null;
    let pointerId = null;
    let originDay = null;

    const clearDragOver = () => {
        grid.querySelectorAll("[data-role='planning-day'].drag-over").forEach((day) => {
            day.classList.remove("drag-over");
        });
    };

    const dayFromPoint = (x, y) => {
        const el = document.elementFromPoint(x, y);
        return el?.closest?.("[data-role='planning-day']") || null;
    };

    grid.querySelectorAll("[data-order-id][data-draggable='true']").forEach((card) => {
        card.addEventListener("pointerdown", (event) => {
            if (event.button !== undefined && event.button !== 0) return;
            if (event.target.closest("a, input, button, label, select")) return;

            activeCard = card;
            pointerId = event.pointerId;
            originDay = card.closest("[data-role='planning-day']");
            card.classList.add("is-dragging");
            try {
                card.setPointerCapture(pointerId);
            } catch {
                /* older browsers */
            }
            event.preventDefault();
        });

        card.addEventListener("pointermove", (event) => {
            if (!activeCard || event.pointerId !== pointerId) return;
            clearDragOver();
            const day = dayFromPoint(event.clientX, event.clientY);
            if (day) day.classList.add("drag-over");
        });

        const endDrag = async (event) => {
            if (!activeCard || event.pointerId !== pointerId) return;
            const card = activeCard;
            const orderId = card.dataset.orderId;
            const day = dayFromPoint(event.clientX, event.clientY);
            card.classList.remove("is-dragging");
            clearDragOver();
            try {
                card.releasePointerCapture(pointerId);
            } catch {
                /* ignore */
            }
            activeCard = null;
            pointerId = null;

            if (!day || !orderId || day === originDay) return;
            const scheduledDate = day.dataset.date;
            if (!scheduledDate) return;
            try {
                await reschedule(orderId, scheduledDate);
            } catch (err) {
                const fallback =
                    (window.SDS_I18N && window.SDS_I18N.planning_error) ||
                    "Could not reschedule this order.";
                showError(err.message || fallback);
            }
        };

        card.addEventListener("pointerup", endDrag);
        card.addEventListener("pointercancel", (event) => {
            if (!activeCard || event.pointerId !== pointerId) return;
            activeCard.classList.remove("is-dragging");
            clearDragOver();
            activeCard = null;
            pointerId = null;
        });
    });
});

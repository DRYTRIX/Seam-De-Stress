(() => {
    const secure =
        window.location.protocol === "https:" ||
        window.location.hostname === "localhost" ||
        window.location.hostname === "127.0.0.1";
    if (!secure || !("serviceWorker" in navigator)) return;

    const scriptRoot =
        document.querySelector('meta[name="sds-script-root"]')?.content || "";
    navigator.serviceWorker.register(`${scriptRoot}/sw.js`).then((registration) => {
        registration.addEventListener("updatefound", () => {
            const worker = registration.installing;
            if (!worker) return;
            worker.addEventListener("statechange", () => {
                if (worker.state === "installed" && navigator.serviceWorker.controller) {
                    const existing = document.querySelector("[data-role='sw-update']");
                    if (existing) return;
                    const alert = document.createElement("div");
                    alert.className = "alert alert-info sw-update-banner";
                    alert.setAttribute("data-role", "sw-update");
                    const updateMsg =
                        (window.SDS_I18N && window.SDS_I18N.update_available) ||
                        "Update available.";
                    alert.innerHTML =
                        updateMsg +
                        ' <button type="button" class="btn btn-sm btn-outline-primary ms-2">Reload</button>';
                    alert.querySelector("button")?.addEventListener("click", () => {
                        worker.postMessage?.({ type: "skipWaiting" });
                        window.location.reload();
                    });
                    document.querySelector("main.main-content")?.prepend(alert);
                }
            });
        });
    }).catch(() => {
        /* Registration can fail on private network HTTP; ignore. */
    });
})();

document.addEventListener("DOMContentLoaded", () => {
    const sidebar = document.querySelector(".sidebar");
    const toggle = document.querySelector("[data-sidebar-toggle]");
    const backdrop = document.querySelector("[data-sidebar-backdrop]");

    const closeSidebar = () => {
        sidebar?.classList.remove("show");
        backdrop?.classList.add("d-none");
    };

    toggle?.addEventListener("click", () => {
        sidebar?.classList.toggle("show");
        backdrop?.classList.toggle("d-none");
    });

    backdrop?.addEventListener("click", closeSidebar);

    // Delegated: HTMX replaces the garment card after each added line.
    document.addEventListener("change", (event) => {
        const select = event.target.closest('[data-role="pricing_select"]');
        if (!select) return;
        const form = select.closest("form");
        if (!form) return;
        const option = select.options[select.selectedIndex];
        if (!option.value) return;

        // An order line is sourced from at most one of "Alteration"/"Material" —
        // picking one clears the other so create_line/edit_line's server-side
        // mutual-exclusivity validator never rejects the submission.
        form.querySelectorAll('[data-role="pricing_select"]').forEach((other) => {
            if (other !== select) other.value = "";
        });

        const description = form.querySelector('[data-role="description"]');
        const unitPrice = form.querySelector('[data-role="unit_price"]');
        const vatRate = form.querySelector('[data-role="vat_rate"]');
        if (description) description.value = option.dataset.name || "";
        if (unitPrice) unitPrice.value = option.dataset.price || "";
        if (vatRate) vatRate.value = option.dataset.vat || "";
    });

    document.querySelectorAll("[data-copy-target]").forEach((button) => {
        button.addEventListener("click", async () => {
            const input = document.querySelector(button.dataset.copyTarget);
            if (!input) return;
            try {
                await navigator.clipboard.writeText(input.value);
                const original = button.innerHTML;
                const copied =
                    (window.SDS_I18N && window.SDS_I18N.copied) || "Copied";
                button.innerHTML = '<i class="bi bi-check-lg"></i> ' + copied;
                setTimeout(() => { button.innerHTML = original; }, 1500);
            } catch {
                input.select();
            }
        });
    });

    const notifySelect = document.querySelector('[data-role="notify-section-select"]');
    if (notifySelect) {
        const showNotifySection = () => {
            document.querySelectorAll("[data-notify-section]").forEach((el) => {
                el.classList.toggle("d-none", el.dataset.notifySection !== notifySelect.value);
            });
        };
        notifySelect.addEventListener("change", showNotifySection);
        showNotifySection();
    }
});

(function () {
  "use strict";

  var nav = document.querySelector(".mkt-nav");
  if (nav) {
    var onScroll = function () {
      nav.classList.toggle("scrolled", window.scrollY > 8);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!reduce) {
    var fades = document.querySelectorAll(".mkt-fade");
    if (fades.length && "IntersectionObserver" in window) {
      var io = new IntersectionObserver(
        function (entries) {
          entries.forEach(function (e) {
            if (e.isIntersecting) {
              e.target.classList.add("visible");
              io.unobserve(e.target);
            }
          });
        },
        { rootMargin: "0px 0px -8% 0px", threshold: 0.08 }
      );
      fades.forEach(function (el) {
        io.observe(el);
      });
    } else {
      fades.forEach(function (el) {
        el.classList.add("visible");
      });
    }
  } else {
    document.querySelectorAll(".mkt-fade").forEach(function (el) {
      el.classList.add("visible");
    });
  }

  var picker = document.querySelector(".mkt-plan-picker");
  if (picker) {
    var priceNodes = picker.querySelectorAll(".mkt-plan-option__price");
    var summary = document.getElementById("mkt-plan-summary");
    var summaryText = summary
      ? summary.querySelector('[data-role="summary-text"]')
      : null;

    var selectedInterval = function () {
      var checked = picker.querySelector('input[name="interval"]:checked');
      return checked ? checked.value : "month";
    };

    var selectedPlanPrice = function () {
      var checked = picker.querySelector('input[name="plan"]:checked');
      if (!checked) return null;
      var card = checked.closest(".mkt-plan-option");
      if (!card) return null;
      return card.querySelector(".mkt-plan-option__price");
    };

    var syncPrices = function () {
      var interval = selectedInterval();
      var suffix = interval === "year" ? "/yr" : "/mo";
      priceNodes.forEach(function (node) {
        var amount =
          interval === "year"
            ? node.getAttribute("data-price-year")
            : node.getAttribute("data-price-month");
        var jsBlock = node.querySelector(".price-js");
        var fallback = node.querySelector(".price-fallback");
        var amountEl = node.querySelector(".price-amount");
        var suffixEl = node.querySelector(".price-suffix");
        if (jsBlock && amountEl && suffixEl) {
          amountEl.textContent = "€" + amount;
          suffixEl.textContent = suffix;
          jsBlock.hidden = false;
          if (fallback) fallback.hidden = true;
        }
      });

      if (summary && summaryText) {
        var priceNode = selectedPlanPrice();
        if (!priceNode) {
          summaryText.textContent = "";
          return;
        }
        var label = priceNode.getAttribute("data-label") || "";
        var amount =
          interval === "year"
            ? priceNode.getAttribute("data-price-year")
            : priceNode.getAttribute("data-price-month");
        var periodLabel =
          interval === "year"
            ? summary.getAttribute("data-label-year")
            : summary.getAttribute("data-label-month");
        var selectedLabel = summary.getAttribute("data-label-selected") || "Selected";
        var afterLabel = summary.getAttribute("data-label-after") || "after trial";
        summaryText.textContent =
          selectedLabel +
          ": " +
          label +
          " · €" +
          amount +
          "/" +
          periodLabel +
          " " +
          afterLabel;
      }
    };

    picker.addEventListener("change", function (event) {
      var name = event.target && event.target.name;
      if (name === "interval" || name === "plan") {
        syncPrices();
      }
    });
    syncPrices();
  }
})();

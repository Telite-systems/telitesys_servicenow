// Small helpers. Every page works without this file; it only removes friction.
"use strict";
(() => {
  // Stop a double tap from sending a form twice. The server also refuses duplicates.
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (form.method !== "post") return;
    if (form.dataset.confirm && !form.dataset.agreed) {
      event.preventDefault();
      askFirst(form, event.submitter);
      return;
    }
    if (form.getAttribute("aria-busy") === "true") { event.preventDefault(); return; }
    form.setAttribute("aria-busy", "true");
    window.setTimeout(() => form.removeAttribute("aria-busy"), 8000);
  });
  window.addEventListener("pageshow", () => document.querySelectorAll("form[aria-busy]").forEach((f) => f.removeAttribute("aria-busy")));

  const dialog = document.getElementById("confirm");
  let waiting = null;
  function askFirst(form, button) {
    waiting = { form, button };
    dialog.querySelector("[data-text]").textContent = form.dataset.confirm;
    dialog.showModal();
  }
  if (dialog) {
    dialog.addEventListener("close", () => {
      if (dialog.returnValue === "yes" && waiting) {
        waiting.form.dataset.agreed = "1";
        waiting.form.requestSubmit(waiting.button || undefined);
        delete waiting.form.dataset.agreed;
      } else if (waiting && waiting.button) waiting.button.focus();
      dialog.returnValue = "";
      waiting = null;
    });
  }

  const network = () => document.body.classList.toggle("is-offline", !navigator.onLine);
  window.addEventListener("online", network);
  window.addEventListener("offline", network);
  network();

  document.querySelectorAll("[data-submit-on-change]").forEach((el) => el.addEventListener("change", () => el.form.requestSubmit()));

  // "Add line" shows the next prepared, hidden row.
  document.querySelectorAll("[data-more]").forEach((button) => button.addEventListener("click", () => {
    const row = document.querySelector(`#${button.dataset.more} [hidden]`);
    if (row) { row.hidden = false; row.querySelector("input, select").focus(); }
    if (!document.querySelector(`#${button.dataset.more} [hidden]`)) button.hidden = true;
  }));

  // Estimate and quotation totals, for guidance. The server works out the real total.
  document.querySelectorAll("[data-total]").forEach((box) => {
    const out = box.querySelector("[data-total-out]");
    const sum = () => {
      let total = 0;
      box.querySelectorAll("[data-line]").forEach((line) => {
        total += (parseFloat(line.querySelector("[data-qty]").value) || 0) * (parseFloat(line.querySelector("[data-price]").value) || 0);
      });
      const less = box.querySelector("[data-less]");
      total -= less ? parseFloat(less.value) || 0 : 0;
      out.textContent = total.toLocaleString("en-IN", { style: "currency", currency: "INR" });
    };
    box.addEventListener("input", sum);
    sum();
  });

  // Fill a price from the chosen stock item when the price is still empty.
  document.querySelectorAll("select[data-fill]").forEach((select) => select.addEventListener("change", () => {
    const price = select.closest("[data-line]").querySelector("[data-price]");
    const value = select.selectedOptions[0].dataset.price;
    if (price && !price.value && value) { price.value = value; price.dispatchEvent(new Event("input", { bubbles: true })); }
  }));

  document.querySelectorAll("[data-copy]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(document.getElementById(button.dataset.copy).textContent.trim());
      button.textContent = "Copied";
    } catch { button.textContent = "Select and copy the text"; }
  }));

  const problem = document.querySelector(".problem");
  if (problem) { const d = problem.closest("details"); if (d) d.open = true; problem.focus(); }
})();

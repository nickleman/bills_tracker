// Set today's date as default for date inputs that have no value
document.addEventListener("DOMContentLoaded", () => {
  const today = new Date().toISOString().split("T")[0];
  document.querySelectorAll("input[type='date']:not([value])").forEach((el) => {
    if (!el.value) el.value = today;
  });
});

// Close <details data-popover> on an outside click or Escape. Delegated, so it
// also covers popovers swapped in by htmx.
document.addEventListener("click", (e) => {
  document.querySelectorAll("details[data-popover][open]").forEach((d) => {
    if (!d.contains(e.target)) d.open = false;
  });
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  document.querySelectorAll("details[data-popover][open]").forEach((d) => {
    d.open = false;
    d.querySelector("summary")?.focus();
  });
});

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

// Sidebar drawer on phones and tablets. On wider screens CSS keeps the sidebar
// visible whatever its state.
(() => {
  const button = document.getElementById("menu-button");
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  if (!button || !sidebar || !backdrop) return;

  const setOpen = (open) => {
    sidebar.toggleAttribute("data-open", open);
    backdrop.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
    document.body.classList.toggle("max-lg:overflow-hidden", open);
    if (open) sidebar.querySelector("a")?.focus();
  };
  button.addEventListener("click", () => setOpen(true));
  backdrop.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !sidebar.hasAttribute("data-open")) return;
    setOpen(false);
    button.focus();
  });
  // Coming back with the browser's Back button can restore an open drawer.
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) setOpen(false);
  });
})();

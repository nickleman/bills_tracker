// Set today's date as default for date inputs that have no value
document.addEventListener("DOMContentLoaded", () => {
  const today = new Date().toISOString().split("T")[0];
  document.querySelectorAll("input[type='date']:not([value])").forEach((el) => {
    if (!el.value) el.value = today;
  });
});

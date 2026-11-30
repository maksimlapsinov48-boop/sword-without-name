document.addEventListener("click", function (event) {
  const toggle = event.target.closest("[data-menu-toggle]");
  const menu = document.querySelector("[data-menu]");
  if (toggle && menu) {
    menu.classList.toggle("open");
    return;
  }
  if (menu && !event.target.closest("[data-menu]")) menu.classList.remove("open");
  const form = event.target.closest("form[data-confirm]");
  if (form && !window.confirm(form.dataset.confirm)) event.preventDefault();
});

{
  const notices = document.querySelector("[data-notices]");
  for (const button of notices.querySelectorAll("[data-dismiss-notice]")) {
    button.addEventListener("click", () => {
      button.closest("li").remove();
      const next = notices.querySelector("[data-dismiss-notice]");
      if (next) {
        next.focus();
        return;
      }

      notices.remove();
      const heading = document.querySelector("main h1");
      heading?.setAttribute("tabindex", "-1");
      heading?.focus({ preventScroll: true });
    });
    button.hidden = false;
  }
  notices.classList.add("messages-floating");
}

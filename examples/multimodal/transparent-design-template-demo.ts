const template = document.querySelector<HTMLElement>(".template");
for (const button of document.querySelectorAll<HTMLButtonElement>(".theme-button")) {
  button.addEventListener("click", () => {
    template.dataset.theme = button.dataset.theme;
  });
}

// Shows that the question is being checked, and prevents sending it twice.
const button = document.querySelector("button");
const label = button.textContent;
document.querySelector("form").addEventListener("submit", () => {
  button.disabled = true;
  button.textContent = "Checking the law";
});
// The Back button can bring this page back as it was left.
addEventListener("pageshow", () => {
  button.disabled = false;
  button.textContent = label;
});

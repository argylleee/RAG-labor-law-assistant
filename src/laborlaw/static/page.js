// Swaps the language in place, so that an answer or a half-written question stays on screen.
const page = document.documentElement;

function show(language) {
  if (page.lang === language) return;
  for (const node of document.querySelectorAll("[data-other]")) {
    [node.textContent, node.dataset.other] = [node.dataset.other, node.textContent];
  }
  page.lang = language;
  for (const button of document.querySelectorAll(".lang button")) {
    button.setAttribute("aria-pressed", button.value === language);
  }
}

document.querySelector(".lang").addEventListener("submit", (event) => {
  event.preventDefault();
  const language = event.submitter.value;
  document.cookie = `lang=${language}; path=/; max-age=31536000; samesite=lax`;
  show(language);
});

// Shows that the question is being checked, and prevents sending it twice.
const waiting = document.querySelector("form[data-wait-fil]");
const send = waiting?.querySelector("button");
const other = () => (page.lang === "en" ? "fil" : "en");
const label = send && { [page.lang]: send.textContent, [other()]: send.dataset.other };
// Sets both languages, so that a switch still finds the right words.
function say(words) {
  send.textContent = words[page.lang];
  send.dataset.other = words[other()];
}
waiting?.addEventListener("submit", () => {
  send.disabled = true;
  say({ fil: waiting.dataset.waitFil, en: waiting.dataset.waitEn });
});

for (const button of document.querySelectorAll("button.print")) {
  button.hidden = false;
  button.addEventListener("click", () => print());
}

// The Back button can bring a page back as it was left, in the old language.
addEventListener("pageshow", (event) => {
  if (!event.persisted) return;
  if (send) {
    send.disabled = false;
    say(label);
  }
  const chosen = document.cookie.match(/(?:^|; )lang=(fil|en)(?:;|$)/);
  if (chosen) show(chosen[1]);
});

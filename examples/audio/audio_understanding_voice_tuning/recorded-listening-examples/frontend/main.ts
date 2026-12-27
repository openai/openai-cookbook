import "@fontsource/noto-sans-devanagari/devanagari-400.css";
import hindi from "../hindi.html?raw";
import arabic from "../arabic.html?raw";
import "../listening.css";
import "./page.css";

// Resolve only the four recordings used by the two standalone pages.
const recordings = import.meta.glob<string>([
  "../../fixtures/audio/lakshmi-{before,after}.wav",
  "../../fixtures/audio/khaleeji-{egyptian,levantine}-caller.mp3"
], { eager: true, import: "default", query: "?url" });

const main = document.querySelector("main")!;
const heading = document.querySelector("h1")!;

// Mount each comparison once so the shared player can initialize both sets of controls.
const comparisons = Object.entries({ hindi, arabic }).map(([language, source]) => {
  const page = new DOMParser().parseFromString(source, "text/html");
  const example = page.querySelector<HTMLElement>("[data-listening-example]");
  const link = document.querySelector<HTMLAnchorElement>(`nav a[href="?language=${language}"]`);
  if (!example || !link) throw new Error(`Missing ${language} comparison`);

  for (const audio of example.querySelectorAll("audio")) {
    // The standalone HTML lives one directory above this module.
    const url = recordings["../" + audio.getAttribute("src")];
    if (!url) throw new Error("Missing bundled recording");
    audio.preload = "none";
    audio.src = url;
    audio.querySelector("a")?.setAttribute("href", url);
  }
  main.append(example);
  return { language, link, example, title: page.title };
});

function showLanguage() {
  const current = new URLSearchParams(location.search).get("language") === "arabic" ? "arabic" : "hindi";
  for (const { language, link, example, title } of comparisons) {
    example.hidden = language !== current;
    if (example.hidden) {
      link.removeAttribute("aria-current");
      example.querySelectorAll("audio").forEach(audio => audio.pause());
    } else {
      link.setAttribute("aria-current", "page");
      document.title = heading.textContent = title;
      example.querySelectorAll("audio").forEach(audio => { audio.preload = "metadata"; });
    }
  }
}

for (const { link } of comparisons) {
  link.addEventListener("click", event => {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (link.hasAttribute("aria-current")) return;
    history.pushState(null, "", link.href);
    showLanguage();
  });
}
window.addEventListener("popstate", showLanguage);
showLanguage();
await import("../listening.js");

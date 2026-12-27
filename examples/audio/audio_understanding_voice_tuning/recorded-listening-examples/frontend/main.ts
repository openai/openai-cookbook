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

const language = new URLSearchParams(location.search).get("language") === "arabic" ? "arabic" : "hindi";
const source = language === "arabic" ? arabic : hindi;

// Import just the comparison. Its standalone script and stylesheet stay in the source document.
const page = new DOMParser().parseFromString(source, "text/html");
const example = page.querySelector("[data-listening-example]");
const main = document.querySelector("main");
if (!example || !main) throw new Error("Missing recorded comparison");

for (const audio of example.querySelectorAll("audio")) {
  // The standalone HTML lives one directory above this module.
  const url = recordings["../" + audio.getAttribute("src")];
  if (!url) throw new Error("Missing bundled recording");
  audio.src = url;
  audio.querySelector("a")?.setAttribute("href", url);
}

document.title = page.title;
document.querySelector("h1")!.textContent = page.title;
document.querySelector(`nav a[href="?language=${language}"]`)!.setAttribute("aria-current", "page");
main.append(document.importNode(example, true));
await import("../listening.js");

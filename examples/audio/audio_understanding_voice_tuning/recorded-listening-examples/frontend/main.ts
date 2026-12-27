import "@fontsource/noto-sans-devanagari/devanagari-400.css";
import hindi from "../hindi.html?raw";
import arabic from "../arabic.html?raw";
import "../listening.css";
import "./page.css";

const language = new URLSearchParams(location.search).get("language") === "arabic" ? "arabic" : "hindi";
const source = language === "arabic" ? arabic : hindi;

// Import just the comparison. Its standalone script and stylesheet stay in the source document.
const page = new DOMParser().parseFromString(source, "text/html");
const example = page.querySelector("[data-listening-example]");
const main = document.querySelector("main");
if (!example || !main) throw new Error("Missing recorded comparison");

document.title = page.title;
document.querySelector("h1")!.textContent = page.title;
document.querySelector(`nav a[href="?language=${language}"]`)!.setAttribute("aria-current", "page");
main.append(document.importNode(example, true));
await import("../listening.js");

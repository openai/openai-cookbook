import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App.tsx";
import { element } from "./element.ts";

createRoot(element("root")).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// SSR entry used only by the build-time prerender step (scripts/prerender.mjs).
// Renders the full <App/> to an HTML string for a given route. The client still
// mounts via createRoot (main.tsx), which REPLACES this markup on load — so this
// output only exists to give non-JS crawlers real content; it never has to
// hydrate, and can never affect the live app.
import { renderToString } from "react-dom/server";
import App from "./App";

export function render(): string {
  return renderToString(<App />);
}

import { createRoot } from "react-dom/client";
import App from "./App";
import "./index.css";

// ── Canonical payment-domain guard ───────────────────────────────────────────
// The app is also reachable at the raw Cloud Run *.run.app URL, which is NOT a
// registered Razorpay website — starting checkout there fails with "payment
// blocked as website does not match registered website(s)". If the app ever
// loads on a *.run.app host, bounce to the canonical domain (preserving
// path + query + hash) before React mounts. The browser knows its own real
// hostname, so — unlike a server-side Host check, which can't work here because
// Cloudflare rewrites the Host to the run.app origin — this cannot loop.
// The same applies to Vercel's *.vercel.app deployment URLs. To test a
// deployment on its own URL before DNS points at it, open it once with
// ?stay=1; that tab then stays put for the rest of the session.
const CANONICAL_HOST = "botplexus.com";
function stayOnThisHost(): boolean {
  try {
    if (new URLSearchParams(window.location.search).has("stay")) {
      sessionStorage.setItem("bp-stay-on-host", "1");
    }
    return sessionStorage.getItem("bp-stay-on-host") === "1";
  } catch {
    return false;
  }
}
const host = window.location.hostname;
if ((host.endsWith(".run.app") || host.endsWith(".vercel.app")) && !stayOnThisHost()) {
  window.location.replace(
    `https://${CANONICAL_HOST}${window.location.pathname}${window.location.search}${window.location.hash}`,
  );
} else {
  createRoot(document.getElementById("root")!).render(<App />);
}

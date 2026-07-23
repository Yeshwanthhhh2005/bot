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
const CANONICAL_HOST = "botplexus.com";
if (window.location.hostname.endsWith(".run.app")) {
  window.location.replace(
    `https://${CANONICAL_HOST}${window.location.pathname}${window.location.search}${window.location.hash}`,
  );
} else {
  createRoot(document.getElementById("root")!).render(<App />);
}

// Build-time prerender: render each public marketing route to static HTML and
// write a per-route dist/public/<route>/index.html. Non-JS crawlers get real
// content; the client's createRoot() replaces it on load, so this can never
// affect the live app. Best-effort: a route that fails to render is skipped
// (keeps the plain SPA shell) so the build never breaks.
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { JSDOM } from "jsdom";

const BASE = "https://botplexus.com";
const DIST = path.resolve("dist/public");
const SSR_ENTRY = path.resolve("dist/server/entry-server.js");

// Per-route <head>. Copy is intentionally minimal + factual (reuses the site's
// own positioning); real page copy stays in the React components.
const ROUTES = {
  "/": {
    title: "BotPlexus",
    desc: "Build AI chatbots in minutes. FAQ bots answer from your own content (RAG); Agentic bots also book meetings, raise tickets, and capture leads. Embed on any site with one line of code.",
  },
  "/pricing": {
    title: "Pricing | BotPlexus",
    desc: "BotPlexus pricing plans. Start free, then scale with monthly plans for FAQ and Agentic AI chatbots.",
  },
  "/terms": { title: "Terms of Service | BotPlexus", desc: "BotPlexus Terms of Service." },
  "/privacy": { title: "Privacy Policy | BotPlexus", desc: "BotPlexus Privacy Policy." },
  "/refund": { title: "Refund Policy | BotPlexus", desc: "BotPlexus Refund Policy." },

  // Auth routes are prerendered ONLY to carry a real <meta robots="noindex">.
  // They used to be blocked via robots.txt Disallow, which backfired: a blocked
  // URL cannot be crawled, so Google could never see a noindex and kept serving
  // a stale URL-only "Create Account" result for the brand query. Letting the
  // crawler in and returning noindex is the documented way to get a URL DROPPED.
  "/signup": { title: "Create Account | BotPlexus", desc: "Create your BotPlexus account.", noindex: true },
  "/login":  { title: "Log In | BotPlexus",         desc: "Log in to BotPlexus.",           noindex: true },
};

// Structured data (JSON-LD) so Google/AI understand the "BotPlexus" ENTITY —
// what it is, not just its pages. This is what feeds a correct knowledge
// panel / AI Overview for "what is BotPlexus". Emitted server-side into the
// prerendered <head>; uses the site's own approved description (no invented
// claims or pricing).
const ORG_DESC = ROUTES["/"].desc;
function jsonLdFor(route) {
  const blocks = [{
    "@context": "https://schema.org",
    "@type": "Organization",
    name: "BotPlexus",
    url: BASE,
    logo: `${BASE}/favicon.png`,
    description: ORG_DESC,
  }];
  if (route === "/") {
    blocks.push({
      "@context": "https://schema.org",
      "@type": "WebSite",
      name: "BotPlexus",
      url: BASE,
    });
    blocks.push({
      "@context": "https://schema.org",
      "@type": "SoftwareApplication",
      name: "BotPlexus",
      applicationCategory: "BusinessApplication",
      operatingSystem: "Web",
      url: BASE,
      description: ORG_DESC,
    });
  }
  return blocks;
}

function setupDom(url) {
  const dom = new JSDOM("<!DOCTYPE html><html><head></head><body></body></html>", {
    url,
    pretendToBeVisual: true,
  });
  const w = dom.window;
  const g = globalThis;
  // Some globals (e.g. navigator in Node 22) are getter-only — assign safely.
  const set = (k, v) => {
    try { g[k] = v; }
    catch { try { Object.defineProperty(g, k, { value: v, configurable: true, writable: true }); } catch {} }
  };
  set("window", w);
  set("document", w.document);
  set("navigator", w.navigator);
  set("localStorage", w.localStorage);
  set("sessionStorage", w.sessionStorage);
  set("location", w.location);
  set("history", w.history);
  set("self", w);
  set("HTMLElement", w.HTMLElement);
  set("Element", w.Element);
  set("Node", w.Node);
  set("CSSStyleDeclaration", w.CSSStyleDeclaration);
  set("getComputedStyle", w.getComputedStyle.bind(w));
  set("requestAnimationFrame", (cb) => setTimeout(() => cb(Date.now()), 0));
  set("cancelAnimationFrame", (id) => clearTimeout(id));
  if (!w.matchMedia) {
    w.matchMedia = () => ({
      matches: false, media: "", onchange: null,
      addEventListener() {}, removeEventListener() {},
      addListener() {}, removeListener() {}, dispatchEvent() { return false; },
    });
  }
  g.matchMedia = w.matchMedia;
  return dom;
}

setupDom(BASE + "/"); // establish globals before importing the app bundle
const { render } = await import(pathToFileURL(SSR_ENTRY).href);

const shell = fs.readFileSync(path.join(DIST, "index.html"), "utf8");
// Preserve the neutral (empty-#root) shell so the SPA fallback for non-marketing
// routes (/app/*, /login, …) doesn't flash the prerendered homepage content
// before the client routes to the right page.
fs.writeFileSync(path.join(DIST, "_shell.html"), shell);
let ok = 0, failed = 0;

for (const [route, meta] of Object.entries(ROUTES)) {
  try {
    setupDom(BASE + route);
    let appHtml = render();
    if (!appHtml || appHtml.length < 50) throw new Error(`empty render (${appHtml?.length ?? 0} bytes)`);
    // framer-motion emits opacity:0 for its entrance animations; on the server
    // the animation never runs, so the content is present but visually hidden.
    // Flip the pre-animation opacity to visible so crawlers (and CSS-aware ones)
    // see the content. The client re-render restores the real animations.
    appHtml = appHtml.replace(/opacity:0(?![.\d])/g, "opacity:1");

    let html = shell.replace('<div id="root"></div>', `<div id="root">${appHtml}</div>`);
    html = html.replace(/<title>[\s\S]*?<\/title>/, `<title>${meta.title}</title>`);
    html = html.replace(
      /<meta name="description"[^>]*>/,
      `<meta name="description" content="${meta.desc}" />`
    );
    // A noindex route gets the directive and nothing else: no canonical (it must
    // not compete with the homepage for the brand query) and no JSON-LD entity
    // markup (that describes the product, not a signup form).
    if (meta.noindex) {
      html = html.replace(
        "</head>",
        `  <meta name="robots" content="noindex,follow" />
</head>`
      );
    } else {
      // self-referencing canonical for this route
      const ld = `<script type="application/ld+json">${JSON.stringify(jsonLdFor(route))}</script>`;
      html = html.replace(
        "</head>",
        `  <link rel="canonical" href="${BASE}${route}" />\n  ${ld}\n</head>`
      );
    }

    const outDir = route === "/" ? DIST : path.join(DIST, route.replace(/^\//, ""));
    fs.mkdirSync(outDir, { recursive: true });
    fs.writeFileSync(path.join(outDir, "index.html"), html);
    console.log(`  ✓ ${route.padEnd(10)} rendered ${appHtml.length} bytes -> ${path.relative(process.cwd(), path.join(outDir, "index.html"))}`);
    ok++;
  } catch (e) {
    console.warn(`  ✗ ${route.padEnd(10)} SKIPPED: ${e.message}`);
    failed++;
  }
}
console.log(`prerender: ${ok} ok, ${failed} skipped`);
// jsdom / supabase leave timers + listeners open, which keep Node alive; the
// HTML is already written, so exit cleanly.
process.exit(failed > 0 && ok === 0 ? 1 : 0);

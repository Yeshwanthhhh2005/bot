// Production build orchestrator.
//   1. Build the client SPA (must succeed — this is the app).
//   2. Best-effort: build the SSR bundle and prerender the public marketing
//      routes to static HTML for crawlers. If anything here fails, we still
//      ship the working SPA — prerendering is an enhancement, never a blocker.
import { spawnSync } from "node:child_process";

function run(cmd) {
  console.log(`\n$ ${cmd}`);
  return spawnSync(cmd, { stdio: "inherit", shell: true }).status === 0;
}

// 1) Client build — required.
if (!run("npx vite build")) {
  console.error("Client build failed.");
  process.exit(1);
}

// 2) SSR prerender — best-effort.
try {
  if (run("npx vite build --config scripts/vite.ssr.config.mjs")) {
    if (!run("node scripts/prerender.mjs")) {
      console.warn("Prerender step returned non-zero — shipping SPA without prerendered pages.");
    }
  } else {
    console.warn("SSR build failed — shipping SPA without prerendered pages.");
  }
} catch (e) {
  console.warn("Prerender step errored — shipping SPA without prerendered pages:", e?.message);
}

process.exit(0);

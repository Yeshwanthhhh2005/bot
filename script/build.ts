/**
 * Build the client for production.
 * Backend is Python (FastAPI); no Node server bundle.
 */
import { build as viteBuild } from "vite";
import { rm } from "fs/promises";

async function buildAll() {
  await rm("dist", { recursive: true, force: true });
  console.log("building client...");
  await viteBuild();
  console.log("done. static files in dist/public");
}

buildAll().catch((err) => {
  console.error(err);
  process.exit(1);
});

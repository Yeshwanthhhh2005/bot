// Minimal Vite config for the build-time SSR bundle used by scripts/prerender.mjs.
// Deliberately does NOT reuse the client config's manualChunks (react is
// external in an SSR build, which conflicts with manualChunks) or the
// Tailwind/meta plugins (not needed to produce SSR HTML strings).
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

const rootDir = process.cwd();

export default defineConfig({
  root: path.resolve(rootDir, "client"),
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(rootDir, "client", "src"),
      "@shared": path.resolve(rootDir, "shared"),
      "@assets": path.resolve(rootDir, "attached_assets"),
    },
  },
  build: {
    ssr: true,
    outDir: path.resolve(rootDir, "dist/server"),
    emptyOutDir: true,
    minify: false,
    rollupOptions: {
      input: path.resolve(rootDir, "client", "src", "entry-server.tsx"),
      output: { entryFileNames: "entry-server.js" },
    },
  },
});

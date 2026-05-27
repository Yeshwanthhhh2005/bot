import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  // Tailwind v4 is wired via @tailwindcss/vite. Pin PostCSS to an empty
  // config so a parent directory's PostCSS file (the main client's v3
  // tailwind setup) doesn't get picked up.
  css: {
    postcss: { plugins: [] },
  },
  server: {
    port: 5180,
    host: true,
    proxy: {
      // Proxy /api/* to the FastAPI backend in dev so the admin app and the
      // server share an origin (avoids CORS during development). Configure
      // VITE_ADMIN_API_BASE in production if the admin lives on a different
      // host than the API.
      "/api": {
        target: "http://127.0.0.1:5055",
        changeOrigin: true,
      },
    },
  },
});

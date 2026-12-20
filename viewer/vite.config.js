import { defineConfig } from "vite";

// En développement, les appels /api sont relayés vers l'API locale (bf serve api).
export default defineConfig({
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8765" },
  },
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 1000 },
});

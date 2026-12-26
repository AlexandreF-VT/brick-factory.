import { defineConfig } from "vite";

// En développement, les appels /api sont relayés vers l'API locale (bf serve api).
export default defineConfig({
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8765" },
  },
  build: {
    // L'app, et la notice pour l'iPhone ou l'iPad (servie à part, voir api/share.py).
    rollupOptions: { input: ["index.html", "notice.html"] },
    outDir: "dist",
    emptyOutDir: true,
    chunkSizeWarningLimit: 1000,
    // L'app Mac affiche la page avec le WebKit du système : celui de Safari 15 sur macOS 12.
    target: "safari15",
  },
});

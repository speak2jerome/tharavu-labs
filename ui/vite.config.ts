import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Dev: `npm run dev` serves on 5173 and proxies the API (REST and WebSocket) to the backend on 8790.
// Build: static files in ../da_server/_assets/studio (inside the Python package, so a wheel carries them), served by
// the backend at http://127.0.0.1:8790/.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { "/api": { target: "http://127.0.0.1:8790", ws: true, changeOrigin: false } },
  },
  build: { outDir: "../da_server/_assets/studio", emptyOutDir: true, sourcemap: false, chunkSizeWarningLimit: 900 },
  test: { environment: "node", include: ["src/__tests__/**/*.test.ts"] },
});

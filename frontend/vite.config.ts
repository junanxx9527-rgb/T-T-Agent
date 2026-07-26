import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: fileURLToPath(new URL("../tt_agent/web_dist", import.meta.url)),
    emptyOutDir: true,
    sourcemap: false,
  },
});

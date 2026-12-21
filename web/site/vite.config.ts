import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { demoApi } from "../shared/demo/server.mjs";

export default defineConfig(({ mode }) => ({
  plugins: [react(), mode === "demo" && demoApi()],
  build: {
    outDir: "../../internal/siteui/dist",
    emptyOutDir: true,
    sourcemap: false,
  },
  server: {
    fs: { allow: [".", "../shared"] },
    port: 15174,
    proxy: mode === "demo" ? undefined : {
      "/api": "http://localhost:18081",
    },
  },
}));

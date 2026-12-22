/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Em desenvolvimento o Vite faz o papel do nginx: a página e a API ficam na mesma origem,
// então o navegador não precisa de CORS e o Origin do WebSocket é o do próprio front.
const apiTarget = process.env.GRIDTRAP_API_URL ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: apiTarget, ws: true },
    },
  },
  build: {
    target: "es2022",
  },
  test: {
    environment: "node",
    include: ["{src,demo}/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: [
        "src/**/*.test.{ts,tsx}",
        "src/testing/**",
        "src/main.tsx",
        "src/App.tsx",
        "src/map/AttackMap.tsx",
        "src/vite-env.d.ts",
      ],
      thresholds: { lines: 85, functions: 85, branches: 80, statements: 85 },
    },
  },
});

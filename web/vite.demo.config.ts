import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Demonstração estática para o GitHub Pages: o mesmo painel, com o transporte simulado.
export default defineConfig({
  root: "demo",
  // Caminhos relativos: o Pages serve o site em /gridtrap/, não na raiz.
  base: "./",
  plugins: [react()],
  build: {
    target: "es2022",
    outDir: "../dist-demo",
    emptyOutDir: true,
  },
});

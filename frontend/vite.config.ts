import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Même origine que l'API en développement comme en production (nginx) : pas de CORS à gérer.
    proxy: { "/api": process.env.FF_API_URL ?? "http://localhost:8000" },
  },
});

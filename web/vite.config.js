import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The build goes to ../public, which Vercel serves from its CDN and the
// FastAPI app serves locally. In development, /api calls go to port 8000.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../public", emptyOutDir: true },
  server: { proxy: { "/api": "http://localhost:8000" } },
});

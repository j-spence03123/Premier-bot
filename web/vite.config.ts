import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `npm run dev` serves the app with hot reload and forwards API and sign-in calls to the Python server
// (`python -m website --demo` or `python -m website`) on port 8090.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8090",
      "/auth": "http://127.0.0.1:8090",
    },
  },
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false },
});

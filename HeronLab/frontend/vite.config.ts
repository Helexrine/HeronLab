import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

/** Modules left out of this build, to be installed on their own: ``HERON_EXTERNAL_MODULES=video_notes``. */
const external = (process.env.HERON_EXTERNAL_MODULES ?? "").split(",").filter(Boolean);

const leaveOutModules: Plugin = {
  name: "heron-leave-out-modules",
  enforce: "pre",
  resolveId: (id) =>
    external.some((module) => id === `./modules/${module}/module`) ? "\0heron-left-out" : undefined,
  load: (id) => (id === "\0heron-left-out" ? "export default null;" : undefined),
};

export default defineConfig({
  plugins: [leaveOutModules, react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8787",
        changeOrigin: true,
      },
    },
  },
});

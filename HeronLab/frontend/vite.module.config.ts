// Builds the page of one module on its own: run by ``scripts/build_module.py``.
import path from "node:path";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

const id = process.env.HERON_MODULE ?? "";
const src = path.resolve(__dirname, "src");
const folder = path.join(src, "modules", id);
const PREFIX = "\0heron-host:";

/** Takes React and everything outside the module's folder from the application (``moduleHost.ts``). */
const useHost: Plugin = {
  name: "heron-host",
  enforce: "pre",
  resolveId(source, importer) {
    if (["react", "react/jsx-runtime", "react-dom"].includes(source)) return PREFIX + source;
    if (!importer || !source.startsWith(".")) return undefined;
    const target = path.resolve(path.dirname(importer), source);
    if (target.startsWith(folder + path.sep)) return undefined;
    if (target.endsWith(".css")) {
      throw new Error(`${importer} uses ${source}: the component it styles has to import it`);
    }
    return PREFIX + path.relative(src, target).split(path.sep).join("/");
  },
  load(source) {
    if (!source.startsWith(PREFIX)) return undefined;
    const name = JSON.stringify(source.slice(PREFIX.length));
    return {
      code: `const shared = globalThis.__heronHost[${name}];
if (!shared) throw new Error("HeronLab does not offer " + ${name});
export default shared;`,
      syntheticNamedExports: true,
    };
  },
};

export default defineConfig({
  plugins: [useHost, react()],
  define: { "process.env.NODE_ENV": '"production"' },
  build: {
    outDir: process.env.HERON_MODULE_OUT,
    emptyOutDir: true,
    lib: {
      entry: path.join(folder, "module.tsx"),
      formats: ["es"],
      fileName: () => "module.js",
      cssFileName: "module",
    },
  },
});

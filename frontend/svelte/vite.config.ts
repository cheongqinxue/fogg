import { fileURLToPath } from "node:url";
import { resolve } from "node:path";
import { defineConfig, loadEnv, searchForWorkspaceRoot } from "vite";
import { sveltekit } from "@sveltejs/kit/vite";

const appDirectory = fileURLToPath(new URL(".", import.meta.url));
const repositoryRoot = resolve(appDirectory, "../..");
const workspaceRoot = searchForWorkspaceRoot(appDirectory);

export default defineConfig(({ mode }) => {
  const repoEnv = loadEnv(mode, repositoryRoot, "");
  const agentTarget = (process.env.AGENT_API_BASE_URL || repoEnv.AGENT_API_BASE_URL || "http://127.0.0.1:18080").replace(/\/$/, "");
  const debugPort = Number(process.env.FRONTEND_WEB_PORT_DEBUG ?? repoEnv.FRONTEND_WEB_PORT_DEBUG ?? 8081);
  const webOrigin = (process.env.FOGG_WEB_AUTH_ORIGIN || repoEnv.FOGG_WEB_AUTH_ORIGIN || (mode === "production" ? "" : `http://127.0.0.1:${debugPort}`)).replace(/\/$/, "");
  const apiProxy = {
    "/api": {
      target: agentTarget,
      changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/api(?=\/|$)/, ""),
    },
  };

  return {
    plugins: [sveltekit()],
    define: { __FOGG_WEB_ORIGIN__: JSON.stringify(webOrigin) },
    server: { port: debugPort, fs: { allow: [workspaceRoot, repositoryRoot] }, proxy: apiProxy },
    preview: { port: Number(repoEnv.FRONTEND_WEB_PORT_RELEASE ?? 8090), proxy: apiProxy },
  };
});

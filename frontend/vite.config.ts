import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { SITE_PAGES, sitePage } from "./sitePages";

// The same build answers for every site; nginx picks the page by address.
const siteHtml: Plugin = {
  name: "site-html",
  enforce: "post",
  generateBundle(_, bundle) {
    const page = bundle["index.html"];
    if (page?.type !== "asset") return this.error("no index.html to make the other sites' pages from");
    for (const site of SITE_PAGES) this.emitFile({ type: "asset", fileName: `${site}.html`, source: sitePage(site, String(page.source)) });
  },
};

export default defineConfig({
  plugins: [react(), siteHtml],
  build: {
    rollupOptions: {
      output: {
        // Not Vite's index-*.js. Tabs still running the reverted
        // lib/freshBuild.ts (#517) reload when index.html names an
        // /assets/index-*.js other than their own, and on an iPhone that
        // reload left a blank page. They don't look for any other name.
        entryFileNames: "assets/app-[hash].js",
        // The libraries (React, the router, i18next, Supabase, Faro) in a
        // file of their own: it changes only when a dependency does, so a
        // returning visitor keeps it cached across our deploys and fetches
        // just the app's own code again (nginx marks /assets/ immutable).
        manualChunks(id) {
          if (id.includes("/node_modules/")) return "vendor";
        },
      },
    },
  },
  server: {
    host: true,
    port: 3000,
  },
  preview: {
    host: true,
    port: 3000,
  },
});

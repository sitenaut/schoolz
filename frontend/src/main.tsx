import React from "react";
import ReactDOM from "react-dom/client";
import { HelmetProvider } from "react-helmet-async";
import App from "./App";
import { initAnalytics } from "./lib/analytics";
import { initI18n, redirectToStoredLang, stripLangPrefix } from "./lib/i18n";
import { movedTo } from "./lib/sites";
import { initTelemetry } from "./lib/telemetry";
import { noteArrival } from "./lib/visits";
import "./styles.css";
import "./ui.css";

const elsewhere = movedTo(stripLangPrefix(window.location.pathname) + window.location.search + window.location.hash);
if (elsewhere) {
  window.location.replace(elsewhere);
} else {
  noteArrival();
  initTelemetry();
  initAnalytics();
}

if (!elsewhere && !redirectToStoredLang()) {
  // The non-English strings are one small JSON fetched before first paint,
  // so a Spanish visitor never sees English flash first.
  // Rendered whatever happens to the strings: a page with none is blank.
  void initI18n()
    .catch(() => undefined)
    .then(() => {
    ReactDOM.createRoot(document.getElementById("root")!).render(
      <React.StrictMode>
        <HelmetProvider>
          <App />
        </HelmetProvider>
      </React.StrictMode>
    );
  });
}

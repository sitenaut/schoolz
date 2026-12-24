/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_AUTH_MODE?: string;
  readonly VITE_SUPABASE_URL?: string;
  readonly VITE_SUPABASE_PUBLISHABLE_KEY?: string;
  readonly VITE_API_URL?: string;
  readonly VITE_APP_VERSION?: string;
  readonly VITE_FARO_URL?: string;
  readonly VITE_GA_MEASUREMENT_ID?: string;
  readonly VITE_PUBLIC_WEB_URL?: string;
  readonly VITE_LIVE_SITES?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

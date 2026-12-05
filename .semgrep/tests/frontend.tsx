import { supabase } from "../supabase";

export function subscribe(loadUser: (signedIn: boolean) => void, setToken: (t: string | null) => void) {
  const client = supabase;
  const { data: sub } = supabase.auth.onAuthStateChange((event, session) => {
    // ok: supabase-auth-call-in-auth-callback
    setToken(session?.access_token ?? null);
    // ruleid: supabase-auth-call-in-auth-callback
    void supabase.auth.getSession().then(({ data }) => setToken(data.session?.access_token ?? null));
    // ruleid: supabase-auth-call-in-auth-callback
    void client.auth.mfa.listFactors();
    if (event === "INITIAL_SESSION" && !session) {
      setTimeout(() => {
        // ok: supabase-auth-call-in-auth-callback
        void client.auth.refreshSession();
      }, 0);
      return;
    }
    setTimeout(() => void loadUser(Boolean(session)), 0);
  });
  return () => sub.subscription.unsubscribe();
}

export async function outsideTheCallback() {
  // ok: supabase-auth-call-in-auth-callback
  const { data } = await supabase.auth.getSession();
  return data.session;
}

export function Page() {
  return (
    <div>
      {/* ok: viewport-blocks-zoom */}
      <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    </div>
  );
}

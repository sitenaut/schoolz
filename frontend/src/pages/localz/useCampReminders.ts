import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../../context/AuthContext";
import { type CampReminder, fetchCampReminders, setCampReminder } from "../../lib/camps";

/** The signed-in visitor's camp reminders. An anonymous visitor never calls
 * the endpoint (it would 401): `reminders` stays null and `signedIn` false.
 * Kept per account, so signing out or in as someone else never shows the
 * last person's list. */
export function useCampReminders() {
  const { user } = useAuth();
  const userId = user ? String(user.id) : null;
  const [loaded, setLoaded] = useState<{ userId: string; list: CampReminder[] } | null>(null);
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<number | null>(null);

  useEffect(() => {
    if (!userId) return;
    let cancelled = false;
    fetchCampReminders()
      .then((list) => !cancelled && setLoaded({ userId, list }))
      .catch(() => !cancelled && setLoaded({ userId, list: [] }));
    return () => {
      cancelled = true;
    };
  }, [userId, version]);

  const toggle = useCallback(async (serviceId: string, on: boolean) => {
    setBusy(serviceId);
    setError(null);
    try {
      await setCampReminder(serviceId, on);
      setVersion((v) => v + 1);
    } catch (e) {
      setError((e as { status?: number }).status ?? 0);
    } finally {
      setBusy(null);
    }
  }, []);

  const reminders = userId && loaded?.userId === userId ? loaded.list : null;
  const has = (serviceId: string) => !!reminders?.some((r) => r.resource_service_id === serviceId);
  return { signedIn: !!userId, reminders, has, toggle, busy, error };
}

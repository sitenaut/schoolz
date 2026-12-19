import { useTranslation } from "react-i18next";
import { LOCALE } from "../../lib/i18n";
import { type CampFacts as Facts, dayLabel, gradesLabel } from "../../lib/camps";

/** "Ages 6-12" or "Grades K-5", from the numbers when the text is missing. */
export function useAgesLine(c: Pick<Facts, "ages_text" | "age_min" | "age_max" | "grade_min" | "grade_max">): string | null {
  const { t } = useTranslation();
  if (c.ages_text) return c.ages_text;
  if (c.age_min !== null && c.age_max !== null) return t("Ages {{min}}–{{max}}", { min: c.age_min, max: c.age_max });
  if (c.age_min !== null) return t("Ages {{min}} and up", { min: c.age_min });
  if (c.age_max !== null) return t("Ages {{max}} and under", { max: c.age_max });
  const g = gradesLabel(c.grade_min, c.grade_max);
  if (!g) return null;
  const vars = Object.fromEntries(Object.entries(g.vars ?? {}).map(([k, v]) => [k, v === "Pre-K" || v === "K" ? t(v) : v]));
  return t(g.text, vars);
}

/** "Registration opens Jan 15, 2027", or what the camp said about it. */
export function useOpensLine(c: Pick<Facts, "registration_opens_on" | "registration_opens_text">): string | null {
  const { t } = useTranslation();
  if (c.registration_opens_on) return t("Registration opens {{date}}", { date: dayLabel(c.registration_opens_on, LOCALE) });
  return c.registration_opens_text;
}

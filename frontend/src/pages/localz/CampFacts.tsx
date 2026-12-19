import { useTranslation } from "react-i18next";
import { seasonLabel, subjectLabel } from "../../lib/camps";

/** The season a camp's details are from, flagged when it isn't the summer ahead. */
export function SeasonTag({ season }: { season: number | null }) {
  const { t } = useTranslation();
  const label = seasonLabel(season);
  return <span className={`tag camp-season${label.stale ? " stale" : ""}`}>{t(label.text, label.vars)}</span>;
}

export function SubjectTags({ subjects }: { subjects: string[] }) {
  const { t } = useTranslation();
  if (!subjects.length) return null;
  return (
    <span className="camp-subjects">
      {subjects.map((s) => (
        <span key={s} className="tag localz-tag">
          {t(subjectLabel(s))}
        </span>
      ))}
    </span>
  );
}

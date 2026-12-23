/** The four classes enrolled now, seniors first: the graduation years a high
 * school's class pages exist for. The same rule as the API's
 * services/class_years.py:current_grad_years (a school year starts in July). */
export function enrolledGradYears(now = new Date()): number[] {
  const start = now.getMonth() >= 6 ? now.getFullYear() : now.getFullYear() - 1;
  return [start + 1, start + 2, start + 3, start + 4];
}

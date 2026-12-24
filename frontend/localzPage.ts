/** Localz's page is schoolz's with its own name, icon and home-screen entry:
 * what a browser tab, a bookmark or a link preview shows before (or without)
 * the app running. */
const CHANGES: [from: string | RegExp, to: string][] = [
  [/<title>.*?<\/title>/s, "<title>Find help in New Jersey: food, housing, health · Localz</title>"],
  [
    /(<meta name="description" content=")[^"]*"/,
    '$1Food pantries, help with rent and utilities, clinics, child care and more across New Jersey. Free to use, no account needed."',
  ],
  ['<link rel="icon" href="/favicon.svg"', '<link rel="icon" href="/localz-icon.svg"'],
  ['<link rel="icon" href="/favicon.png"', '<link rel="icon" href="/localz-icon-32.png"'],
  ['href="/apple-touch-icon.png"', 'href="/localz-touch-icon.png"'],
  ['href="/site.webmanifest"', 'href="/localz.webmanifest"'],
  ['name="theme-color" content="#1f7f9f"', 'name="theme-color" content="#2e6b5c"'],
];

export function localzPage(html: string): string {
  return CHANGES.reduce((page, [from, to]) => {
    const changed = page.replace(from, to);
    if (changed === page) throw new Error(`index.html no longer has ${from}: fix localzPage.ts`);
    return changed;
  }, html);
}

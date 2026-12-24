/** Another site's page is schoolz's with its own name, icon and home-screen
 * entry: what a browser tab, a bookmark or a link preview shows before (or
 * without) the app running. */
type Look = { title: string; description: string; color: string };

const LOOKS: Record<"localz" | "campz", Look> = {
  localz: {
    title: "Find help in New Jersey: food, housing, health · Localz",
    description: "Food pantries, help with rent and utilities, clinics, child care and more across New Jersey. Free to use, no account needed.",
    color: "#2e6b5c",
  },
  campz: {
    title: "Summer camps in South Jersey · Campz",
    description: "Summer camps in Camden, Burlington and Gloucester counties: theatre, dance, sports, STEM and day camps, with ages, dates and prices.",
    color: "#5a4a9c",
  },
};

export const SITE_PAGES = Object.keys(LOOKS) as (keyof typeof LOOKS)[];

export function sitePage(site: keyof typeof LOOKS, html: string): string {
  const look = LOOKS[site];
  const changes: [from: string | RegExp, to: string][] = [
    [/<title>.*?<\/title>/s, `<title>${look.title}</title>`],
    [/(<meta name="description" content=")[^"]*"/, `$1${look.description}"`],
    ['<link rel="icon" href="/favicon.svg"', `<link rel="icon" href="/${site}-icon.svg"`],
    ['<link rel="icon" href="/favicon.png"', `<link rel="icon" href="/${site}-icon-32.png"`],
    ['href="/apple-touch-icon.png"', `href="/${site}-touch-icon.png"`],
    ['href="/site.webmanifest"', `href="/${site}.webmanifest"`],
    ['name="theme-color" content="#1f7f9f"', `name="theme-color" content="${look.color}"`],
  ];
  return changes.reduce((page, [from, to]) => {
    const changed = page.replace(from, to);
    if (changed === page) throw new Error(`index.html no longer has ${from}: fix sitePages.ts`);
    return changed;
  }, html);
}

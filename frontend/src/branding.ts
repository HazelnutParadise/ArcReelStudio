// Brand configuration — single source of truth for product naming.
// Override at build time via Vite env vars
// (VITE_BRAND_NAME / VITE_BRAND_TAGLINE / VITE_BRAND_DESCRIPTION).
//
// Source code references BRAND.name (or the [[brand]] placeholder in i18n
// resources) so the displayed product name is not hardcoded across files.
// The name defaults to the upstream brand. The tagline and description are
// user-visible sentences, so their defaults live in the i18n `common` resources
// (brand_tagline / brand_description) and follow the interface language; an env
// override replaces them in every language (see brand-metadata.ts).

const env = import.meta.env as Record<string, string | undefined>;

// Trim + empty check so VITE_BRAND_NAME="" (or whitespace) counts as "not set",
// matching the documented "Empty = upstream defaults" contract.
function override(value: string | undefined): string | undefined {
  if (typeof value !== "string") return undefined;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : undefined;
}

export const BRAND = {
  name: override(env.VITE_BRAND_NAME) ?? "ArcReel",
  /** Build-time override of the tagline; undefined means use the i18n default. */
  tagline: override(env.VITE_BRAND_TAGLINE),
  /** Build-time override of the meta description; undefined means use the i18n default. */
  description: override(env.VITE_BRAND_DESCRIPTION),
} as const;

export function brandDocumentTitle(tagline: string): string {
  return `${BRAND.name} · ${tagline}`;
}

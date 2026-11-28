import { afterEach, beforeEach, describe, expect, it, vi } from "vite-plus/test";

import i18n from "@/i18n";

const ORIGINAL_TITLE = document.title;

describe("applyBrandMetadata", () => {
  beforeEach(() => {
    vi.resetModules();
    document.head.innerHTML = '<meta name="description" content="placeholder" />';
  });
  afterEach(async () => {
    vi.unstubAllEnvs();
    document.title = ORIGINAL_TITLE;
    await i18n.changeLanguage("zh");
  });

  it("没有构建期覆盖时，标题与描述取当前界面语言的默认文案", async () => {
    const { applyBrandMetadata } = await import("@/brand-metadata");
    await i18n.changeLanguage("zh-TW");
    applyBrandMetadata(i18n);
    expect(document.title).toBe(`ArcReel · ${i18n.t("brand_tagline")}`);
    expect(document.title).toContain("影片");
    expect(document.querySelector<HTMLMetaElement>('meta[name="description"]')?.content).toBe(
      i18n.t("brand_description"),
    );

    await i18n.changeLanguage("en");
    applyBrandMetadata(i18n);
    expect(document.title).toBe("ArcReel · Agent-driven AI video creation studio");
  });

  it("构建期覆盖对所有语言生效", async () => {
    vi.stubEnv("VITE_BRAND_TAGLINE", "  My tagline ");
    vi.stubEnv("VITE_BRAND_DESCRIPTION", "My description");
    const { applyBrandMetadata } = await import("@/brand-metadata");
    await i18n.changeLanguage("zh-TW");
    applyBrandMetadata(i18n);
    expect(document.title).toBe("ArcReel · My tagline");
    expect(document.querySelector<HTMLMetaElement>('meta[name="description"]')?.content).toBe("My description");
  });
});

import type { i18n as I18n } from "i18next";

import { BRAND, brandDocumentTitle } from "@/branding";

/**
 * 按 BRAND 设置文档标题与 meta description（index.html 里的 <title> 与 <meta name="description"> 只是加载阶段的占位）。
 * 标语与描述没有构建期覆盖时取当前界面语言的默认文案，所以切换语言后要再调用一次。
 */
export function applyBrandMetadata(i18n: I18n): void {
  document.title = brandDocumentTitle(BRAND.tagline ?? i18n.t("brand_tagline"));
  const metaDescription = document.querySelector<HTMLMetaElement>('meta[name="description"]');
  if (metaDescription) {
    metaDescription.content = BRAND.description ?? i18n.t("brand_description");
  }
}

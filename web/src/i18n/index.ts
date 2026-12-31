import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import type { LanguageCode } from "../types";
import en from "./locales/en.json";
import ja from "./locales/ja.json";
import zhCn from "./locales/zh_cn.json";

export const LANGUAGE_STORAGE_KEY = "dji_fw_lang";

export const LANGUAGE_OPTIONS: { code: LanguageCode; label: string }[] = [
  { code: "zh_cn", label: "中文" },
  { code: "en", label: "English" },
  { code: "ja", label: "日本語" },
];

export function normalizeLang(raw: string | null | undefined): LanguageCode {
  const cleaned = (raw || "").trim().toLowerCase().replace(/-/g, "_");
  if (cleaned.startsWith("zh")) return "zh_cn";
  if (cleaned.startsWith("ja")) return "ja";
  return "en";
}

function detectInitialLanguage(): LanguageCode {
  try {
    const saved = localStorage.getItem(LANGUAGE_STORAGE_KEY);
    if (saved === "zh_cn" || saved === "en" || saved === "ja") {
      return saved;
    }
  } catch {
    // Ignore storage access errors
  }
  return normalizeLang(navigator.language);
}

void i18n.use(initReactI18next).init({
  resources: {
    zh_cn: { translation: zhCn },
    en: { translation: en },
    ja: { translation: ja },
  },
  lng: detectInitialLanguage(),
  fallbackLng: "en",
  interpolation: {
    escapeValue: false,
  },
});

export function setAppLanguage(code: LanguageCode): void {
  void i18n.changeLanguage(code);
  try {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, code);
  } catch {
    // Ignore storage access errors
  }
  document.documentElement.lang = code === "zh_cn" ? "zh-CN" : code;
}

document.documentElement.lang =
  i18n.language === "zh_cn" ? "zh-CN" : i18n.language;

export default i18n;

// i18n.js — the interface language: 中文 or English, chosen per browser (localStorage rd_lang, else the browser's own).
//
// The Chinese text written in the code is the key. t("还没有版本。") gives it back in Chinese, or its English from
// en.js; {name} marks a value: t("{n} 个版本", { n: 3 }). An English entry may be a function of the values (plurals).
// The server gets the language with every request (X-Desk-Lang) and translates the text it sends (desk/i18n.py).
import { EN } from "./en.js";

export const LANGS = { zh: "中文", en: "English" };

function pick() {
  const saved = localStorage.getItem("rd_lang");
  if (saved === "zh" || saved === "en") return saved;
  return /^zh\b/i.test(navigator.language || "") ? "zh" : "en";
}
export const LANG = pick();
document.documentElement.lang = LANG === "zh" ? "zh-CN" : "en";
document.title = LANG === "zh" ? "Research Desk · 投研" : "Research Desk";

const fill = (s, p) => String(s).replace(/\{(\w+)\}/g, (m, k) => (p && p[k] !== undefined && p[k] !== null ? String(p[k]) : m));
const missing = new Set();

export function t(zh, p) {
  if (LANG === "zh") return fill(zh, p);
  const en = EN[zh];
  if (en === undefined) {
    if (!missing.has(zh)) { missing.add(zh); console.warn("i18n: no English for", JSON.stringify(zh)); }
    return fill(zh, p);
  }
  return typeof en === "function" ? en(p || {}) : fill(en, p);
}

// A value stored in Chinese and shown as it is (a severity, a ruling, a source kind, a project kind): its English for
// this group when there is one. The data keeps the Chinese value, which the code compares.
export function tv(group, v) {
  if (LANG === "zh" || v === null || v === undefined || v === "") return v ?? "";
  const s = String(v);
  const en = EN[`${group}:${s}`] ?? EN[s];
  return en === undefined || typeof en === "function" ? s : en;
}

export function setLang(lang) {
  if (lang === LANG || !LANGS[lang]) return;
  localStorage.setItem("rd_lang", lang);
  location.reload();
}

// Money: the unit of a stock's trading currency, from the run's spec or the symbol (A shares CNY, .HK HKD, else USD).
export function currencyOf(symbol) {
  const s = String(symbol || "").toUpperCase();
  return /\.(SS|SZ|BJ)$/.test(s) ? "CNY" : s.endsWith(".HK") ? "HKD" : "USD";
}
const UNIT_ZH = { CNY: "元", HKD: "港元", USD: "美元" };
export function moneyUnit(currency) {
  if (!currency) return "";
  return LANG === "zh" ? " " + (UNIT_ZH[currency] || currency) : " " + currency;
}

// Lists and pauses: "、" and "，" in Chinese, ", " in English.
export const SEP = LANG === "zh" ? "、" : ", ";
export const COLON = LANG === "zh" ? "：" : ": ";

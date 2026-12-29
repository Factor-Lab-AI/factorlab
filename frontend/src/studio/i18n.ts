import { ref } from 'vue'

export type Locale = 'zh-CN' | 'en'
const storageKey = 'factorlab.studio.locale'

export function initialLocale(): Locale {
  try {
    return localStorage.getItem(storageKey) === 'en' ? 'en' : 'zh-CN'
  } catch {
    return 'zh-CN'
  }
}

export const locale = ref<Locale>(initialLocale())

/** Use in a render or computed context so existing controls retain their state. */
export function t(zh: string, en: string): string {
  return locale.value === 'en' ? en : zh
}

export function setLocale(value: Locale) {
  locale.value = value
  try {
    localStorage.setItem(storageKey, value)
  } catch {
    // Privacy mode may disallow local storage. Switching still works in this tab.
  }
}

export function toggleLocale() {
  setLocale(locale.value === 'en' ? 'zh-CN' : 'en')
}

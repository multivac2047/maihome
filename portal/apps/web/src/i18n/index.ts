import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import enCommon from '../locales/en/common.json'
import enAuth from '../locales/en/auth.json'
import nlCommon from '../locales/nl/common.json'
import nlAuth from '../locales/nl/auth.json'

const STORAGE_KEY = 'maihome-lang'

/** Dutch first: the study runs in Flanders and the Netherlands, and 38 of 40
 *  respondents chose Dutch. An English default would be a small daily friction
 *  for almost every real user. */
export function detectLanguage(): 'nl' | 'en' {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved === 'nl' || saved === 'en') return saved
  } catch {}
  return navigator.language?.toLowerCase().startsWith('en') ? 'en' : 'nl'
}

export function setLanguage(lng: 'nl' | 'en') {
  try { localStorage.setItem(STORAGE_KEY, lng) } catch {}
  i18n.changeLanguage(lng)
  document.documentElement.lang = lng
}

i18n.use(initReactI18next).init({
  resources: {
    en: { common: enCommon, auth: enAuth },
    nl: { common: nlCommon, auth: nlAuth },
  },
  lng: detectLanguage(),
  fallbackLng: 'nl',
  defaultNS: 'common',
  interpolation: { escapeValue: false },
})

document.documentElement.lang = i18n.language
export default i18n

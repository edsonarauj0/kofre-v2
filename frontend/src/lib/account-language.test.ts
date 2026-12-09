import { describe, expect, it } from 'vitest'
import {
  accountLanguageToApply,
  LANGUAGE_CHOSEN_KEY,
  LANGUAGE_FROM_ACCOUNT_KEY,
  markLanguageFromAccount,
} from './account-language'

function storage(items: Record<string, string> = {}): Storage {
  const map = new Map(Object.entries(items))
  return {
    get length() {
      return map.size
    },
    clear: () => map.clear(),
    getItem: (key) => map.get(key) ?? null,
    key: (index) => [...map.keys()][index] ?? null,
    removeItem: (key) => void map.delete(key),
    setItem: (key, value) => void map.set(key, value),
  }
}

describe('accountLanguageToApply', () => {
  it('applies the account language over the default fallback', () => {
    expect(accountLanguageToApply('en', 'pt-BR', storage())).toBe('en')
    // i18next caches its default fallback too: that is not a choice.
    expect(accountLanguageToApply('en', 'pt-BR', storage({ i18nextLng: 'pt-BR' }))).toBe('en')
    expect(accountLanguageToApply('zh', 'pt-BR', storage())).toBe('zh-CN')
  })

  it('keeps a language picked in this browser', () => {
    const picked = storage({ [LANGUAGE_CHOSEN_KEY]: '1', i18nextLng: 'pt-BR' })
    expect(accountLanguageToApply('en', 'pt-BR', picked)).toBeNull()
    // Picked before picks were marked, or opened from a `?lng=` link.
    expect(accountLanguageToApply('pt-BR', 'es', storage({ i18nextLng: 'es' }))).toBeNull()
  })

  it('follows the account again when this browser only took it from there', () => {
    const fromAccount = storage({ [LANGUAGE_FROM_ACCOUNT_KEY]: 'en', i18nextLng: 'en' })
    expect(accountLanguageToApply('es', 'en', fromAccount)).toBe('es')
  })

  it('keeps a `?lng=` link opened after the account set the language', () => {
    // The account set en here; a later `?lng=es` link cached es.
    const linked = storage({ [LANGUAGE_FROM_ACCOUNT_KEY]: 'en', i18nextLng: 'es' })
    expect(accountLanguageToApply('en', 'es', linked)).toBeNull()
    // Default language from a link counts too once the account set something else.
    const portuguese = storage({ [LANGUAGE_FROM_ACCOUNT_KEY]: 'en', i18nextLng: 'pt-BR' })
    expect(accountLanguageToApply('en', 'pt-BR', portuguese)).toBeNull()
  })

  it('remembers which language came from the account', () => {
    const store = storage()
    markLanguageFromAccount('pt-BR', store)
    expect(store.getItem(LANGUAGE_FROM_ACCOUNT_KEY)).toBe('pt-BR')
  })

  it('does nothing without a language, or when it is already the current one', () => {
    expect(accountLanguageToApply(undefined, 'pt-BR', storage())).toBeNull()
    expect(accountLanguageToApply('', 'pt-BR', storage())).toBeNull()
    expect(accountLanguageToApply(5, 'pt-BR', storage())).toBeNull()
    expect(accountLanguageToApply('pt-BR', 'pt-BR', storage())).toBeNull()
  })
})

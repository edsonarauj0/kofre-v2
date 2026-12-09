import { describe, expect, it } from 'vitest'
import { toolActivity } from './agent-tool-activity'

describe('toolActivity', () => {
  it.each([
    ['kofre__list_accounts', 'accounts'],
    ['list_accounts', 'accounts'],
    ['kofre__get_account_summary', 'accounts'],
    ['kofre__list_transactions', 'transactions'],
    ['kofre__list_asset_transactions', 'assets'],
    ['kofre__list_recurring_transactions', 'recurring'],
    ['kofre__get_recurring_subscriptions', 'recurring'],
    ['kofre__list_transfer_candidates', 'transfers'],
    ['kofre__get_budget_vs_actual', 'budgets'],
    ['kofre__list_group_settlements', 'groups'],
    ['kofre__get_cash_flow', 'reports'],
    ['kofre__get_net_worth', 'reports'],
    ['kofre__aggregate', 'reports'],
    ['kofre__search_all', 'search'],
    ['kofre__search_knowledge_base', 'knowledge'],
    ['kofre__propose_create_rule', 'proposal'],
    ['kofre__preview_rule', 'rules'],
  ])('%s reads as %s', (name, activity) => {
    expect(toolActivity(name)).toBe(activity)
  })

  it('never reads meaning into another server\'s tools', () => {
    expect(toolActivity('github__list_accounts')).toBe('other')
  })

  it('falls back to the generic activity for an unknown tool', () => {
    expect(toolActivity('kofre__something_new')).toBe('other')
  })
})

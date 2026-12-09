import { fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { RuleDialog } from '@/components/rule-dialog'
import { rules } from '@/lib/api'
import { renderWithProviders, t } from '@/test/utils'

vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences: { currency_display: 'BRL' } } }),
}))

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    rules: { ...actual.rules, preview: vi.fn() },
  }
})

const ACCOUNTS = [
  { id: 'acc-synced', name: 'BANCO INTER', type: 'checking', connection_id: 'conn-1', is_closed: false },
  { id: 'acc-manual', name: 'A receber - Casa (Aline)', type: 'investment', connection_id: null, is_closed: false },
  { id: 'acc-closed', name: 'Old Manual', type: 'savings', connection_id: null, is_closed: true },
]

beforeEach(() => {
  vi.mocked(rules.preview).mockResolvedValue({
    matched: 1,
    will_change: 1,
    will_apply: true,
    offset: 0,
    sample: [
      {
        id: 'tx-1',
        date: '2026-12-04',
        description: 'Pix recebido - Aline Alves De Amorim',
        amount: 1000,
        currency: 'BRL',
        type: 'credit',
        current_category_id: null,
        current_category_name: null,
        new_category_id: null,
        new_category_name: null,
        new_transfer_account_id: 'acc-manual',
        new_transfer_account_name: 'A receber - Casa (Aline)',
        will_change: true,
      },
    ],
  })
})

describe('RuleDialog link_transfer action', () => {
  it('switches action type via the popover picker and truncates trigger text', async () => {
    const onSave = vi.fn()
    renderWithProviders(
      <RuleDialog
        open
        onClose={vi.fn()}
        rule={null}
        categories={[]}
        categoryGroups={[]}
        accounts={ACCOUNTS}
        payees={[]}
        onSave={onSave}
        loading={false}
        initialData={{
          name: 'Switch Action',
          conditions: [{ field: 'description', op: 'contains', value: 'Aline' }],
          actions: [{ op: 'set_category', value: '' }],
        }}
      />,
    )

    const actionTrigger = screen.getByRole('button', { name: t('rules.setCategory') })
    expect(actionTrigger.querySelector('.truncate')).not.toBeNull()

    fireEvent.click(actionTrigger)
    fireEvent.click(await screen.findByText(t('rules.linkTransfer')))

    fireEvent.click(screen.getByRole('button', { name: t('rules.selectManualAccount') }))
    fireEvent.click(await screen.findByText('A receber - Casa (Aline)'))
    fireEvent.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        actions: [{ op: 'link_transfer', value: 'acc-manual' }],
      }),
    )
  })

  it('lists only open manual accounts in the searchable picker and submits link_transfer action', async () => {
    const onSave = vi.fn()
    renderWithProviders(
      <RuleDialog
        open
        onClose={vi.fn()}
        rule={null}
        categories={[]}
        categoryGroups={[]}
        accounts={ACCOUNTS}
        payees={[]}
        onSave={onSave}
        loading={false}
        initialData={{
          name: 'Casa Aline',
          conditions: [{ field: 'description', op: 'contains', value: 'Aline' }],
          actions: [{ op: 'link_transfer', value: '' }],
        }}
      />,
    )

    // Save stays disabled until a target manual account is selected.
    expect(screen.getByRole('button', { name: t('common.save') })).toBeDisabled()

    // Open the searchable AccountSelect popover (same pattern as CategorySelect).
    fireEvent.click(screen.getByRole('button', { name: t('rules.selectManualAccount') }))

    expect(await screen.findByPlaceholderText(t('accounts.searchPlaceholder'))).toBeInTheDocument()
    expect(screen.getByText('A receber - Casa (Aline)')).toBeInTheDocument()
    expect(screen.queryByText('BANCO INTER')).not.toBeInTheDocument()
    expect(screen.queryByText('Old Manual')).not.toBeInTheDocument()

    fireEvent.click(screen.getByText('A receber - Casa (Aline)'))
    fireEvent.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        actions: [{ op: 'link_transfer', value: 'acc-manual' }],
      }),
    )
  })

  it('shows a hint when no manual accounts are available', () => {
    renderWithProviders(
      <RuleDialog
        open
        onClose={vi.fn()}
        rule={null}
        categories={[]}
        categoryGroups={[]}
        accounts={[ACCOUNTS[0]]}
        payees={[]}
        onSave={vi.fn()}
        loading={false}
        initialData={{
          name: 'No manual',
          conditions: [{ field: 'description', op: 'contains', value: 'Aline' }],
          actions: [{ op: 'link_transfer', value: '' }],
        }}
      />,
    )

    expect(screen.getByText(t('rules.noManualAccountsHint'))).toBeInTheDocument()
  })

  it('renders the transfer target account in the preview table', async () => {
    renderWithProviders(
      <RuleDialog
        open
        onClose={vi.fn()}
        rule={null}
        categories={[]}
        categoryGroups={[]}
        accounts={ACCOUNTS}
        payees={[]}
        onSave={vi.fn()}
        loading={false}
        initialData={{
          name: 'Casa Aline',
          conditions: [{ field: 'description', op: 'contains', value: 'Aline' }],
          actions: [{ op: 'link_transfer', value: 'acc-manual' }],
        }}
      />,
    )

    fireEvent.click(screen.getByRole('button', { name: new RegExp(t('rules.preview')) }))

    await waitFor(() => {
      expect(
        screen.getByText(t('rules.previewTransferTo', { account: 'A receber - Casa (Aline)' })),
      ).toBeInTheDocument()
    })
  })
})

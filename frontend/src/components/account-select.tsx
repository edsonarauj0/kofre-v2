import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckIcon, ChevronDownIcon } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { AccountIcon } from '@/components/account-icon'
import { getAccountName } from '@/lib/account-utils'
import { cn, normalizeText } from '@/lib/utils'

export interface AccountSelectOption {
  id: string
  name: string
  display_name?: string | null
  type?: string
  institution_logo_url?: string | null
}

interface AccountSelectProps {
  value: string
  onChange: (value: string) => void
  accounts: AccountSelectOption[]
  currentAccount?: AccountSelectOption | null
  placeholder?: string
  disabled?: boolean
  className?: string
  contentProps?: React.ComponentProps<typeof PopoverContent>
  id?: string
  labelledBy?: string
}

/** Searchable account picker using the same Popover + Command pattern as CategorySelect. */
export function AccountSelect({
  value,
  onChange,
  accounts,
  currentAccount,
  placeholder,
  disabled = false,
  className,
  contentProps,
  id,
  labelledBy,
}: AccountSelectProps) {
  const valueId = useId()
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')

  const resolvedPlaceholder = placeholder ?? t('rules.selectAccount')

  const options = useMemo(() => {
    const list = accounts ?? []
    if (value && currentAccount && !list.some((acc) => acc.id === value)) {
      return [...list, currentAccount]
    }
    return list
  }, [accounts, currentAccount, value])

  const selectedAccount = useMemo(
    () => options.find((acc) => acc.id === value) ?? (currentAccount?.id === value ? currentAccount : undefined),
    [options, currentAccount, value],
  )

  function handleOpenChange(next: boolean) {
    setOpen(next)
    if (!next) setSearch('')
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <button
          id={id}
          type="button"
          disabled={disabled}
          aria-labelledby={labelledBy ? `${labelledBy} ${valueId}` : undefined}
          className={cn(
            'flex w-full items-center justify-between gap-2 rounded-md border border-input bg-card px-3 py-2 text-sm text-start shadow-xs transition-[color,box-shadow] outline-hidden focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-input/30 dark:hover:bg-input/50 h-9 cursor-pointer',
            className,
          )}
        >
          <span id={valueId} className="flex items-center gap-2 min-w-0 truncate">
            {selectedAccount ? (
              <>
                {selectedAccount.type ? (
                  <AccountIcon
                    account={{
                      type: selectedAccount.type,
                      institution_logo_url: selectedAccount.institution_logo_url,
                    }}
                    size="xs"
                  />
                ) : null}
                <span className="truncate">{getAccountName(selectedAccount)}</span>
              </>
            ) : (
              <span className="text-muted-foreground truncate">{resolvedPlaceholder}</span>
            )}
          </span>
          <ChevronDownIcon className="size-4 shrink-0 opacity-50" />
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-[var(--radix-popover-trigger-width)] p-0 overflow-hidden"
        {...contentProps}
      >
        <Command
          filter={(itemValue, query, keywords) => {
            const text = keywords?.length ? keywords.join(' ') : itemValue
            return normalizeText(text).includes(normalizeText(query)) ? 1 : 0
          }}
        >
          <CommandInput
            placeholder={t('accounts.searchPlaceholder')}
            value={search}
            onValueChange={setSearch}
          />
          <CommandList>
            <CommandEmpty>{t('accounts.noAccountsFound')}</CommandEmpty>
            <CommandGroup>
              {options.map((acc) => {
                const label = getAccountName(acc)
                return (
                  <CommandItem
                    key={acc.id}
                    value={acc.id}
                    keywords={[label, acc.name]}
                    onSelect={() => {
                      onChange(acc.id)
                      handleOpenChange(false)
                    }}
                    className="cursor-pointer"
                  >
                    <div className="flex items-center gap-2 min-w-0 truncate flex-1">
                      {acc.type ? (
                        <AccountIcon
                          account={{
                            type: acc.type,
                            institution_logo_url: acc.institution_logo_url,
                          }}
                          size="xs"
                        />
                      ) : null}
                      <span className="truncate">{label}</span>
                    </div>
                    {value === acc.id && <CheckIcon className="size-4 shrink-0" />}
                  </CommandItem>
                )
              })}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}

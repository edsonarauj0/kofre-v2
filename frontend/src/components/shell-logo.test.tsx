import { describe, expect, it } from 'vitest'

import { ShellLogo } from '@/components/shell-logo'
import { renderWithProviders } from '@/test/utils'

describe('ShellLogo', () => {
  it('renders the logo image at the default size', () => {
    const { container } = renderWithProviders(<ShellLogo />)

    const img = container.querySelector('img')!
    expect(img).toBeInTheDocument()
    expect(img).toHaveAttribute('src', '/logo.svg')
    expect(img).toHaveAttribute('width', '24')
    expect(img).toHaveAttribute('height', '24')
  })

  it('honours an explicit size on both axes', () => {
    const { container } = renderWithProviders(<ShellLogo size={64} />)

    const img = container.querySelector('img')!
    expect(img).toHaveAttribute('width', '64')
    expect(img).toHaveAttribute('height', '64')
  })

  it('keeps aspect ratio intact with object-contain', () => {
    const { container } = renderWithProviders(<ShellLogo size={120} />)

    const img = container.querySelector('img')!
    expect(img).toHaveClass('object-contain')
  })

  it('accepts a className', () => {
    const { container } = renderWithProviders(
      <ShellLogo className="text-primary" />,
    )

    expect(container.querySelector('img')).toHaveClass('text-primary')
  })
})

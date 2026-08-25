import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ResponsiveTable } from './ResponsiveTable'

describe('ResponsiveTable', () => {
  it('creates an accessible horizontal scroll region with a non-collapsing table', () => {
    const markup = renderToStaticMarkup(
      <ResponsiveTable label="Sample data">
        <tbody>
          <tr>
            <td>Readable value</td>
          </tr>
        </tbody>
      </ResponsiveTable>,
    )

    expect(markup).toContain('role="region"')
    expect(markup).toContain('aria-label="Sample data"')
    expect(markup).toContain('tabindex="0"')
    expect(markup).toContain('overflow-x-auto')
    expect(markup).toContain('min-w-[56rem]')
    expect(markup).toContain('max-w-none')
    expect(markup).toContain('whitespace-nowrap')
  })
})

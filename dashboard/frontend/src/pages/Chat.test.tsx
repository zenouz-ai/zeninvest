import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import Chat from './Chat'

function renderChat(initialEntry = '/chat'): string {
  return renderToStaticMarkup(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Chat />
    </MemoryRouter>
  )
}

describe('Chat page', () => {
  it('renders the canonical dashboard chat surface', () => {
    const markup = renderChat('/chat')

    expect(markup).toContain('Chat')
    expect(markup).toContain('canonical dashboard surface')
    expect(markup).toContain('Conversation Console')
    expect(markup).toContain('Legacy Slack Audit')
  })
})

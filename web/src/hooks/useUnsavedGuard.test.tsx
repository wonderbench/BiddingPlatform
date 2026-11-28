import { App } from 'antd'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { Link, RouterProvider, createMemoryRouter, useLocation } from 'react-router-dom'
import { useUnsavedGuard } from './useUnsavedGuard'

function Page({ dirty }: { dirty: boolean }) {
  useUnsavedGuard(dirty)
  const loc = useLocation()
  return (
    <div>
      <div data-testid="loc">{loc.pathname + loc.search}</div>
      <Link to="/other">go-other</Link>
      <Link to="/page?tab=2">go-query</Link>
    </div>
  )
}

function setup(dirty: boolean) {
  const router = createMemoryRouter(
    [
      { path: '/page', element: <Page dirty={dirty} /> },
      { path: '/other', element: <div data-testid="other">other</div> },
    ],
    { initialEntries: ['/page'] },
  )
  render(
    <App>
      <RouterProvider router={router} />
    </App>,
  )
  return router
}

describe('useUnsavedGuard', () => {
  it('dirty: navigating away shows confirm; 留在此页 keeps location', async () => {
    const router = setup(true)
    await userEvent.click(screen.getByText('go-other'))
    expect((await screen.findAllByText('有未保存的修改')).length).toBeGreaterThan(0)

    await userEvent.click(screen.getByRole('button', { name: /留在此页/ }))
    expect(router.state.location.pathname).toBe('/page')
    expect(screen.getByTestId('loc')).toHaveTextContent('/page')
  })

  it('dirty: 离开 navigates away', async () => {
    const router = setup(true)
    await userEvent.click(screen.getByText('go-other'))
    await userEvent.click(await screen.findByRole('button', { name: /离\s*开/ }))
    expect(await screen.findByTestId('other')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/other')
  })

  it('not dirty: navigates without prompt', async () => {
    const router = setup(false)
    await userEvent.click(screen.getByText('go-other'))
    expect(await screen.findByTestId('other')).toBeInTheDocument()
    expect(screen.queryByText('有未保存的修改')).not.toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/other')
  })

  it('dirty: query-string-only change does not prompt', async () => {
    setup(true)
    await userEvent.click(screen.getByText('go-query'))
    await waitFor(() => expect(screen.getByTestId('loc')).toHaveTextContent('/page?tab=2'))
    expect(screen.queryByText('有未保存的修改')).not.toBeInTheDocument()
  })
})

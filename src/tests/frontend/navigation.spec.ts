import { fireEvent, render, screen, waitFor, within } from '@testing-library/vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../../app/frontend/src/App.vue'
import { createPolicyRouter } from '../../app/frontend/src/router'
import { useAuthStore } from '../../app/frontend/src/stores/auth'

describe('权限导航', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('普通用户只看到授权菜单，并在左下角显示身份和版本', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 2, username: 'reader', role: 'user', pages: ['policies'] }
    auth.version = 'v0.12'
    const router = createPolicyRouter(pinia, createMemoryHistory())
    await router.push('/policies')
    await router.isReady()

    render(App, { global: { plugins: [pinia, router] } })

    const navigation = screen.getByRole('navigation', { name: '主导航' })
    expect(navigation).toHaveTextContent('政策数据库')
    expect(within(navigation).getByRole('link', { name: '政策图谱' })).toBeInTheDocument()
    expect(within(navigation).getByRole('button', { name: '系统管理' })).toBeInTheDocument()
    expect(within(navigation).getByRole('link', { name: 'AI 接入' })).toBeInTheDocument()
    expect(within(navigation).queryByText('权限管理')).not.toBeInTheDocument()
    expect(within(navigation).queryByText('系统配置')).not.toBeInTheDocument()
    expect(screen.getByText('reader')).toBeInTheDocument()
    expect(screen.getByText('v0.12')).toBeInTheDocument()
  })

  it('普通用户只看到有权限的系统二级菜单', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 2, username: 'reader', role: 'user', pages: ['settings'] }
    const router = createPolicyRouter(pinia, createMemoryHistory())
    await router.push('/settings')
    await router.isReady()

    render(App, { global: { plugins: [pinia, router] } })

    const navigation = screen.getByRole('navigation', { name: '主导航' })
    expect(within(navigation).getByRole('button', { name: '系统管理' })).toBeInTheDocument()
    expect(within(navigation).getByRole('link', { name: '系统配置' })).toBeInTheDocument()
    expect(within(navigation).getByRole('link', { name: 'AI 接入' })).toBeInTheDocument()
    expect(within(navigation).queryByText('权限管理')).not.toBeInTheDocument()
  })

  it('管理员在系统管理菜单下看到全部二级菜单', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 1, username: 'admin', role: 'admin', pages: [] }
    const router = createPolicyRouter(pinia, createMemoryHistory())
    await router.push('/policies')
    await router.isReady()

    render(App, { global: { plugins: [pinia, router] } })

    const navigation = screen.getByRole('navigation', { name: '主导航' })
    for (const item of ['政策图谱', '政策数据库', '任务中心', '推送管理', '政策分析']) {
      expect(within(navigation).getByRole('link', { name: item })).toBeInTheDocument()
    }
    const system = within(navigation).getByRole('button', { name: '系统管理' })
    expect(system).toHaveAttribute('aria-expanded', 'true')
    for (const item of ['权限管理', '系统配置', 'AI 接入']) {
      expect(within(navigation).getByRole('link', { name: item })).toBeInTheDocument()
    }
  })

  it('系统管理二级菜单可折叠，并在进入子路由时自动展开', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 1, username: 'admin', role: 'admin', pages: [] }
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 20 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    )
    const router = createPolicyRouter(pinia, createMemoryHistory())
    await router.push('/policies')
    await router.isReady()

    render(App, { global: { plugins: [pinia, router] } })

    const navigation = screen.getByRole('navigation', { name: '主导航' })
    const system = within(navigation).getByRole('button', { name: '系统管理' })
    expect(system).toHaveAttribute('aria-expanded', 'true')

    await fireEvent.click(system)
    expect(system).toHaveAttribute('aria-expanded', 'false')
    expect(within(navigation).queryByRole('link', { name: '权限管理' })).not.toBeInTheDocument()

    await router.push('/users')
    await waitFor(() => expect(system).toHaveAttribute('aria-expanded', 'true'))
    expect(within(navigation).getByRole('link', { name: '权限管理' })).toBeInTheDocument()
    expect(router.currentRoute.value.path).toBe('/users')
  })

  it('移动导航可通过按钮、Escape、遮罩和导航跳转关闭', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 1, username: 'admin', role: 'admin', pages: [] }
    const router = createPolicyRouter(pinia, createMemoryHistory())
    await router.push('/policies')
    await router.isReady()

    render(App, { global: { plugins: [pinia, router] } })

    let toggle = screen.getByRole('button', { name: '打开导航菜单' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')

    await fireEvent.click(toggle)
    toggle = screen.getByRole('button', { name: '关闭导航菜单' })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByTestId('navigation-backdrop')).toBeInTheDocument()

    await fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.getByRole('button', { name: '打开导航菜单' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )

    await fireEvent.click(screen.getByRole('button', { name: '打开导航菜单' }))
    await fireEvent.click(screen.getByTestId('navigation-backdrop'))
    expect(screen.getByRole('button', { name: '打开导航菜单' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )

    await fireEvent.click(screen.getByRole('button', { name: '打开导航菜单' }))
    await fireEvent.click(within(screen.getByRole('navigation', { name: '主导航' })).getByText('任务中心'))
    await waitFor(() => expect(router.currentRoute.value.path).toBe('/tasks'))
    expect(screen.getByRole('button', { name: '打开导航菜单' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
  })

  it('直接访问未授权路由时跳到首个授权页', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 2, username: 'reader', role: 'user', pages: ['policies'] }
    const router = createPolicyRouter(pinia, createMemoryHistory())

    await router.push('/users')
    await router.isReady()

    expect(router.currentRoute.value.path).toBe('/policies')
  })

  it('没有政策权限时无法直接访问政策图谱', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 2, username: 'reader', role: 'user', pages: ['tasks'] }
    const router = createPolicyRouter(pinia, createMemoryHistory())

    await router.push('/graph')
    await router.isReady()

    expect(router.currentRoute.value.path).toBe('/tasks')
  })

  it('已登录访问登录页时跳到首个授权页', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 2, username: 'reader', role: 'user', pages: ['tasks'] }
    const router = createPolicyRouter(pinia, createMemoryHistory())

    await router.push('/login')
    await router.isReady()

    expect(router.currentRoute.value.path).toBe('/tasks')
  })

  it('没有页面权限的普通用户进入明确的无权限页且不循环', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 2, username: 'reader', role: 'user', pages: [] }
    const router = createPolicyRouter(pinia, createMemoryHistory())

    await router.push('/policies')
    await router.isReady()

    expect(router.currentRoute.value.path).toBe('/no-access')
  })

  it('退出按钮调用退出并回到登录页', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 1, username: 'admin', role: 'admin', pages: [] }
    vi.spyOn(auth, 'logout').mockImplementation(async () => auth.clear())
    const router = createPolicyRouter(pinia, createMemoryHistory())
    await router.push('/policies')
    await router.isReady()

    render(App, {
      global: {
        plugins: [pinia, router],
      },
    })
    await fireEvent.click(screen.getByRole('button', { name: '退出登录' }))

    await waitFor(() => expect(router.currentRoute.value.path).toBe('/login'))
  })

  it('冷启动直接访问登录页时恢复有效会话并跳到首个授权页', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            id: 2,
            username: 'reader',
            role: 'user',
            page_permissions: ['policies'],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ version: 'v0.45' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
    vi.stubGlobal('fetch', fetchMock)
    const router = createPolicyRouter(pinia, createMemoryHistory())

    await router.push('/login')
    await router.isReady()

    expect(router.currentRoute.value.path).toBe('/policies')
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('匿名冷启动停留登录页且后续导航不重复恢复或形成 401 循环', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: 'INVALID_SESSION',
            message: '登录状态已失效。',
            request_id: 'anonymous-request',
            details: {},
          },
        }),
        { status: 401, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)
    const router = createPolicyRouter(pinia, createMemoryHistory())

    await router.push('/login')
    await router.isReady()
    expect(router.currentRoute.value.path).toBe('/login')
    expect(fetchMock).toHaveBeenCalledOnce()

    await router.push('/settings')
    expect(router.currentRoute.value.path).toBe('/login')
    expect(fetchMock).toHaveBeenCalledOnce()
  })

  it.each([
    ['网络错误', () => Promise.reject(new TypeError('network unavailable'))],
    [
      '后端 5xx',
      () =>
        Promise.resolve(
          new Response(
            JSON.stringify({
              error: {
                code: 'INTERNAL_ERROR',
                message: '服务器内部错误。',
                request_id: 'logout-request',
                details: {},
              },
            }),
            { status: 500, headers: { 'Content-Type': 'application/json' } },
          ),
        ),
    ],
  ])('退出遇到%s仍清理本地身份并回到登录页', async (_label, responseFactory) => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 1, username: 'admin', role: 'admin', pages: [] }
    auth.csrfToken = 'logout-token'
    const fetchMock = vi.fn().mockImplementation((path: string) => {
      if (path.startsWith('/api/v1/policies')) {
        return Promise.resolve(
          new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 20 }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        )
      }
      return responseFactory()
    })
    vi.stubGlobal('fetch', fetchMock)
    const router = createPolicyRouter(pinia, createMemoryHistory())
    await router.push('/policies')
    await router.isReady()
    render(App, { global: { plugins: [pinia, router] } })

    await fireEvent.click(screen.getByRole('button', { name: '退出登录' }))

    await waitFor(() => expect(router.currentRoute.value.path).toBe('/login'))
    expect(auth.user).toBeNull()
    expect(auth.csrfToken).toBe('')
    expect(fetchMock.mock.calls.filter(([path]) => path === '/api/v1/auth/logout')).toHaveLength(1)
  })

  it('退出请求进行中禁用按钮并阻止重复提交', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.user = { id: 1, username: 'admin', role: 'admin', pages: [] }
    let resolveLogout!: (response: Response) => void
    const fetchMock = vi.fn().mockImplementation((path: string) => {
      if (path.startsWith('/api/v1/policies')) {
        return Promise.resolve(
          new Response(JSON.stringify({ items: [], total: 0, page: 1, page_size: 20 }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        )
      }
      return new Promise<Response>((resolve) => {
        resolveLogout = resolve
      })
    })
    vi.stubGlobal('fetch', fetchMock)
    const router = createPolicyRouter(pinia, createMemoryHistory())
    await router.push('/policies')
    await router.isReady()
    render(App, { global: { plugins: [pinia, router] } })
    const button = screen.getByRole('button', { name: '退出登录' })

    await fireEvent.click(button)
    expect(button).toBeDisabled()
    await fireEvent.click(button)
    expect(fetchMock.mock.calls.filter(([path]) => path === '/api/v1/auth/logout')).toHaveLength(1)

    resolveLogout(new Response(null, { status: 204 }))
    await waitFor(() => expect(router.currentRoute.value.path).toBe('/login'))
  })
})

import type { PageCode } from './stores/auth'

export interface PageNavigationItem {
  code: PageCode
  label: string
  path: string
}

export interface NavigationLeaf {
  code?: PageCode
  label: string
  path: string
}

export interface NavigationGroup {
  key: string
  label: string
  children: readonly NavigationLeaf[]
}

export type NavigationEntry = PageNavigationItem | NavigationGroup

/** 页面权限闭集对应的扁平菜单，用于权限勾选和默认落地页。 */
export const PAGE_NAVIGATION_ITEMS: readonly PageNavigationItem[] = [
  { code: 'policies', label: '政策数据库', path: '/policies' },
  { code: 'tasks', label: '任务中心', path: '/tasks' },
  { code: 'push', label: '推送管理', path: '/push' },
  { code: 'analysis', label: '政策分析', path: '/analysis' },
  { code: 'users', label: '权限管理', path: '/users' },
  { code: 'settings', label: '系统配置', path: '/settings' },
] as const

/** 侧栏菜单；系统管理下的二级菜单共用同一个页面权限闭集。 */
export const SIDEBAR_NAVIGATION: readonly NavigationEntry[] = [
  { code: 'policies', label: '政策图谱', path: '/graph' },
  { code: 'policies', label: '政策数据库', path: '/policies' },
  { code: 'analysis', label: '政策分析', path: '/analysis' },
  { code: 'analysis', label: '会议解读', path: '/interpretation' },
  { code: 'tasks', label: '任务中心', path: '/tasks' },
  {
    key: 'system',
    label: '系统管理',
    children: [
      { code: 'users', label: '权限管理', path: '/users' },
      { code: 'settings', label: '系统配置', path: '/settings' },
      { label: 'AI 接入', path: '/settings/ai-access' },
    ],
  },
] as const

export function isNavigationGroup(entry: NavigationEntry): entry is NavigationGroup {
  return 'children' in entry
}

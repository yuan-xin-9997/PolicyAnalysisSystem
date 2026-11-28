<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import {
  isNavigationGroup,
  SIDEBAR_NAVIGATION,
  type NavigationEntry,
  type NavigationGroup,
} from '../navigation'
import { useAuthStore } from '../stores/auth'

const CACHED_VIEWS = [
  'PolicyListView',
  'PolicyGraphView',
  'TaskListView',
  'RuleListView',
  'UsersView',
  'SettingsView',
  'AiAccessView',
]

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const visibleNavigation = computed<NavigationEntry[]>(() =>
  SIDEBAR_NAVIGATION.flatMap<NavigationEntry>((entry) => {
    if (!isNavigationGroup(entry)) {
      return auth.canAccess(entry.code) ? [entry] : []
    }
    const children = entry.children.filter((child) => !child.code || auth.canAccess(child.code))
    return children.length > 0 ? [{ ...entry, children }] : []
  }),
)
const openGroups = ref<Record<string, boolean>>(
  Object.fromEntries(
    SIDEBAR_NAVIGATION.filter(isNavigationGroup).map((group) => [group.key, true]),
  ),
)
const signingOut = ref(false)
const mobileNavigationOpen = ref(false)

function groupIsActive(group: NavigationGroup): boolean {
  return group.children.some(
    (child) => route.path === child.path || route.path.startsWith(`${child.path}/`),
  )
}

function isGroupOpen(group: NavigationGroup): boolean {
  return Boolean(openGroups.value[group.key])
}

function toggleGroup(group: NavigationGroup): void {
  openGroups.value[group.key] = !isGroupOpen(group)
}

watch(
  () => route.path,
  () => {
    for (const entry of SIDEBAR_NAVIGATION) {
      if (isNavigationGroup(entry) && groupIsActive(entry)) {
        openGroups.value[entry.key] = true
      }
    }
  },
  { immediate: true },
)

function closeMobileNavigation(): void {
  mobileNavigationOpen.value = false
}

function toggleMobileNavigation(): void {
  mobileNavigationOpen.value = !mobileNavigationOpen.value
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') closeMobileNavigation()
}

watch(
  () => route.fullPath,
  () => closeMobileNavigation(),
)

watch(mobileNavigationOpen, (open) => {
  document.body.classList.toggle('navigation-open', open)
})

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  document.body.classList.remove('navigation-open')
})

async function signOut(): Promise<void> {
  if (signingOut.value) return
  signingOut.value = true
  try {
    await auth.logout()
    await router.replace('/login')
  } finally {
    signingOut.value = false
  }
}
</script>

<template>
  <div class="app-shell">
    <header class="mobile-header">
      <div class="brand compact-brand">
        <span class="brand-mark" aria-hidden="true">策</span>
        <div>
          <strong>政策分析系统</strong>
          <small>POLICY DESK</small>
        </div>
      </div>
      <button
        class="menu-toggle"
        type="button"
        aria-controls="primary-sidebar"
        :aria-expanded="mobileNavigationOpen"
        :aria-label="mobileNavigationOpen ? '关闭导航菜单' : '打开导航菜单'"
        @click="toggleMobileNavigation"
      >
        <span aria-hidden="true"></span>
        <span aria-hidden="true"></span>
        <span aria-hidden="true"></span>
      </button>
    </header>

    <button
      v-if="mobileNavigationOpen"
      class="navigation-backdrop"
      type="button"
      aria-label="关闭导航遮罩"
      data-testid="navigation-backdrop"
      @click="closeMobileNavigation"
    ></button>

    <aside id="primary-sidebar" class="sidebar" :class="{ 'is-open': mobileNavigationOpen }">
      <div class="brand">
        <span class="brand-mark" aria-hidden="true">策</span>
        <div>
          <strong>政策分析系统</strong>
          <small>POLICY DESK</small>
        </div>
      </div>

      <nav class="main-nav" aria-label="主导航">
        <template v-for="entry in visibleNavigation" :key="isNavigationGroup(entry) ? entry.key : entry.path">
          <RouterLink
            v-if="!isNavigationGroup(entry)"
            :to="entry.path"
            @click="closeMobileNavigation"
          >
            <span class="nav-dot" aria-hidden="true"></span>
            <span>{{ entry.label }}</span>
          </RouterLink>
          <div v-else class="nav-group" :class="{ 'is-active': groupIsActive(entry) }">
            <button
              class="nav-group-toggle"
              type="button"
              :aria-expanded="isGroupOpen(entry) ? 'true' : 'false'"
              :aria-controls="`nav-group-${entry.key}`"
              @click="toggleGroup(entry)"
            >
              <span class="nav-dot" aria-hidden="true"></span>
              <span>{{ entry.label }}</span>
              <span class="nav-chevron" aria-hidden="true"></span>
            </button>
            <div v-show="isGroupOpen(entry)" :id="`nav-group-${entry.key}`" class="nav-submenu">
              <RouterLink
                v-for="child in entry.children"
                :key="child.path"
                :to="child.path"
                @click="closeMobileNavigation"
              >
                <span class="nav-dot" aria-hidden="true"></span>
                <span>{{ child.label }}</span>
              </RouterLink>
            </div>
          </div>
        </template>
      </nav>

      <div class="account-panel">
        <div class="account-copy">
          <span class="account-label">当前用户</span>
          <strong>{{ auth.user?.username }}</strong>
          <span class="version">{{ auth.version }}</span>
        </div>
        <button
          class="signout-button"
          type="button"
          aria-label="退出登录"
          :aria-busy="signingOut"
          :disabled="signingOut"
          @click="signOut"
        >
          {{ signingOut ? '退出中…' : '退出' }}
        </button>
      </div>
    </aside>

    <main class="workspace">
      <RouterView v-slot="{ Component }">
        <KeepAlive :include="CACHED_VIEWS">
          <component :is="Component" />
        </KeepAlive>
      </RouterView>
    </main>
  </div>
</template>

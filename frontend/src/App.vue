<template>
  <div v-if="$route.meta.public" class="min-h-screen">
    <router-view />
  </div>

  <div v-else class="flex min-h-screen bg-subtle">
    <!-- 侧边栏 -->
    <aside class="flex w-[212px] shrink-0 flex-col border-r border-border bg-sidebar">
      <div class="flex items-center gap-2.5 px-4 py-4">
        <div class="flex h-8 w-8 items-center justify-center rounded-md bg-primary text-primary-foreground">
          <Scale class="h-4.5 w-4.5" :stroke-width="2.2" />
        </div>
        <div class="leading-tight">
          <div class="text-[14px] font-semibold tracking-tight text-foreground">法智云</div>
          <div class="text-[11px] text-muted-foreground">法律知识智能问答</div>
        </div>
      </div>

      <nav class="flex-1 space-y-0.5 px-2 py-2">
        <router-link
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="nav-item"
          active-class="nav-item-active"
        >
          <component :is="item.icon" class="h-4 w-4 shrink-0" :stroke-width="1.9" />
          <span>{{ item.label }}</span>
        </router-link>
      </nav>

      <div class="border-t border-border p-2">
        <div class="mb-1.5 flex items-center gap-2 px-2 py-1.5">
          <div class="flex h-7 w-7 items-center justify-center rounded-full bg-muted text-[11px] font-semibold text-muted-foreground">
            {{ (auth.user?.display_name || auth.user?.username || '?').slice(0, 1) }}
          </div>
          <div class="min-w-0 leading-tight">
            <div class="truncate text-[12.5px] font-medium text-foreground">
              {{ auth.user?.display_name || auth.user?.username }}
            </div>
            <div class="text-[11px] text-muted-foreground">{{ roleLabel }}</div>
          </div>
        </div>
        <PasswordDialog />
        <button class="nav-item w-full" @click="logout">
          <LogOut class="h-4 w-4 shrink-0" :stroke-width="1.9" />
          <span>退出登录</span>
        </button>
      </div>
    </aside>

    <!-- 主区域 -->
    <div class="flex min-w-0 flex-1 flex-col">
      <header class="flex h-14 shrink-0 items-center justify-between border-b border-border bg-card px-6">
        <h1 class="page-title">{{ pageTitle }}</h1>
        <div class="flex items-center gap-2">
          <span class="badge badge-neutral">
            <span class="h-1.5 w-1.5 rounded-full bg-success" />
            服务运行中
          </span>
        </div>
      </header>
      <main class="min-h-0 flex-1 overflow-y-auto p-6">
        <router-view />
      </main>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Activity, Blocks, Cpu, FileUp, Library, LogOut, MessagesSquare, Scale, Users } from 'lucide-vue-next'
import { auth } from './store'
import PasswordDialog from './views/PasswordDialog.vue'

const route = useRoute()
const router = useRouter()

const isAdmin = computed(() => auth.user?.role === 'sys_admin')

const navItems = computed(() => {
  const base = [
    { to: '/chat', label: '智能问答', icon: MessagesSquare },
    { to: '/kb', label: '知识库管理', icon: Library },
    { to: '/chunks', label: '知识块编辑', icon: Blocks },
    { to: '/documents', label: '文档导入', icon: FileUp },
  ]
  if (isAdmin.value) {
    base.push({ to: '/users', label: '用户管理', icon: Users })
    base.push({ to: '/models', label: '模型配置', icon: Cpu })
    base.push({ to: '/dashboard', label: '运行看板', icon: Activity })
  }
  return base
})

const TITLES = {
  '/chat': '智能问答',
  '/kb': '知识库管理',
  '/chunks': '知识块编辑',
  '/documents': '文档导入',
  '/users': '用户管理',
  '/models': '模型配置',
  '/dashboard': '运行看板',
}
const pageTitle = computed(() => TITLES[route.path] || '法智云')

const roleLabel = computed(
  () =>
    ({ user: '普通用户', sys_admin: '系统管理员' })[
      auth.user?.role
    ] || '',
)

function logout() {
  auth.clear()
  router.push('/login')
}
</script>

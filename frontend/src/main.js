import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import './assets/style.css'
import { auth } from './store'

import Login from './views/Login.vue'
import KnowledgeBases from './views/KnowledgeBases.vue'
import Documents from './views/Documents.vue'
import Chunks from './views/Chunks.vue'
import Chat from './views/Chat.vue'
import ModelConfigs from './views/ModelConfigs.vue'
import Dashboard from './views/Dashboard.vue'

const routes = [
  { path: '/register', component: Login, meta: { public: true } },
  { path: '/login', component: Login, meta: { public: true } },
  { path: '/', redirect: '/chat' },
  { path: '/chat', component: Chat },
  { path: '/kb', component: KnowledgeBases },
  { path: '/chunks', component: Chunks },
  { path: '/documents', component: Documents },
  { path: '/users', component: () => import('./views/Users.vue'), meta: { admin: true } },
  { path: '/models', component: ModelConfigs, meta: { admin: true } },
  { path: '/dashboard', component: Dashboard, meta: { admin: true } },
]

const router = createRouter({ history: createWebHistory(), routes })

router.beforeEach((to) => {
  if (to.meta.public) return true
  if (!auth.token) return { path: '/login' }
  if (to.meta.admin && !['sys_admin'].includes(auth.user?.role)) return { path: '/chat' }
  return true
})

createApp(App).use(router).mount('#app')

<template>
  <div class="flex min-h-screen items-center justify-center bg-subtle px-4">
    <div class="w-full max-w-[380px]">
      <div class="mb-6 flex flex-col items-center gap-2.5">
        <div class="flex h-11 w-11 items-center justify-center rounded-xl bg-primary text-primary-foreground">
          <Scale class="h-6 w-6" :stroke-width="2.1" />
        </div>
        <div class="text-center">
          <h1 class="text-[19px] font-semibold tracking-tight text-foreground">法智云</h1>
          <p class="mt-0.5 text-[12.5px] text-muted-foreground">法律知识智能问答系统</p>
        </div>
      </div>

      <form class="card card-pad" @submit.prevent="submit">
        <div class="mb-4">
          <label class="label" for="u">用户名</label>
          <input id="u" v-model="username" class="input" autocomplete="username" placeholder="请输入用户名" />
        </div>
        <div class="mb-5">
          <label class="label" for="p">密码</label>
          <input
            id="p"
            v-model="password"
            type="password"
            class="input"
            autocomplete="current-password"
            placeholder="请输入密码"
          />
        </div>

        <div
          v-if="error"
          class="mb-4 flex items-start gap-2 rounded-md border border-destructive/20 bg-destructive-soft px-3 py-2 text-[12.5px] text-destructive"
        >
          <AlertCircle class="mt-px h-4 w-4 shrink-0" />
          <span>{{ error }}</span>
        </div>

        <button type="submit" class="btn btn-primary h-9 w-full" :disabled="loading">
          <Loader2 v-if="loading" class="h-4 w-4 animate-spin" />
          {{ loading ? '登录中…' : '登录' }}
        </button>
      </form>

      <p class="mt-4 text-center text-[12px] text-muted-foreground">
        默认管理员：admin / admin123（首次启动自动创建）
      </p>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { AlertCircle, Loader2, Scale } from 'lucide-vue-next'
import { api, auth } from '../store'

const router = useRouter()
const username = ref('admin')
const password = ref('admin123')
const loading = ref(false)
const error = ref('')

async function submit() {
  if (!username.value || !password.value) {
    error.value = '请输入用户名与密码'
    return
  }
  loading.value = true
  error.value = ''
  try {
    const data = await api.login(username.value, password.value)
    auth.setSession(data.access_token, data.user)
    router.push('/chat')
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

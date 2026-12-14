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
        <div class="mb-5 grid grid-cols-2 gap-1 rounded-lg bg-muted p-1">
          <RouterLink v-for="item in [{ path: '/login', text: '账号登录' }, { path: '/register', text: '注册账号' }]"
            :key="item.path" :to="item.path" class="rounded-md py-2 text-center text-sm font-medium"
            :class="$route.path === item.path ? 'bg-card text-primary shadow-sm' : 'text-muted-foreground'">
            {{ item.text }}
          </RouterLink>
        </div>
        <div class="mb-4">
          <label class="label" for="u">用户名</label>
          <input id="u" v-model.trim="username" required class="input" autocomplete="username"  :placeholder="registering ? '3～32 位字母、数字、点、下划线或短横线' : '请输入用户名'" />
        </div>
        <div v-if="registering" class="mb-4">
          <label class="label" for="nick">昵称（可选）</label>
          <input id="nick" v-model.trim="nickname" class="input" maxlength="64" placeholder="留空使用用户名" />
        </div>
        <div class="mb-5">
          <label class="label" for="p">密码</label>
          <input
            id="p"
            v-model="password"
            type="password"
            class="input"
            :autocomplete="registering ? 'new-password' : 'current-password'" required
            :placeholder="registering ? '至少 8 个字符' : '请输入密码'"
          />
        </div>

        <div v-if="registering" class="mb-4">
          <label class="label" for="confirm">确认密码</label>
          <input id="confirm" v-model="repeat" required type="password" autocomplete="new-password" class="input" placeholder="请再次输入密码" />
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
          {{ loading ? '正在处理…' : registering ? '注册并登录' : '登录' }}
        </button>
      </form>

      <p class="mt-4 text-center text-[12px] text-muted-foreground">
        {{ registering ? '注册后为普通用户，可使用共享知识库和个人记忆。' : '普通用户和管理员使用同一登录入口。' }}
      </p>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertCircle, Loader2, Scale } from 'lucide-vue-next'
import { api, auth } from '../store'

const router = useRouter()
const route = useRoute()
const registering = computed(() => route.path === '/register')
const username = ref('')
const nickname = ref('')
const password = ref('')
const repeat = ref('')
watch(registering, () => {
  error.value = ''
  password.value = repeat.value = ''
})
const loading = ref(false)
const error = ref('')

async function submit() {
  if (!username.value || !password.value) {
    error.value = '请输入用户名与密码'
    return
  }
  if (registering.value && repeat.value !== password.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  loading.value = true
  error.value = ''
  try {
    const data = registering.value
      ? await api.register({ username: username.value, password: password.value, display_name: nickname.value })
      : await api.login(username.value, password.value)
    auth.setSession(data.access_token, data.user)
    router.push('/chat')
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

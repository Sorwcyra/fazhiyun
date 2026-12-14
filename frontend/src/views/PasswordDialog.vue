<template>
  <button class="nav-item w-full" @click="show"><KeyRound class="h-4 w-4" /> 修改密码</button>
  <dialog ref="modal" class="m-auto w-[380px] max-w-[94vw] rounded-xl bg-card p-6 text-foreground shadow-xl backdrop:bg-black/30"
    @cancel.prevent="close" aria-labelledby="change-title">
    <form class="space-y-4" @submit.prevent="submit">
      <h3 id="change-title" class="text-base font-semibold">修改密码</h3>
      <template v-if="!done">
        <input type="hidden" :value="auth.user?.username" autocomplete="username" />
        <label class="block text-sm">当前密码<input v-model="current" type="password" class="input mt-1" required autocomplete="current-password" /></label>
        <label class="block text-sm">新密码<input v-model="next" type="password" class="input mt-1" placeholder="至少 8 个字符" required minlength="8" autocomplete="new-password" /></label>
        <label class="block text-sm">确认新密码<input v-model="repeat" type="password" class="input mt-1" required autocomplete="new-password" /></label>
        <p v-if="error" role="alert" class="text-sm text-destructive">{{ error }}</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn btn-outline" :disabled="busy" @click="close">取消</button>
          <button class="btn btn-primary" :disabled="busy">{{ busy ? '保存中…' : '确认修改' }}</button>
        </div>
      </template>
      <template v-else>
        <p role="status" class="text-sm">密码已更新，其他设备需重新登录。</p>
        <button type="button" class="btn btn-primary w-full" @click="close">完成</button>
      </template>
    </form>
  </dialog>
</template>

<script setup>
import { ref } from 'vue'
import { KeyRound } from 'lucide-vue-next'
import { api, auth } from '../store'

const modal = ref(null), current = ref(''), next = ref(''), repeat = ref('')
const busy = ref(false), done = ref(false), error = ref('')
function show() {
  done.value = false
  modal.value.showModal()
}
function close() {
  if (busy.value) return
  current.value = next.value = repeat.value = error.value = ''
  modal.value.close()
}
async function submit() {
  if (busy.value || done.value) return
  if (next.value !== repeat.value) {
    error.value = '两次输入的新密码不一致'
    return
  }
  busy.value = true
  try {
    const data = await api.changePassword({ current_password: current.value, new_password: next.value })
    auth.setSession(data.access_token, data.user)
    current.value = next.value = repeat.value = error.value = ''
    done.value = true
  } catch (e) { error.value = e.message }
  finally { busy.value = false }
}
</script>

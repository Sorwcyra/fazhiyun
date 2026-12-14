<template>
  <div class="mx-auto max-w-5xl space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h2 class="text-lg font-semibold">用户管理</h2>
        <p class="mt-1 text-xs text-muted-foreground">管理登录权限和账号状态。个人记忆和对话仅本人可见。</p>
      </div>
      <button class="btn btn-primary" @click="open('add')"><UserPlus class="h-4 w-4" /> 新建用户</button>
    </div>
    <p v-if="notice" role="status" class="rounded-md bg-primary-soft p-3 text-sm text-primary">{{ notice }}</p>
    <p v-if="error && !mode" role="alert" class="text-sm text-destructive">{{ error }}</p>
    <section class="card overflow-hidden">
      <form class="card-head flex-wrap gap-2" @submit.prevent="search">
        <div class="flex max-w-full items-center gap-2">
          <input class="input" v-model.trim="query" maxlength="64" aria-label="搜索用户" placeholder="搜索用户名或昵称" />
          <button class="btn btn-outline" :disabled="busy">搜索</button>
          <button class="btn btn-ghost" type="button" @click="query = ''; search()">重置</button>
        </div>
        <span class="text-xs text-muted-foreground">共 {{ total }} 个账号</span>
      </form>
      <div class="overflow-x-auto">
        <table class="table whitespace-nowrap">
          <thead><tr><th>用户名</th><th>昵称</th><th>角色</th><th>状态</th><th class="text-right">操作</th></tr></thead>
          <tbody>
            <tr v-for="item in items" :key="item.id">
              <td class="font-medium">{{ item.username }}</td>
              <td class="max-w-48 truncate" :title="item.display_name">{{ item.display_name }}</td>
              <td>{{ item.role === 'sys_admin' ? '系统管理员' : '普通用户' }}</td>
              <td><span class="badge" :class="item.status === 'active' ? 'badge-success' : 'badge-danger'">{{ item.status === 'active' ? '正常' : '已停用' }}</span></td>
              <td class="text-right">
                <span v-if="item.id === auth.user?.id" class="text-xs text-muted-foreground">当前账号</span>
                <template v-else>
                  <button class="btn btn-ghost btn-sm" @click="open('edit', item)">编辑</button>
                  <button class="btn btn-ghost btn-sm" @click="open('reset', item)">重置密码</button>
                  <button class="btn btn-ghost btn-sm" :class="item.status === 'active' ? 'text-destructive' : 'text-primary'" :disabled="busy" @click="toggle(item)">
                    {{ item.status === 'active' ? '停用' : '启用' }}
                  </button>
                </template>
              </td>
            </tr>
            <tr v-if="!items.length"><td colspan="5" class="text-center text-muted-foreground">{{ busy ? '加载中…' : '没有匹配的用户' }}</td></tr>
          </tbody>
        </table>
      </div>
      <div v-if="total > 20" class="flex items-center justify-end gap-3 border-t border-border p-3 text-xs">
        <button class="btn btn-outline btn-sm" :disabled="busy || page === 1" @click="load(page - 1)">上一页</button>
        {{ page }} / {{ Math.ceil(total / 20) }}
        <button class="btn btn-outline btn-sm" :disabled="busy || page * 20 >= total" @click="load(page + 1)">下一页</button>
      </div>
    </section>

    <dialog ref="modal" class="m-auto w-[400px] max-w-[94vw] rounded-xl bg-card p-6 text-foreground shadow-xl backdrop:bg-black/30"
      @cancel.prevent="close" aria-labelledby="account-action">
      <form v-if="mode" class="space-y-4" @submit.prevent="save">
        <h3 id="account-action" class="text-base font-semibold">{{ { add: '新建用户', edit: '编辑用户', reset: '重置密码' }[mode] }}</h3>
        <label class="block text-sm">用户名
          <input v-model.trim="form.username" required class="input mt-1" :disabled="mode !== 'add'" autocomplete="off" placeholder="3～32 位字母、数字、点、下划线或短横线" />
        </label>
        <template v-if="mode !== 'reset'">
          <label class="block text-sm">昵称<input v-model.trim="form.display_name" class="input mt-1" maxlength="64" :required="mode === 'edit'" placeholder="默认使用用户名" /></label>
          <label class="block text-sm">角色<select v-model="form.role" class="input mt-1"><option value="user">普通用户</option><option value="sys_admin">系统管理员</option></select></label>
        </template>
        <template v-if="mode !== 'edit'">
          <label class="block text-sm">设置密码<input v-model="form.password" class="input mt-1" type="password" required minlength="8" autocomplete="new-password" placeholder="至少 8 个字符" /></label>
          <label class="block text-sm">确认密码<input v-model="repeat" class="input mt-1" type="password" required autocomplete="new-password" /></label>
          <p v-if="mode === 'reset'" class="text-xs text-muted-foreground">保存后对方需要使用新密码重新登录。</p>
        </template>
        <p v-if="error" role="alert" class="text-sm text-destructive">{{ error }}</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn btn-outline" :disabled="busy" @click="close">取消</button>
          <button class="btn btn-primary" :disabled="busy">{{ busy ? '保存中…' : '确认保存' }}</button>
        </div>
      </form>
    </dialog>
  </div>
</template>

<script setup>
import { nextTick, onMounted, ref } from 'vue'
import { UserPlus } from 'lucide-vue-next'
import { api, auth } from '../store'

const items = ref([]), total = ref(0), page = ref(1)
const busy = ref(false), query = ref(''), filter = ref('')
const modal = ref(null), mode = ref(''), form = ref({}), repeat = ref('')
const error = ref(''), notice = ref('')
let selected

async function load(n = 1) {
  busy.value = true
  error.value = ''
  try {
    const data = await api.users({ q: filter.value, page: n })
    items.value = data.items
    total.value = data.total
    page.value = n
  } catch (e) { error.value = e.message }
  finally { busy.value = false }
}

function search() {
  if (busy.value) return
  filter.value = query.value
  load()
}

async function open(action, item) {
  if (busy.value) return
  selected = item
  mode.value = action
  form.value = { username: item?.username || '', display_name: item?.display_name || '', role: item?.role || 'user', password: '' }
  repeat.value = error.value = notice.value = ''
  await nextTick()
  modal.value.showModal()
}

function close() {
  if (busy.value) return
  modal.value.close()
  mode.value = repeat.value = error.value = ''
  form.value = {}
}

async function save() {
  if (busy.value) return
  const { username, password, role, display_name } = form.value
  if (mode.value !== 'edit' && password !== repeat.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  if (mode.value !== 'reset' && role === 'sys_admin' && selected?.role !== role &&
      !window.confirm('授予系统管理员权限后，该账号可以管理用户、知识库和模型。确认授权？')) return
  busy.value = true
  try {
    if (mode.value === 'add') {
      await api.addUser({ username, password, role, display_name })
      query.value = filter.value = ''
      page.value = 1
    } else {
      await api.changeUser(selected.id, mode.value === 'edit' ? { display_name, role } : { password })
    }
    notice.value = username + ' 已保存'
  } catch (e) { error.value = e.message; return }
  finally { busy.value = false }
  close()
  await load(page.value)
}

async function toggle(item) {
  const active = item.status === 'active'
  const action = active ? '停用' : '启用'
  if (!window.confirm('确认' + action + '账号 ' + item.username + '？')) return
  busy.value = true
  notice.value = ''
  try {
    await api.changeUser(item.id, { status: active ? 'disabled' : 'active' })
    notice.value = item.username + ' 已' + action
    await load(page.value)
  } catch (e) { error.value = e.message }
  finally { busy.value = false }
}
onMounted(() => load())
</script>

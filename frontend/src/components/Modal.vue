<template>
  <Teleport to="body">
    <div v-if="modelValue" class="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div class="absolute inset-0 bg-foreground/40 backdrop-blur-[1px]" @click="close" />
      <div
        class="relative z-10 w-full overflow-hidden rounded-lg border border-border bg-card"
        :class="widthClass"
        style="box-shadow: var(--shadow-pop)"
      >
        <div class="flex items-center justify-between border-b border-border px-5 py-3.5">
          <div>
            <h3 class="text-[14px] font-semibold text-foreground">{{ title }}</h3>
            <p v-if="description" class="mt-0.5 text-[12px] text-muted-foreground">{{ description }}</p>
          </div>
          <button class="btn btn-ghost btn-icon" @click="close">
            <X class="h-4 w-4" />
          </button>
        </div>
        <div class="max-h-[70vh] overflow-y-auto px-5 py-4">
          <slot />
        </div>
        <div v-if="$slots.footer" class="flex items-center justify-end gap-2 border-t border-border bg-subtle px-5 py-3">
          <slot name="footer" />
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import { X } from 'lucide-vue-next'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  title: { type: String, default: '' },
  description: { type: String, default: '' },
  width: { type: String, default: 'md' },
})

const emit = defineEmits(['update:modelValue'])

const widthClass = {
  sm: 'max-w-sm',
  md: 'max-w-lg',
  lg: 'max-w-2xl',
  xl: 'max-w-4xl',
}[props.width] || 'max-w-lg'

function close() {
  emit('update:modelValue', false)
}
</script>

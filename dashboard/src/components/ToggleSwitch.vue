<script setup lang="ts">
defineProps<{
  modelValue: boolean
  label: string
  description?: string
  disabled?: boolean
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
}>()
</script>

<template>
  <button
    type="button"
    role="switch"
    :aria-checked="modelValue"
    :disabled="disabled"
    class="group flex w-full items-center justify-between gap-4 py-2.5 text-left transition-colors focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50"
    @click="emit('update:modelValue', !modelValue)"
  >
    <div class="min-w-0 space-y-0.5">
      <p class="text-sm font-medium text-foreground">{{ label }}</p>
      <p v-if="description" class="text-xs leading-relaxed text-muted-foreground">
        {{ description }}
      </p>
    </div>

    <span
      class="relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors"
      :class="modelValue ? 'bg-primary' : 'bg-muted-foreground/30 group-hover:bg-muted-foreground/40'"
    >
      <span
        class="pointer-events-none block h-3.5 w-3.5 rounded-full bg-background transition-transform"
        :class="modelValue ? 'translate-x-[18px]' : 'translate-x-[3px]'"
      />
    </span>
  </button>
</template>

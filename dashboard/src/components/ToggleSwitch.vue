<script setup lang="ts">
defineProps<{
  modelValue: boolean
  label: string
  description?: string
  disabled?: boolean
  compact?: boolean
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
    class="group flex w-full items-center justify-between gap-3 rounded-lg border text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:cursor-not-allowed disabled:opacity-55"
    :class="[
      compact ? 'px-3 py-2' : 'px-3.5 py-3',
      modelValue
        ? 'border-foreground/25 bg-accent/55'
        : 'border-border bg-background/60 hover:bg-accent/40',
    ]"
    @click="emit('update:modelValue', !modelValue)"
  >
    <div class="min-w-0 space-y-0.5">
      <p class="font-medium text-foreground" :class="compact ? 'text-xs' : 'text-sm'">
        {{ label }}
      </p>
      <p v-if="description" class="text-xs leading-relaxed text-muted-foreground">
        {{ description }}
      </p>
    </div>

    <span
      class="relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors"
      :class="
        modelValue
          ? 'border-primary bg-primary'
          : 'border-border bg-muted-foreground/25 group-hover:bg-muted-foreground/35'
      "
    >
      <span
        class="pointer-events-none block h-3.5 w-3.5 rounded-full bg-background shadow-sm transition-transform"
        :class="modelValue ? 'translate-x-[18px]' : 'translate-x-[2px]'"
      />
    </span>
  </button>
</template>

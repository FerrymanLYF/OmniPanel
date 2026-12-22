<script setup>
import FieldList from './FieldList.vue'

defineProps({
  block: { type: Object, required: true },
})
</script>

<template>
  <div class="status-block">
    <FieldList :fields="block.fields" :columns="1" />
  </div>
</template>

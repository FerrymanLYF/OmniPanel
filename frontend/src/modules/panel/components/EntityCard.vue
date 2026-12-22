<script setup>
import FieldList from './FieldList.vue'

defineProps({
  block: { type: Object, required: true },
})
</script>

<template>
  <div class="entity-card">
    <FieldList :fields="block.fields" :columns="2" />
  </div>
</template>

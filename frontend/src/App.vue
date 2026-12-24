<script setup lang="ts">
/**
 * 根组件：路由出口 + 全局轻提示容器。
 * 登录页 / 工作台布局由路由组件自行决定，这里不包裹额外壳层。
 */
import ToastHost from './components/ToastHost.vue'
</script>

<template>
  <router-view />
  <ToastHost />
</template>

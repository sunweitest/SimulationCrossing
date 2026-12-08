<template>
  <div id="app">
    <header v-if="authStore.isAuthenticated" class="app-header">
      <div class="container">
        <div class="header-content">
          <h2>🎮 AI穿越模拟</h2>
          <div class="user-info">
            <router-link to="/my-games" class="header-link">我的游戏</router-link>
            <span>{{ authStore.user?.email || authStore.user?.phone }}</span>
            <button @click="handleLogout" class="btn btn-secondary">退出</button>
          </div>
        </div>
      </div>
    </header>

    <main class="app-main">
      <router-view />
    </main>

    <SiteFooter v-if="showFooter" />
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { useGameStore } from '@/stores/game'
import { useRouter, useRoute } from 'vue-router'
import SiteFooter from '@/components/SiteFooter.vue'

const authStore = useAuthStore()
const gameStore = useGameStore()
const router = useRouter()
const route = useRoute()

// 游戏页是全屏沉浸式，不显示页脚
const showFooter = computed(() => route.name !== 'Game')

const handleLogout = () => {
  authStore.logout()
  gameStore.resetGame()
  router.push('/login')
}
</script>

<style scoped>
.app-header {
  background: var(--card-bg);
  border-bottom: 2px solid var(--border-color);
  padding: 1rem 0;
  box-shadow: var(--shadow-sm);
}

.header-content {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.header-content h2 {
  margin: 0;
  border: none;
  padding: 0;
}

.user-info {
  display: flex;
  align-items: center;
  gap: 1rem;
}

.header-link {
  color: var(--primary-color);
  text-decoration: none;
  font-weight: 500;
  padding: 0.25rem 0.75rem;
  border-radius: 6px;
  transition: all 0.2s;
}

.header-link:hover {
  background: var(--accent-color);
  color: white;
}

.app-main {
  min-height: calc(100vh - 100px);
}

@media (max-width: 560px) {
  .app-header { padding: .6rem 0; }
  .header-content { gap: .5rem; }
  .header-content h2 { font-size: 15px; white-space: nowrap; }
  .user-info { gap: .4rem; }
  .user-info > span { display: none; }
  .header-link { padding: .2rem .4rem; font-size: 13px; }
  .user-info .btn { padding: .3rem .55rem; font-size: 13px; }
}
</style>

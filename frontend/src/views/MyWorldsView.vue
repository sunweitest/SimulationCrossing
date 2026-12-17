<template>
  <div class="mw-page">
    <header class="mw-head">
      <div>
        <h1>🏗️ 我的世界</h1>
        <p class="mw-sub">
          你自建的世界只有你自己能看见，审核通过后就能开玩；最多 {{ limits.max_worlds }} 个，每天最多提交 {{ limits.max_reviews_per_day }} 次审核。
        </p>
      </div>
      <div class="mw-actions">
        <router-link to="/character-create" class="mw-btn ghost">← 返回大厅</router-link>
        <router-link v-if="worlds.length < limits.max_worlds" to="/my-worlds/new" class="mw-btn primary">＋ 创建世界</router-link>
      </div>
    </header>

    <p v-if="loading" class="mw-empty">加载中…</p>
    <p v-else-if="!worlds.length" class="mw-empty">
      还没有自建世界。点「创建世界」，写下你的世界观、时间节点和角色，审核通过后就能穿越进去。
    </p>

    <div class="mw-grid">
      <article v-for="w in worlds" :key="w.id" class="mw-card">
        <div class="mw-cover">{{ (w.name || '?').slice(0, 1) }}</div>
        <div class="mw-body">
          <div class="mw-title-row">
            <h3>{{ w.name }}</h3>
            <span class="mw-badge" :class="'st-' + w.status">{{ statusText(w.status) }}</span>
          </div>
          <p class="mw-tagline">{{ w.tagline || '（没有副标题）' }}</p>
          <p class="mw-meta">{{ w.timeline_count }} 个时间节点 · {{ w.character_count }} 个角色</p>
          <p v-if="w.status === 'rejected'" class="mw-review">未通过：{{ w.review_reason || '内容不符合规范' }}</p>
          <p v-else-if="w.status === 'pending_review'" class="mw-review">待审核：{{ w.review_reason || '等待审核' }}</p>
          <p v-else-if="w.status === 'takedown'" class="mw-review">已被管理员下架：{{ w.review_reason || '内容不符合规范' }}</p>
          <p v-else class="mw-review ok">已通过审核，可以开始游玩</p>

          <div class="mw-card-actions">
            <router-link v-if="w.status === 'approved'" :to="`/my-worlds/${w.id}/play`" class="mw-btn primary sm">开始游戏</router-link>
            <router-link :to="`/my-worlds/${w.id}/edit`" class="mw-btn sm">编辑</router-link>
            <button
              v-if="w.status === 'rejected' || w.status === 'pending_review'"
              class="mw-btn sm"
              :disabled="busyId === w.id"
              @click="recheck(w)"
            >重新审核</button>
            <button class="mw-btn danger sm" :disabled="busyId === w.id" @click="remove(w)">删除</button>
          </div>
        </div>
      </article>
    </div>

    <p v-if="message" class="mw-toast">{{ message }}</p>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { customWorldAPI } from '@/api'

const worlds = ref([])
const limits = ref({ max_worlds: 3, max_reviews_per_day: 5 })
const loading = ref(true)
const busyId = ref(null)
const message = ref('')

const statusText = (s) =>
  ({ approved: '可游玩', pending_review: '待审核', rejected: '未通过', takedown: '已下架' }[s] || s)

const load = async () => {
  loading.value = true
  try {
    const d = await customWorldAPI.list()
    worlds.value = d.worlds || []
    if (d.limits) limits.value = d.limits
  } catch (e) {
    message.value = e?.response?.data?.detail || '加载失败'
  } finally {
    loading.value = false
  }
}

const recheck = async (w) => {
  busyId.value = w.id
  message.value = '正在重新审核（使命生成 + 内容审核，可能要十几秒）…'
  try {
    const d = await customWorldAPI.recheck(w.id)
    message.value = d.message || '已重新审核'
    await load()
  } catch (e) {
    message.value = e?.response?.data?.detail || '重新审核失败'
  } finally {
    busyId.value = null
  }
}

const remove = async (w) => {
  if (!window.confirm(`确定删除「${w.name}」？已有存档还能继续，但世界设定不再注入剧情。`)) return
  busyId.value = w.id
  try {
    const d = await customWorldAPI.remove(w.id)
    message.value = d.message || '已删除'
    await load()
  } catch (e) {
    message.value = e?.response?.data?.detail || '删除失败'
  } finally {
    busyId.value = null
  }
}

onMounted(load)
</script>

<style scoped>
.mw-page {
  max-width: 1100px;
  margin: 0 auto;
  padding: 28px 18px 60px;
  color: #e8e6e3;
}
.mw-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 12px;
  align-items: flex-end;
  margin-bottom: 18px;
}
.mw-head h1 { margin: 0 0 6px; font-size: 1.5rem; }
.mw-sub { margin: 0; max-width: 620px; font-size: 0.85rem; line-height: 1.7; color: #a8a49e; }
.mw-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.mw-empty {
  padding: 40px 16px;
  text-align: center;
  font-size: 0.9rem;
  line-height: 1.8;
  color: #a8a49e;
  border: 1px dashed rgba(255, 255, 255, 0.14);
  border-radius: 14px;
}
.mw-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(330px, 1fr)); gap: 14px; }
.mw-card {
  display: flex;
  gap: 14px;
  padding: 14px;
  border-radius: 14px;
  border: 1px solid rgba(255, 255, 255, 0.09);
  background: rgba(255, 255, 255, 0.035);
}
.mw-cover {
  flex: 0 0 62px;
  height: 62px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1.6rem;
  font-weight: 700;
  color: #201a12;
  background: linear-gradient(160deg, #e6c98f, #a9793c);
}
.mw-body { flex: 1; min-width: 0; }
.mw-title-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.mw-title-row h3 { margin: 0; font-size: 1.02rem; color: #f5f2ec; }
.mw-badge {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 0.7rem;
  border: 1px solid rgba(255, 255, 255, 0.16);
  color: #a8a49e;
}
.mw-badge.st-approved { color: #8bd17c; border-color: rgba(139, 209, 124, 0.45); }
.mw-badge.st-rejected, .mw-badge.st-takedown { color: #ff8a80; border-color: rgba(255, 138, 128, 0.45); }
.mw-badge.st-pending_review { color: #ffd479; border-color: rgba(255, 212, 121, 0.45); }
.mw-tagline { margin: 6px 0 4px; font-size: 0.84rem; color: #cdc9c3; }
.mw-meta { margin: 0 0 8px; font-size: 0.76rem; color: #8f8b85; }
.mw-review { margin: 0 0 10px; font-size: 0.78rem; line-height: 1.6; color: #ff8a80; }
.mw-review.ok { color: #8bd17c; }
.mw-card-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.mw-btn {
  display: inline-block;
  padding: 7px 14px;
  border-radius: 9px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  background: transparent;
  color: #e8e6e3;
  font-size: 0.84rem;
  text-decoration: none;
  cursor: pointer;
}
.mw-btn.sm { padding: 5px 10px; font-size: 0.78rem; }
.mw-btn.primary {
  border-color: rgba(240, 192, 64, 0.55);
  background: rgba(240, 192, 64, 0.18);
  color: #ffd479;
}
.mw-btn.ghost { color: #a8a49e; }
.mw-btn.danger { color: #ff8a80; border-color: rgba(255, 138, 128, 0.35); }
.mw-btn:disabled { opacity: 0.55; cursor: default; }
.mw-toast {
  position: sticky;
  bottom: 16px;
  margin: 18px auto 0;
  max-width: 720px;
  padding: 10px 14px;
  border-radius: 10px;
  font-size: 0.84rem;
  line-height: 1.6;
  background: rgba(20, 20, 22, 0.92);
  border: 1px solid rgba(255, 255, 255, 0.14);
  color: #e8e6e3;
}
@media (max-width: 560px) {
  .mw-grid { grid-template-columns: 1fr; }
}
</style>

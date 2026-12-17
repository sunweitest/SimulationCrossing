<template>
  <div class="cw-page">
    <header class="cw-head">
      <div>
        <h1>🌍 社区分享</h1>
        <p class="cw-sub">其他玩家分享出来的世界：点开可以直接用他们的世界观开局，也欢迎留下你的评分和短评。</p>
      </div>
      <div class="cw-actions">
        <router-link to="/character-create" class="cw-btn ghost">← 返回大厅</router-link>
        <router-link :to="isLoggedIn ? '/my-worlds' : '/login'" class="cw-btn primary">＋ 分享我的世界</router-link>
      </div>
    </header>

    <div class="cw-tabs">
      <button :class="['cw-tab', { active: sort === 'new' }]" @click="sort = 'new'; load()">最新上架</button>
      <button :class="['cw-tab', { active: sort === 'hot' }]" @click="sort = 'hot'; load()">最多人玩</button>
      <span class="cw-total" v-if="!loading">共 {{ total }} 个世界</span>
    </div>

    <p v-if="loading" class="cw-empty">加载中…</p>
    <p v-else-if="!worlds.length" class="cw-empty">
      还没有人分享世界。<br />
      去「我的世界」建一个，点「分享到社区」，就能让其他人也来体验。
      <router-link to="/my-worlds" class="cw-link">去看看 →</router-link>
    </p>

    <div v-else class="cw-grid">
      <article v-for="w in worlds" :key="w.id" class="cw-card">
        <div class="cw-cover">{{ (w.name || '?').slice(0, 1) }}</div>
        <div class="cw-body">
          <div class="cw-title-row">
            <h3>{{ w.name }}</h3>
            <span class="cw-author">来自「{{ w.author }}」</span>
          </div>
          <p class="cw-tagline">{{ w.tagline || '（没有副标题）' }}</p>
          <p class="cw-excerpt">{{ w.excerpt }}</p>
          <p class="cw-meta">
            {{ w.timeline_count }} 个时间节点 · {{ w.character_count }} 个角色
            <template v-if="w.character_names && w.character_names.length">（{{ w.character_names.join('、') }}）</template>
            · 已玩 {{ w.play_count }} 次
          </p>
          <div class="cw-footer">
            <button class="cw-score" type="button" @click="openReviews(w)">
              <template v-if="w.avg != null"><strong>★ {{ Number(w.avg).toFixed(1) }}</strong><small>/10</small></template>
              <template v-else><span>暂无评分</span></template>
              <span class="cw-score-link">{{ w.review_count ? `查看评价（${w.review_count}）` : '写第一条评价' }}</span>
            </button>
            <button class="cw-btn primary sm" type="button" @click="play(w)">开始体验 →</button>
          </div>
        </div>
      </article>
    </div>

    <div v-if="hasMore" class="cw-more">
      <button class="cw-btn" :disabled="loadingMore" @click="loadMore">{{ loadingMore ? '加载中…' : '加载更多' }}</button>
    </div>

    <WorldReviews
      v-model="rv.open"
      world-type="community"
      :world-ref="rv.ref"
      :world-name="rv.name"
      @updated="onReviewed"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { communityAPI } from '@/api'
import { useAuthStore } from '@/stores/auth'
import WorldReviews from '@/components/WorldReviews.vue'

const router = useRouter()
const authStore = useAuthStore()
const isLoggedIn = computed(() => authStore.isAuthenticated)

const worlds = ref([])
const total = ref(0)
const loading = ref(true)
const loadingMore = ref(false)
const sort = ref('new')
const pageSize = 20
const rv = reactive({ open: false, ref: '', name: '', id: 0 })

const hasMore = computed(() => worlds.value.length < total.value)

const load = async () => {
  loading.value = true
  try {
    const d = await communityAPI.worlds({ sort: sort.value, limit: pageSize, offset: 0 })
    worlds.value = d.worlds || []
    total.value = d.total || 0
  } catch (e) {
    worlds.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

const loadMore = async () => {
  loadingMore.value = true
  try {
    const d = await communityAPI.worlds({ sort: sort.value, limit: pageSize, offset: worlds.value.length })
    worlds.value = worlds.value.concat(d.worlds || [])
    total.value = d.total || total.value
  } catch (e) {
    /* 忽略 */
  } finally {
    loadingMore.value = false
  }
}

const play = (w) => {
  if (!isLoggedIn.value) {
    router.push(`/login?redirect=${encodeURIComponent(`/community/worlds/${w.id}/play`)}`)
    return
  }
  router.push(`/community/worlds/${w.id}/play`)
}

const openReviews = (w) => {
  Object.assign(rv, { open: true, ref: String(w.id), name: w.name, id: w.id })
}

const onReviewed = (p) => {
  const w = worlds.value.find((x) => x.id === rv.id)
  if (w) {
    w.avg = p.avg
    w.review_count = p.count || 0
  }
}

onMounted(load)
</script>

<style scoped>
.cw-page { max-width: 1100px; margin: 0 auto; padding: 26px 16px 60px; color: #e8e6e3; }
.cw-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 12px; margin-bottom: 14px; }
.cw-head h1 { margin: 0 0 6px; font-size: 1.5rem; }
.cw-sub { margin: 0; max-width: 620px; font-size: 0.85rem; line-height: 1.7; color: #a8a49e; }
.cw-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.cw-tabs { display: flex; align-items: center; gap: 8px; margin-bottom: 14px; flex-wrap: wrap; }
.cw-tab {
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: transparent;
  color: #a8a49e;
  font-size: 0.8rem;
  cursor: pointer;
}
.cw-tab.active { border-color: rgba(240, 192, 64, 0.55); background: rgba(240, 192, 64, 0.14); color: #ffd479; }
.cw-total { font-size: 0.76rem; color: #8f8b85; margin-left: auto; }
.cw-empty {
  padding: 40px 16px;
  text-align: center;
  font-size: 0.88rem;
  line-height: 2;
  color: #a8a49e;
  border: 1px dashed rgba(255, 255, 255, 0.14);
  border-radius: 14px;
}
.cw-link { color: #ffd479; text-decoration: none; margin-left: 4px; }
.cw-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 14px; }
.cw-card {
  display: flex;
  gap: 14px;
  padding: 14px;
  border-radius: 14px;
  border: 1px solid rgba(255, 255, 255, 0.09);
  background: rgba(255, 255, 255, 0.035);
}
.cw-cover {
  flex: 0 0 62px;
  height: 62px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1.6rem;
  font-weight: 700;
  color: #201a12;
  background: linear-gradient(160deg, #a8d8e6, #4a7890);
}
.cw-body { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.cw-title-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cw-title-row h3 { margin: 0; font-size: 1rem; color: #f5f2ec; }
.cw-author { font-size: 0.72rem; color: #a8a49e; border: 1px solid rgba(255, 255, 255, 0.14); border-radius: 999px; padding: 1px 8px; }
.cw-tagline { margin: 6px 0 4px; font-size: 0.84rem; color: #cdc9c3; }
.cw-excerpt { margin: 0 0 6px; font-size: 0.78rem; line-height: 1.7; color: #9c9892; }
.cw-meta { margin: 0 0 10px; font-size: 0.74rem; color: #8f8b85; line-height: 1.6; }
.cw-footer { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-top: auto; flex-wrap: wrap; }
.cw-score {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 10px;
  border-radius: 9px;
  border: 1px solid rgba(240, 192, 64, 0.28);
  background: rgba(240, 192, 64, 0.07);
  color: #ffd479;
  font-size: 0.8rem;
  cursor: pointer;
}
.cw-score small { color: #a8946a; font-size: 0.68rem; }
.cw-score > span:first-child { color: #a8a49e; }
.cw-score-link { font-size: 0.72rem; color: #cdc9c3; margin-left: 4px; }
.cw-btn {
  display: inline-block;
  padding: 8px 14px;
  border-radius: 9px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  background: transparent;
  color: #e8e6e3;
  font-size: 0.84rem;
  text-decoration: none;
  cursor: pointer;
}
.cw-btn.sm { padding: 5px 12px; font-size: 0.78rem; }
.cw-btn.primary { border-color: rgba(240, 192, 64, 0.55); background: rgba(240, 192, 64, 0.2); color: #ffd479; }
.cw-btn.ghost { color: #a8a49e; }
.cw-btn:disabled { opacity: 0.55; cursor: default; }
.cw-more { text-align: center; margin-top: 18px; }
@media (max-width: 560px) {
  .cw-grid { grid-template-columns: 1fr; }
}
</style>

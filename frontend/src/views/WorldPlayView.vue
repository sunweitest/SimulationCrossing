<template>
  <div class="wp-page">
    <header class="wp-head">
      <router-link :to="isCommunity ? '/community' : '/my-worlds'" class="wp-back">
        {{ isCommunity ? '← 社区分享' : '← 我的世界' }}
      </router-link>
      <h1 v-if="world">{{ world.name }}</h1>
      <p v-if="world" class="wp-tagline">{{ world.tagline }}</p>
      <p v-if="world && isCommunity" class="wp-author">
        来自「{{ world.author }}」的世界 · 已被 {{ world.play_count }} 人玩过
      </p>
    </header>

    <p v-if="loading" class="wp-note">加载中…</p>
    <p v-else-if="!world" class="wp-note">世界不存在或已删除</p>
    <p v-else-if="world.status !== 'approved'" class="wp-note">这个世界还没通过审核，暂时不能开玩。</p>

    <template v-else>
      <section class="wp-section">
        <h2>世界观</h2>
        <p class="wp-worldview">{{ world.worldview }}</p>
      </section>

      <section class="wp-section">
        <h2>选择时间节点</h2>
        <div class="wp-options">
          <button
            v-for="tl in world.timelines"
            :key="tl.name"
            class="wp-option"
            :class="{ active: pickedTimeline === tl.name }"
            @click="pickedTimeline = tl.name"
          >
            <strong>{{ tl.name }}</strong>
            <span v-if="tl.desc">{{ tl.desc }}</span>
          </button>
        </div>
      </section>

      <section class="wp-section">
        <h2>选择你要扮演的角色</h2>
        <div class="wp-chars">
          <button
            v-for="c in world.characters"
            :key="c.name"
            class="wp-char"
            :class="{ active: pickedChar === c.name }"
            @click="pickedChar = c.name"
          >
            <span class="wp-initial">{{ c.name.slice(0, 1) }}</span>
            <span class="wp-char-body">
              <strong>{{ c.name }} <em>{{ c.gender }} · {{ c.age }}岁 · {{ c.rank }}</em></strong>
              <span class="wp-char-bg">{{ c.background }}</span>
              <span v-if="c.mission_title" class="wp-char-mission">使命预览：{{ c.mission_title }}</span>
            </span>
          </button>
        </div>
      </section>

      <p v-if="error" class="wp-alert">{{ error }}</p>

      <div class="wp-submit-row">
        <button class="wp-btn primary big" :disabled="starting || !pickedTimeline || !pickedChar" @click="start">
          {{ starting ? '正在进入世界…' : '开始穿越 →' }}
        </button>
        <button
          v-if="world && isCommunity"
          class="wp-btn"
          type="button"
          @click="rv.open = true"
        >★ {{ reviewAvg != null ? Number(reviewAvg).toFixed(1) : '暂无评分' }} · 查看评价（{{ reviewCount }}）</button>
        <span class="wp-hint">进入后可以随时在「我的游戏」继续；社区世界目前只开放娱乐模式。</span>
      </div>
    </template>

    <WorldReviews
      v-model="rv.open"
      world-type="community"
      :world-ref="String(id)"
      :world-name="world ? world.name : ''"
      @updated="onReviewed"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { customWorldAPI, communityAPI, gameAPI } from '@/api'
import WorldReviews from '@/components/WorldReviews.vue'

const route = useRoute()
const router = useRouter()
const id = computed(() => Number(route.params.id))
const isCommunity = computed(() => route.meta.communityPlay === true)

const rv = reactive({ open: false })
const reviewAvg = ref(null)
const reviewCount = ref(0)
const onReviewed = (p) => {
  reviewAvg.value = p.avg
  reviewCount.value = p.count || 0
}

const world = ref(null)
const loading = ref(true)
const starting = ref(false)
const error = ref('')
const pickedTimeline = ref('')
const pickedChar = ref('')

const pickedCharObj = computed(() => (world.value?.characters || []).find((c) => c.name === pickedChar.value) || null)

const start = async () => {
  if (!world.value || !pickedCharObj.value) return
  starting.value = true
  error.value = ''
  try {
    const c = pickedCharObj.value
    const d = await gameAPI.createSession({
      character: {
        novel: world.value.name,
        name: c.name,
        gender: c.gender,
        age: c.age,
        rank: c.rank,
        background: c.background,
        timeline: pickedTimeline.value,
        character_type: 'custom'
      },
      custom_world_id: world.value.id,
      mode: 'fun'
    })
    router.push(`/game/${d.id}`)
  } catch (e) {
    const detail = e?.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : detail?.message || '开局失败，请稍后再试'
  } finally {
    starting.value = false
  }
}

onMounted(async () => {
  try {
    if (isCommunity.value) {
      // 社区公开世界：不需要登录就能看详情，开局时才要登录
      const d = await communityAPI.worldDetail(id.value)
      world.value = { ...d, status: 'approved' }
      reviewAvg.value = d.avg
      reviewCount.value = d.review_count || 0
    } else {
      const d = await customWorldAPI.list()
      world.value = (d.worlds || []).find((w) => w.id === id.value) || null
    }
    if (world.value) {
      pickedTimeline.value = (world.value.timelines?.[0] || {}).name || ''
      pickedChar.value = (world.value.characters?.[0] || {}).name || ''
    }
  } catch (e) {
    const detail = e?.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : '加载失败'
    world.value = null
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.wp-page { max-width: 820px; margin: 0 auto; padding: 26px 16px 70px; color: #e8e6e3; }
.wp-back { display: inline-block; margin-bottom: 10px; font-size: 0.82rem; color: #a8a49e; text-decoration: none; }
.wp-head h1 { margin: 0 0 6px; font-size: 1.6rem; }
.wp-tagline { margin: 0 0 6px; font-size: 0.92rem; color: #cdc9c3; }
.wp-section { margin-top: 20px; }
.wp-section h2 { margin: 0 0 10px; font-size: 0.95rem; color: #f5f2ec; }
.wp-worldview { margin: 0; padding: 12px 14px; border-radius: 12px; background: rgba(255, 255, 255, 0.035); border: 1px solid rgba(255, 255, 255, 0.08); font-size: 0.88rem; line-height: 1.9; color: #cdc9c3; white-space: pre-wrap; }
.wp-options { display: flex; flex-wrap: wrap; gap: 8px; }
.wp-option { display: flex; flex-direction: column; gap: 4px; padding: 10px 14px; border-radius: 12px; border: 1px solid rgba(255, 255, 255, 0.14); background: rgba(255, 255, 255, 0.03); color: #e8e6e3; text-align: left; cursor: pointer; }
.wp-option span { font-size: 0.76rem; color: #a8a49e; }
.wp-option.active { border-color: rgba(240, 192, 64, 0.6); background: rgba(240, 192, 64, 0.12); }
.wp-chars { display: flex; flex-direction: column; gap: 10px; }
.wp-char { display: flex; gap: 12px; align-items: flex-start; padding: 12px; border-radius: 12px; border: 1px solid rgba(255, 255, 255, 0.12); background: rgba(255, 255, 255, 0.03); color: #e8e6e3; text-align: left; cursor: pointer; }
.wp-char.active { border-color: rgba(240, 192, 64, 0.6); background: rgba(240, 192, 64, 0.1); }
.wp-initial { flex: 0 0 40px; height: 40px; border-radius: 10px; display: flex; align-items: center; justify-content: center; font-weight: 700; color: #201a12; background: linear-gradient(160deg, #e6c98f, #a9793c); }
.wp-char-body { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.wp-char-body strong { font-size: 0.92rem; }
.wp-char-body em { font-style: normal; font-size: 0.76rem; color: #a8a49e; margin-left: 4px; }
.wp-char-bg { font-size: 0.82rem; line-height: 1.7; color: #cdc9c3; }
.wp-char-mission { font-size: 0.76rem; color: #ffd479; }
.wp-submit-row { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin-top: 22px; }
.wp-btn { padding: 10px 20px; border-radius: 10px; border: 1px solid rgba(255, 255, 255, 0.18); background: transparent; color: #e8e6e3; font-size: 0.92rem; cursor: pointer; }
.wp-btn.primary { border-color: rgba(240, 192, 64, 0.6); background: rgba(240, 192, 64, 0.22); color: #ffd479; }
.wp-btn:disabled { opacity: 0.55; cursor: default; }
.wp-hint { font-size: 0.78rem; color: #8f8b85; line-height: 1.6; }
.wp-alert { margin-top: 14px; padding: 10px 14px; border-radius: 10px; border: 1px solid rgba(255, 138, 128, 0.45); color: #ffb4ad; font-size: 0.85rem; }
.wp-note { padding: 30px 0; text-align: center; color: #a8a49e; font-size: 0.88rem; }
.wp-author { margin: 0 0 4px; font-size: 0.8rem; color: #a8a49e; }
</style>

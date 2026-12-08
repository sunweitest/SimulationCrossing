<template>
  <div class="share-page">
    <header class="sp-bar">
      <RouterLink to="/" class="sp-brand">穿越模拟</RouterLink>
    </header>

    <main v-if="state === 'loading'" class="sp-state">正在打开战报…</main>

    <main v-else-if="state === 'missing'" class="sp-state">
      <h1>这份战报不存在</h1>
      <p>可能已被作者撤销，或链接不完整。</p>
      <RouterLink to="/character-create" class="sp-cta">去挑一个世界</RouterLink>
    </main>

    <main v-else class="sp-main">
      <article class="sp-card">
        <div class="sp-bg" :style="bgStyle"></div>
        <div class="sp-inner">
          <p class="sp-kicker">{{ endingLabel }}</p>
          <h1>{{ snap.title }}</h1>
          <p class="sp-meta">
            {{ snap.world }} · {{ snap.timeline }}
            <template v-if="snap.character_name"> · {{ snap.character_name }}</template>
          </p>
          <p class="sp-text">{{ snap.ending_text }}</p>
          <ul v-if="snap.achievements && snap.achievements.length" class="sp-ach">
            <li v-for="a in snap.achievements" :key="a">{{ a }}</li>
          </ul>
          <div class="sp-stats">
            <span>{{ snap.turns }} 回合</span>
            <span>{{ snap.points }} 分</span>
            <span v-if="snap.mode === 'pro'">专业模式</span>
          </div>
          <p class="sp-disc">{{ snap.disclaimer }}</p>
        </div>
      </article>

      <aside class="sp-side">
        <h2>同样一局，你来走一遍</h2>
        <p>同一个世界、同一段时间；剧情会按你的选择重新生成。</p>
        <RouterLink class="sp-cta" :to="challengeLink">挑战同一开局</RouterLink>
        <RouterLink to="/character-create" class="sp-link">换个世界</RouterLink>
        <p class="sp-note">打开链接即可查看；作者可随时撤销这份战报。</p>
      </aside>
    </main>

    <footer class="sp-foot">
      AI 生成剧情 ·
      <RouterLink to="/">穿越模拟</RouterLink>
    </footer>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { shareAPI } from '@/api'
import { bgLayers } from '@/utils/worldArt'

const route = useRoute()
const state = ref('loading')
const snap = ref({})
const challenge = ref({})

const bgStyle = computed(() => ({ backgroundImage: bgLayers(snap.value.world || '三国演义') }))
const endingLabel = computed(() => (snap.value.ending_type === 'dead' ? '— 终局 —' : '— 战报 —'))
const challengeLink = computed(() => {
  const params = new URLSearchParams()
  if (challenge.value.novel) params.set('novel', challenge.value.novel)
  if (challenge.value.timeline) params.set('timeline', challenge.value.timeline)
  const qs = params.toString()
  return qs ? `/character-create?${qs}` : '/character-create'
})

onMounted(async () => {
  try {
    const data = await shareAPI.get(route.params.token)
    snap.value = data.snapshot || {}
    challenge.value = data.challenge_config || {}
    state.value = 'ready'
    if (snap.value.title) document.title = `${snap.value.title} · 穿越模拟`
  } catch {
    state.value = 'missing'
  }
})
</script>

<style scoped>
.share-page { min-height: 100vh; background: #0b0908; color: #f4ece0; display: flex; flex-direction: column; }
.sp-bar { display: flex; justify-content: space-between; padding: 18px 24px; }
.sp-brand { color: #c79856; text-decoration: none; letter-spacing: 0.18em; font-size: 13px; }
.sp-state { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; color: #b9a898; }
.sp-state h1 { font-size: 22px; margin: 0; color: #f4ece0; }
.sp-main {
  flex: 1; width: min(1040px, 100%); margin: 0 auto; padding: 8px 20px 40px;
  display: grid; grid-template-columns: minmax(0, 420px) 1fr; gap: 32px; align-items: start;
}
@media (max-width: 820px) { .sp-main { grid-template-columns: 1fr; } }
.sp-card { position: relative; border-radius: 16px; overflow: hidden; border: 1px solid rgba(199, 152, 86, 0.35); aspect-ratio: 1080 / 1350; }
.sp-bg { position: absolute; inset: 0; background-size: cover; background-position: center; filter: brightness(0.5); }
.sp-inner { position: relative; height: 100%; padding: 26px; display: flex; flex-direction: column; gap: 10px; }
.sp-kicker { color: #c79856; letter-spacing: 0.24em; font-size: 12px; margin: 0; }
.sp-inner h1 { font-size: 26px; line-height: 1.35; margin: 0; }
.sp-meta { color: #b9a898; font-size: 13px; margin: 0; }
.sp-text { color: #e8ddcf; font-size: 14px; line-height: 1.75; margin: 6px 0 0; }
.sp-ach { margin: 8px 0 0; padding-left: 18px; color: #c79856; font-size: 13px; }
.sp-stats { margin-top: auto; display: flex; gap: 14px; color: #c79856; font-size: 13px; }
.sp-disc { margin: 0; color: #8c7d70; font-size: 11px; }
.sp-side { padding-top: 12px; }
.sp-side h2 { font-size: 22px; margin: 0 0 10px; }
.sp-side p { color: #b9a898; font-size: 14px; line-height: 1.7; }
.sp-cta {
  display: inline-block; margin: 14px 0 10px; background: #c79856; color: #17120c;
  padding: 12px 22px; border-radius: 10px; text-decoration: none; font-weight: 600; font-size: 14px;
}
.sp-link { display: block; color: #b9a898; font-size: 13px; margin-bottom: 18px; }
.sp-note { font-size: 12px !important; color: #7d6f64 !important; }
.sp-foot { text-align: center; padding: 18px; color: #6f6259; font-size: 12px; }
.sp-foot a { color: #8c7d70; }
</style>

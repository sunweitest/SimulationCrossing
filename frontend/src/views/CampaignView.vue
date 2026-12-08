<template>
  <div class="camp-page">
    <div class="camp-bg"></div>

    <div class="camp-head">
      <router-link to="/" class="camp-back">← 返回</router-link>
      <div>
        <h1>🏛️ 战役：历史现场</h1>
        <p>选一个人物，走进那场改变历史的局。史料为骨架，你的选择改写成败。</p>
      </div>
    </div>

    <div v-if="loading" class="camp-empty">加载中…</div>
    <div v-else-if="error" class="camp-empty">{{ error }}</div>

    <div v-else class="camp-list">
      <section v-for="pack in packs" :key="pack.id" class="camp-card">
        <div v-if="pack.cover" class="camp-cover" :style="{ backgroundImage: `url(/images/campaigns/${pack.cover}.webp)` }">
          <span class="camp-cover-shade"></span>
        </div>
        <div class="camp-card-head">
          <h2>{{ pack.title }}</h2>
          <span class="camp-tag">{{ pack.world }} · {{ pack.timeline }}</span>
        </div>
        <p class="camp-summary">{{ pack.summary }}</p>
        <p class="camp-meta">{{ pack.beat_count }} 幕 · 预计 {{ pack.estimated_turns || '12 回合' }} · 全程专业模式</p>

        <div class="camp-roles">
          <button
            v-for="role in pack.roles"
            :key="role.id"
            class="role-chip"
            :class="{ picked: picked[pack.id] === role.id }"
            @click="pick(pack.id, role.id)"
          >
            <strong>{{ role.name }}</strong>
            <span>{{ role.rank }}</span>
          </button>
        </div>

        <p v-if="picked[pack.id]" class="role-brief">
          {{ roleById(pack, picked[pack.id])?.background }}
        </p>

        <div class="camp-foot">
          <p class="camp-warn">{{ pack.warning }}</p>
          <button class="camp-start" :disabled="!picked[pack.id] || starting" @click="start(pack)">
            {{ starting ? '正在入席…' : picked[pack.id] ? '以该身份入场' : '先选一个人物' }}
          </button>
        </div>
      </section>
    </div>

    <p v-if="errTip" class="camp-toast">{{ errTip }}</p>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { gameAPI } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { useGameStore } from '@/stores/game'

const router = useRouter()
const auth = useAuthStore()
const game = useGameStore()

const packs = ref([])
const loading = ref(true)
const error = ref('')
const errTip = ref('')
const starting = ref(false)
const picked = reactive({})

const pick = (packId, roleId) => { picked[packId] = roleId }
const roleById = (pack, id) => pack.roles.find(r => r.id === id)

const start = async (pack) => {
  if (!auth.isAuthenticated) {
    router.push({ path: '/login', query: { redirect: '/campaigns' } })
    return
  }
  const roleId = picked[pack.id]
  if (!roleId) return
  const role = roleById(pack, roleId)
  starting.value = true
  errTip.value = ''
  try {
    const session = await gameAPI.createSession({
      campaign_id: pack.id,
      player_role_id: roleId,
      character: {
        novel: pack.world,
        timeline: pack.timeline,
        name: role.name,
        rank: role.rank,
        gender: '男',
        age: 30,
        background: role.background,
        character_type: 'custom',
      },
    })
    game.currentSession = session
    router.push(`/game/${session.id}`)
  } catch (e) {
    const status = e?.response?.status
    const detail = e?.response?.data?.detail
    if (status === 403) {
      errTip.value = '战役为专业模式，需要登录并开通次数包或不限次卡'
      setTimeout(() => router.push('/pricing'), 1200)
    } else if (status === 401) {
      router.push({ path: '/login', query: { redirect: '/campaigns' } })
    } else {
      errTip.value = typeof detail === 'string' ? detail : '开局失败，请稍后再试'
    }
  } finally {
    starting.value = false
  }
}

onMounted(async () => {
  try {
    const data = await gameAPI.campaigns()
    packs.value = Array.isArray(data) ? data : (data?.items || [])
    if (!packs.value.length) error.value = '暂无已发布的战役'
  } catch (e) {
    error.value = '战役列表加载失败'
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.camp-page { min-height: 100vh; background: #0d0b09; color: #ece4d6; padding: 24px 16px 64px; position: relative; }
.camp-bg { position: fixed; inset: 0; background: radial-gradient(60% 40% at 50% 0%, rgba(120, 84, 40, .28), transparent 70%); pointer-events: none; }
.camp-head { position: relative; max-width: 860px; margin: 0 auto 20px; display: flex; gap: 14px; align-items: flex-start; }
.camp-back { color: #c9a96a; text-decoration: none; font-size: 13px; padding-top: 6px; white-space: nowrap; }
.camp-head h1 { font-size: 20px; margin: 0 0 6px; letter-spacing: .5px; }
.camp-head p { margin: 0; font-size: 13px; line-height: 1.6; color: #a99b86; }
.camp-list { position: relative; max-width: 860px; margin: 0 auto; display: grid; gap: 16px; }
.camp-card { background: rgba(24, 20, 16, .86); border: 1px solid rgba(201, 169, 106, .22); border-radius: 14px; padding: 16px; }
.camp-card-head { display: flex; flex-wrap: wrap; gap: 8px; align-items: baseline; justify-content: space-between; }
.camp-card-head h2 { font-size: 17px; margin: 0; color: #f4e9d4; letter-spacing: .01em; }
.camp-tag { font-size: 11.5px; color: #c9a96a; border: 1px solid rgba(201, 169, 106, .35); border-radius: 999px; padding: 2px 9px; }
.camp-summary { font-size: 13px; line-height: 1.75; color: #bdb2a1; margin: 10px 0 6px; }
.camp-meta { font-size: 11.5px; color: #8a7f70; margin: 0 0 12px; }
.camp-roles { display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: 8px; }
.role-chip { display: flex; flex-direction: column; gap: 2px; align-items: flex-start; background: rgba(255, 255, 255, .03); border: 1px solid rgba(201, 169, 106, .2); border-radius: 10px; padding: 8px 10px; color: #e6ddcd; cursor: pointer; text-align: left; }
.role-chip strong { font-size: 13.5px; font-weight: 600; }
.role-chip span { font-size: 11px; color: #948874; }
.role-chip.picked { border-color: #c9a96a; background: rgba(201, 169, 106, .14); }
.role-brief { font-size: 12px; line-height: 1.7; color: #a99b86; margin: 10px 0 0; }
.camp-foot { margin-top: 12px; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between; }
.camp-warn { font-size: 11px; color: #7f7466; margin: 0; flex: 1 1 220px; line-height: 1.6; }
.camp-start { background: linear-gradient(180deg, #d8b878, #b08c4a); color: #201a12; border: 0; border-radius: 999px; padding: 10px 20px; font-size: 13.5px; font-weight: 700; cursor: pointer; }
.camp-start:disabled { background: rgba(255, 255, 255, .08); color: #7f7466; cursor: not-allowed; }
.camp-empty { max-width: 860px; margin: 40px auto; text-align: center; color: #8a7f70; font-size: 13px; }
.camp-toast { position: fixed; left: 50%; bottom: 28px; transform: translateX(-50%); background: rgba(30, 24, 18, .95); border: 1px solid rgba(201, 169, 106, .4); color: #ecdfc8; font-size: 12.5px; padding: 10px 16px; border-radius: 10px; max-width: 88vw; text-align: center; }
@media (max-width: 560px) {
  .camp-page { padding: 16px 12px 56px; }
  .camp-head h1 { font-size: 17px; }
  .camp-roles { grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); }
  .camp-start { width: 100%; }
}

.camp-cover {
  position: relative;
  height: 132px;
  margin: -16px -16px 14px;
  background-size: cover;
  background-position: center 40%;
  border-radius: 14px 14px 0 0;
  overflow: hidden;
}
.camp-cover-shade {
  position: absolute; inset: 0;
  background: linear-gradient(0deg, rgba(20, 16, 12, .92) 0%, rgba(20, 16, 12, .25) 55%, rgba(20, 16, 12, .05) 100%);
}
.camp-cover-caption {
  position: absolute; left: 16px; bottom: 10px;
  font-size: 15px; font-weight: 700; color: #f4e9d4;
  text-shadow: 0 2px 8px rgba(0, 0, 0, .7);
}
@media (max-width: 560px) {
  .camp-cover { height: 112px; margin: -16px -16px 12px; background-position: center 45%; }
  .camp-cover-caption { font-size: 14px; left: 14px; bottom: 8px; }
}
</style>

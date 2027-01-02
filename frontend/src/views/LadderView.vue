<template>
  <div class="ladder-page">
    <div class="ladder-bg"></div>

    <div class="page-nav">
      <router-link to="/character-create" class="back-link">← 返回主界面</router-link>
    </div>

    <header class="ladder-head">
      <h1>🏆 天梯排行榜</h1>
      <p>按存档积分排名 · 共 {{ totalSessions }} 个存档 / {{ totalPlayers }} 位玩家</p>
    </header>

    <!-- 世界筛选 -->
    <div class="world-tabs">
      <button
        class="world-tab"
        :class="{ active: activeWorld === 'all' }"
        @click="selectWorld('all')"
      >
        全部世界
      </button>
      <button
        v-for="w in worlds"
        :key="w.novel"
        class="world-tab"
        :class="{ active: activeWorld === w.novel }"
        @click="selectWorld(w.novel)"
      >
        {{ w.novel }}
        <span class="tab-count">{{ w.sessions }}</span>
      </button>
    </div>

    <div v-if="loading" class="loading">
      <div class="spinner"></div>
      <p>加载中…</p>
    </div>

    <template v-else>
      <!-- 榜 -->
      <div class="board">
        <div v-if="top.length === 0" class="empty">还没有人上榜，去玩一局就是第一名。</div>
        <ol v-else class="top-list">
          <li v-for="row in top" :key="row.session_id" class="top-row" :class="['rank-' + row.rank, { 'is-me-row': row.is_me }]">
            <span class="rank">{{ medal(row.rank) }}</span>
            <span class="who">
              <strong>
                {{ row.player }}
                <em v-if="row.is_me" class="me-tag">你</em>
              </strong>
              <span class="who-sub">{{ row.character_name }} · {{ row.character_rank }} · {{ row.novel }} · {{ row.timeline }}</span>
            </span>
            <span class="points">{{ row.points }}<small>分</small></span>
            <button
              v-if="row.is_shared"
              class="view-dialog-btn"
              @click="openDialog(row)"
            >
              查看对话
            </button>
          </li>
        </ol>
      </div>

      <!-- 世界概览 -->
      <div class="world-board">
        <h2>各世界战况</h2>
        <div class="world-cards">
          <div v-for="w in worlds" :key="w.novel" class="world-stat">
            <div class="world-stat-cover" :style="{ backgroundImage: `url(${coverOf(w.novel)})` }"></div>
            <div class="world-stat-body">
              <h3>{{ w.novel }}</h3>
              <div class="stat-line"><span>最高分</span><b>{{ w.top_points }}</b></div>
              <div class="stat-line"><span>平均分</span><b>{{ w.avg_points }}</b></div>
              <div class="stat-line"><span>存档 / 玩家</span><b>{{ w.sessions }} / {{ w.players }}</b></div>
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- 分享存档的只读对话记录 -->
    <Teleport to="body">
      <div v-if="dialogOpen" class="dialog-backdrop" @click.self="closeDialog">
        <div class="dialog-panel" role="dialog" aria-modal="true" aria-label="对话记录">
          <div class="dialog-head">
            <div class="dialog-title">
              <h3>{{ dialogMeta?.character_name }} · {{ dialogMeta?.novel }}</h3>
              <p>{{ dialogMeta?.timeline }} · {{ dialogMeta?.player }} · {{ dialogMeta?.points }} 分</p>
            </div>
            <button class="dialog-close" aria-label="关闭" @click="closeDialog">✕</button>
          </div>
          <div v-if="dialogLoading" class="dialog-tip">对话加载中…</div>
          <div v-else-if="dialogError" class="dialog-tip">{{ dialogError }}</div>
          <div v-else class="dialog-body">
            <p v-if="dialogTurns.length === 0" class="dialog-tip">这局还没有对话记录。</p>
            <div
              v-for="(t, i) in dialogTurns"
              :key="i"
              class="turn"
            >
              <div v-if="t.action" class="turn-action">
                <span>我的行动</span>{{ t.action }}
              </div>
              <div v-else class="turn-open">开局</div>
              <div class="turn-scene">{{ t.scene }}</div>
              <div class="turn-meta">
                <span
                  v-if="t.points_awarded"
                  class="turn-points"
                  :class="{ minus: t.points_awarded < 0 }"
                >{{ t.points_awarded > 0 ? '+' : '' }}{{ t.points_awarded }} 分</span>
                <span>{{ formatTime(t.created_at) }}</span>
              </div>
            </div>
          </div>
          <div class="dialog-foot">
            <span>只读展示 · 由玩家主动分享</span>
            <button class="dialog-btn" @click="closeDialog">关闭</button>
          </div>
        </div>
      </div>
    </Teleport>

  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { communityAPI } from '@/api'

const worlds = ref([])
const top = ref([])
const activeWorld = ref('all')
const loading = ref(true)

const totalSessions = computed(() => worlds.value.reduce((s, w) => s + w.sessions, 0))
const totalPlayers = computed(() => worlds.value.reduce((s, w) => s + w.players, 0))

const COVERS = {
  '三国演义': 'sanguo', '水浒传': 'shuihu', '明代': 'mingdai', '清代': 'qingdai', '辛亥革命': 'xinhai',
  '西游记': 'xiyou', '金瓶梅': 'jinpingmei', '废土末世': 'wasteland',
  '红楼梦': 'hongloumeng', '封神演义': 'fengshen', '武侠江湖': 'wuxia',
  '仙侠修真': 'xianxia', '大唐长安·天宝末年': 'datang', '北宋汴京之变': 'bianjing',
  '都市修真': 'urban', '日常生活': 'daily', '都市霸总': 'bazong',
  '东晋': 'dongjin'
}
const coverOf = (novel) => `/images/covers/${COVERS[novel] || 'sanguo'}.webp`

const medal = (rank) => (rank === 1 ? '🥇' : rank === 2 ? '🥈' : rank === 3 ? '🥉' : rank)

const load = async () => {
  loading.value = true
  try {
    const data = await communityAPI.getLadder({ world: activeWorld.value, limit: 30 })
    worlds.value = data.worlds || []
    top.value = data.top || []
  } catch (err) {
    console.error('天梯加载失败:', err)
  } finally {
    loading.value = false
  }
}

const selectWorld = (w) => {
  activeWorld.value = w
  load()
}

// ---- 查看分享存档的对话记录（只读） ----
const dialogOpen = ref(false)
const dialogLoading = ref(false)
const dialogError = ref('')
const dialogMeta = ref(null)
const dialogTurns = ref([])

const closeDialog = () => {
  dialogOpen.value = false
  dialogMeta.value = null
  dialogTurns.value = []
  dialogError.value = ''
}

const openDialog = async (row) => {
  dialogOpen.value = true
  dialogLoading.value = true
  dialogError.value = ''
  dialogTurns.value = []
  dialogMeta.value = {
    character_name: row.character_name,
    novel: row.novel,
    timeline: row.timeline,
    player: row.player,
    points: row.points
  }
  try {
    const data = await communityAPI.getSharedDialog(row.session_id)
    dialogMeta.value = data.session || dialogMeta.value
    dialogTurns.value = data.turns || []
  } catch (err) {
    dialogError.value = err.response?.status === 404
      ? '该存档已取消分享或已下架'
      : '对话加载失败，请稍后重试'
  } finally {
    dialogLoading.value = false
  }
}

const formatTime = (s) => {
  if (!s) return ''
  const d = new Date(s)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

onMounted(load)
</script>

<style scoped>
.me-tag {
  display: inline-block; margin-left: 6px; padding: 1px 6px; border-radius: 8px;
  font-style: normal; font-size: 11px; line-height: 1.5;
  background: rgba(201, 168, 106, 0.18); color: #c9a86a; border: 1px solid rgba(201, 168, 106, 0.4);
}
.top-row.is-me-row { background: rgba(201, 168, 106, 0.06); }
.ladder-page {
  position: relative;
  min-height: 100vh;
  padding: 1.2rem clamp(1rem, 4vw, 3rem) 3rem;
  color: #f2f4f7;
}

.ladder-bg {
  position: fixed;
  inset: 0;
  z-index: -1;
  background:
    radial-gradient(1200px 600px at 20% -10%, rgba(231, 178, 106, 0.16), transparent 60%),
    radial-gradient(900px 500px at 90% 10%, rgba(70, 120, 180, 0.16), transparent 60%),
    #0b0e13;
}

.page-nav { margin-bottom: 0.8rem; }

.back-link {
  color: rgba(255, 255, 255, 0.62);
  text-decoration: none;
  font-size: 0.9rem;
}

.back-link:hover { color: #e7b26a; }

.ladder-head h1 {
  margin: 0 0 0.3rem;
  font-size: clamp(1.5rem, 3vw, 2rem);
  letter-spacing: 1px;
}

.ladder-head p {
  margin: 0 0 1.2rem;
  color: rgba(255, 255, 255, 0.55);
  font-size: 0.88rem;
}

.world-tabs {
  display: flex;
  gap: 0.45rem;
  overflow-x: auto;
  padding-bottom: 0.6rem;
  margin-bottom: 1rem;
}

.world-tab {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.4rem 0.8rem;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(255, 255, 255, 0.04);
  color: rgba(255, 255, 255, 0.8);
  font-size: 0.84rem;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.16s ease;
}

.world-tab:hover { border-color: rgba(231, 178, 106, 0.5); }

.world-tab.active {
  border-color: #e7b26a;
  background: rgba(231, 178, 106, 0.16);
  color: #ffe0b0;
}

.tab-count {
  font-size: 0.72rem;
  padding: 0 5px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.12);
}

.board {
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 16px;
  background: rgba(14, 18, 24, 0.66);
  backdrop-filter: blur(10px);
  overflow: hidden;
}

.empty {
  padding: 3rem 1rem;
  text-align: center;
  color: rgba(255, 255, 255, 0.5);
}

.top-list { list-style: none; margin: 0; padding: 0.4rem; }

.top-row {
  display: flex;
  align-items: center;
  gap: 0.9rem;
  padding: 0.72rem 0.9rem;
  border-radius: 10px;
}

.top-row + .top-row { margin-top: 2px; }

.top-row.rank-1 { background: linear-gradient(90deg, rgba(231, 178, 106, 0.18), transparent); }
.top-row.rank-2 { background: linear-gradient(90deg, rgba(190, 200, 215, 0.14), transparent); }
.top-row.rank-3 { background: linear-gradient(90deg, rgba(190, 130, 90, 0.14), transparent); }

.rank {
  width: 2rem;
  text-align: center;
  font-size: 1rem;
  color: rgba(255, 255, 255, 0.6);
  font-variant-numeric: tabular-nums;
}

.who { display: flex; flex-direction: column; min-width: 0; flex: 1; }
.who strong { font-size: 0.98rem; }
.who-sub {
  font-size: 0.76rem;
  color: rgba(255, 255, 255, 0.45);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.points {
  font-size: 1.15rem;
  font-weight: 700;
  color: #e7b26a;
  font-variant-numeric: tabular-nums;
}

.points small { font-size: 0.7rem; margin-left: 2px; color: rgba(255, 255, 255, 0.5); font-weight: 400; }

.world-board { margin-top: 1.6rem; }
.world-board h2 { font-size: 1.05rem; margin: 0 0 0.75rem; color: rgba(255, 255, 255, 0.85); }

.world-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 0.8rem;
}

.world-stat {
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 12px;
  overflow: hidden;
  background: rgba(14, 18, 24, 0.6);
}

.world-stat-cover {
  height: 84px;
  background-size: cover;
  background-position: center 30%;
  opacity: 0.85;
}

.world-stat-body { padding: 0.6rem 0.75rem 0.75rem; }
.world-stat-body h3 { margin: 0 0 0.4rem; font-size: 0.92rem; }

.stat-line {
  display: flex;
  justify-content: space-between;
  font-size: 0.78rem;
  color: rgba(255, 255, 255, 0.5);
  padding: 1px 0;
}

.stat-line b { color: rgba(255, 255, 255, 0.85); font-weight: 600; }
/* ---- 查看对话按钮 ---- */
.view-dialog-btn {
  flex: 0 0 auto;
  padding: 0.34rem 0.7rem;
  border-radius: 8px;
  border: 1px solid rgba(231, 178, 106, 0.5);
  background: rgba(231, 178, 106, 0.12);
  color: #ffe0b0;
  font-size: 0.78rem;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.16s ease;
}

.view-dialog-btn:hover {
  background: rgba(231, 178, 106, 0.24);
  border-color: #e7b26a;
}

/* ---- 对话弹窗 ---- */
.dialog-backdrop {
  position: fixed;
  inset: 0;
  z-index: 2000;
  background: rgba(0, 0, 0, 0.62);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 1rem;
}

.dialog-panel {
  width: min(720px, 100%);
  max-height: 86vh;
  display: flex;
  flex-direction: column;
  border-radius: 16px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: #10141b;
  color: #eef1f5;
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.55);
  overflow: hidden;
}

.dialog-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.8rem;
  padding: 1rem 1.1rem 0.8rem;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
}

.dialog-title h3 {
  margin: 0 0 0.25rem;
  font-size: 1.05rem;
  color: #ffe0b0;
}

.dialog-title p {
  margin: 0;
  font-size: 0.8rem;
  color: rgba(255, 255, 255, 0.5);
}

.dialog-close {
  flex: 0 0 auto;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: rgba(255, 255, 255, 0.06);
  color: rgba(255, 255, 255, 0.8);
  cursor: pointer;
  font-size: 0.95rem;
}

.dialog-body {
  flex: 1;
  overflow-y: auto;
  padding: 0.9rem 1.1rem;
  display: flex;
  flex-direction: column;
  gap: 0.9rem;
}

.dialog-tip {
  padding: 2.4rem 1rem;
  text-align: center;
  color: rgba(255, 255, 255, 0.55);
  font-size: 0.9rem;
}

.turn {
  border-left: 2px solid rgba(231, 178, 106, 0.4);
  padding-left: 0.85rem;
}

.turn-action {
  display: inline-block;
  padding: 0.2rem 0.55rem;
  margin-bottom: 0.35rem;
  border-radius: 8px;
  background: rgba(231, 178, 106, 0.14);
  color: #ffe0b0;
  font-size: 0.86rem;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}

.turn-action span {
  display: inline-block;
  margin-right: 0.4rem;
  padding: 0 0.35rem;
  border-radius: 4px;
  background: rgba(231, 178, 106, 0.26);
  font-size: 0.7rem;
  color: #e7b26a;
  vertical-align: 1px;
}

.turn-open {
  margin-bottom: 0.3rem;
  font-size: 0.72rem;
  color: rgba(255, 255, 255, 0.4);
  letter-spacing: 1px;
}

.turn-scene {
  font-size: 0.9rem;
  line-height: 1.78;
  color: rgba(245, 247, 250, 0.92);
  white-space: pre-wrap;
  word-break: break-word;
}

.turn-meta {
  display: flex;
  gap: 0.6rem;
  margin-top: 0.3rem;
  font-size: 0.72rem;
  color: rgba(255, 255, 255, 0.4);
}

.turn-points {
  color: #8fbf8f;
}

.turn-points.minus {
  color: #e08a8a;
}

.dialog-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.8rem;
  padding: 0.7rem 1.1rem;
  border-top: 1px solid rgba(255, 255, 255, 0.1);
  font-size: 0.75rem;
  color: rgba(255, 255, 255, 0.45);
}

.dialog-btn {
  padding: 0.4rem 1rem;
  border-radius: 8px;
  border: 1px solid rgba(231, 178, 106, 0.55);
  background: rgba(231, 178, 106, 0.16);
  color: #ffe0b0;
  cursor: pointer;
  font-size: 0.82rem;
}

@media (max-width: 560px) {
  .top-row {
    flex-wrap: wrap;
    row-gap: 0.4rem;
  }

  .top-row .points {
    margin-left: auto;
  }

  .view-dialog-btn {
    flex: 0 0 calc(100% - 2.9rem);
    margin-left: 2.9rem;
    padding: 0.45rem 0.7rem;
  }

  .dialog-backdrop {
    padding: 0;
    align-items: stretch;
  }

  .dialog-panel {
    width: 100%;
    max-height: none;
    height: 100%;
    border-radius: 0;
    border: none;
  }
}
</style>

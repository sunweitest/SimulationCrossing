<template>
  <div class="container">
    <!-- 顶部导航 -->
    <div class="page-nav">
      <router-link to="/character-create" class="back-link">← 返回主界面</router-link>
    </div>

    <h1>📋 我的游戏</h1>

    <!-- 天梯昵称：只展示昵称，不展示邮箱/手机号 -->
    <div class="nick-card">
      <div class="nick-info">
        <span class="nick-label">天梯昵称</span>
        <strong class="nick-value">{{ displayNick }}</strong>
        <span v-if="!authStore.user?.nickname" class="nick-tip">还没起名字，榜上暂时这样显示</span>
      </div>
      <div class="nick-edit">
        <input
          v-model="nickDraft"
          class="nick-input"
          maxlength="12"
          placeholder="2-12 个字，别填联系方式"
          @keyup.enter="saveNick"
        />
        <button class="btn btn-sm btn-primary" :disabled="nickSaving || !nickDraft.trim()" @click="saveNick">
          {{ nickSaving ? '保存中…' : '保存' }}
        </button>
      </div>
    </div>
    <p v-if="nickMsg" class="nick-msg" :class="{ err: nickIsErr }">{{ nickMsg }}</p>

    <!-- 加载中 -->
    <div v-if="gameStore.isSessionsLoading" class="loading">
      <div class="spinner"></div>
      <p class="mt-2">加载中...</p>
    </div>

    <!-- 空列表 -->
    <div v-else-if="gameStore.mySessions.length === 0" class="card text-center" style="padding: 3rem 2rem;">
      <p style="font-size: 1.2rem; margin-bottom: 1rem;">🎮 暂无游戏存档</p>
      <p class="text-muted mb-3">创建角色并开始穿越，游戏进度会自动保存</p>
      <router-link to="/character-create" class="btn btn-primary">开始新游戏</router-link>
    </div>

    <!-- 游戏列表 -->
    <div v-else>
      <div class="sessions-count mb-2 text-muted">
        共 {{ gameStore.mySessions.length }} 个存档
      </div>

      <div class="grid grid-3">
        <div
          v-for="session in gameStore.mySessions"
          :key="session.id"
          class="card game-card"
        >
          <!-- 背景横幅 -->
          <div
            class="game-card-banner"
            :style="{ backgroundImage: `url(${getWorldImage(session.novel)})` }"
          >
            <div class="game-card-banner-overlay">
              <span v-if="session.campaign_title" class="badge badge-camp">🏛️ 战役</span>
              <span class="badge">{{ session.novel }}</span>
            </div>
          </div>

          <!-- 卡片内容 -->
          <div class="game-card-body">
            <h3>{{ session.character_name }}</h3>

            <div class="stat-item">
              <span class="stat-label">身份</span>
              <span class="stat-value">{{ session.character_rank }}</span>
            </div>
            <div class="stat-item">
              <span class="stat-label">时间节点</span>
              <span class="stat-value">
                {{ session.timeline }}
                <em v-if="session.campaign_title" class="camp-line">
                  {{ session.campaign_title }} · 第 {{ session.campaign_beat_index }}/{{ session.campaign_beat_count }} 幕
                  <template v-if="session.campaign_beat">「{{ session.campaign_beat }}」</template>
                  <template v-if="session.campaign_finished"> · 已完结</template>
                </em>
              </span>
            </div>
            <div class="stat-item">
              <span class="stat-label">积分</span>
              <span class="badge badge-warning">{{ session.points }}</span>
            </div>
            <div class="stat-item">
              <span class="stat-label">成就</span>
              <span class="stat-value">
                {{ session.achievements?.length || 0 }} 个
                <button class="ach-link" @click="openAchievements(session)">查看成就 ›</button>
              </span>
            </div>

            <!-- 场景预览 -->
            <p v-if="session.current_scene_desc" class="scene-preview text-muted">
              {{ session.current_scene_desc }}
            </p>

            <!-- 时间 -->
            <p class="time-info text-muted text-sm">
              上次游玩：{{ formatDate(session.updated_at) }}
            </p>

            <!-- 继续按钮 -->
            <button
              class="btn btn-primary btn-block"
              @click="continueGame(session.id)"
            >
              ▶ 继续游戏
            </button>

            <!-- 分享按钮 -->
            <button
              class="btn-share"
              :class="{ 'is-on': session.is_shared }"
              @click="confirmShare(session)"
            >
              {{ session.is_shared ? '✓ 已分享 · 取消分享' : '分享存档' }}
            </button>

            <!-- 删除按钮 -->
            <button
              class="btn-delete"
              @click="confirmDelete(session)"
            >
              删除存档
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 成就弹窗 -->
    <Teleport to="body">
      <Transition name="modal">
        <div v-if="achTarget" class="modal-backdrop" @click.self="achTarget = null">
          <div class="confirm-dialog ach-dialog" @click.stop>
            <h3>🏅 {{ achTarget.character_name }} 的成就</h3>
            <p class="ach-sub">{{ achTarget.novel }} · {{ achTarget.timeline }} · 共 {{ achTarget.achievements?.length || 0 }} 个</p>
            <ul v-if="achTarget.achievements?.length" class="ach-list">
              <li v-for="(a, i) in achTarget.achievements" :key="i">
                <span class="ach-medal">🏅</span>
                <span>{{ a }}</span>
              </li>
            </ul>
            <p v-else class="text-muted">这一局还没有解锁成就，继续玩就会陆续拿到。</p>
            <div class="confirm-actions">
              <button class="btn btn-primary" @click="achTarget = null">关闭</button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>

    <!-- 删除确认弹窗 -->
    <Teleport to="body">
      <Transition name="modal">
        <div v-if="deleteTarget" class="modal-backdrop" @click.self="cancelDelete">
          <div class="confirm-dialog" @click.stop>
            <h3>确认删除</h3>
            <p>确定要删除角色 <strong>{{ deleteTarget.character_name }}</strong>（{{ deleteTarget.novel }}·{{ deleteTarget.timeline }}）的游戏存档吗？此操作不可撤销。</p>
            <div class="confirm-actions">
              <button class="btn" @click="cancelDelete" :disabled="isDeleting">取消</button>
              <button class="btn btn-delete-danger" @click="doDelete" :disabled="isDeleting">
                {{ isDeleting ? '删除中...' : '确认删除' }}
              </button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>

    <!-- 分享确认弹窗 -->
    <Teleport to="body">
        <div v-if="shareTarget" class="modal-backdrop" @click.self="cancelShare">
          <div class="confirm-dialog" @click.stop>
            <h3>{{ shareTarget.is_shared ? '取消分享存档' : '分享存档' }}</h3>
            <p v-if="shareTarget.is_shared">
              取消后，天梯上会立刻看不到角色 <strong>{{ shareTarget.character_name }}</strong>（{{ shareTarget.novel }}·{{ shareTarget.timeline }}）的「查看对话」入口，已经打开的分享链接也会失效。
            </p>
            <p v-else>
              分享后，<strong>所有人</strong>都能在天梯查看角色 <strong>{{ shareTarget.character_name }}</strong>（{{ shareTarget.novel }}·{{ shareTarget.timeline }}）这局的对话记录，包括你的行动与剧情正文。
                <br><span class="share-warn">请确认对话里没有姓名、联系方式等个人信息；之后可随时回来取消分享。</span>
            </p>
            <div class="confirm-actions">
              <button class="btn" @click="cancelShare" :disabled="isSharing">取消</button>
              <button class="btn btn-primary" @click="doShare" :disabled="isSharing">
                {{ isSharing ? '处理中...' : (shareTarget.is_shared ? '确认取消分享' : '确认分享') }}
              </button>
            </div>
          </div>
        </div>
    </Teleport>

    <!-- 错误提示 -->
    <div v-if="error" class="error-toast text-center">
      {{ error }}
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, computed } from 'vue'
import { useRouter } from 'vue-router'
import { useGameStore } from '@/stores/game'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const authStore = useAuthStore()

const nickDraft = ref(authStore.user?.nickname || '')
const nickSaving = ref(false)
const nickMsg = ref('')
const nickIsErr = ref(false)

const displayNick = computed(() => {
  const u = authStore.user
  if (!u) return ''
  return u.nickname || `闯关者${String(u.id || 0).padStart(4, '0')}`
})

const saveNick = async () => {
  const value = nickDraft.value.trim()
  if (!value || nickSaving.value) return
  nickSaving.value = true
  nickMsg.value = ''
  nickIsErr.value = false
  try {
    await authStore.updateNickname(value)
    nickMsg.value = '昵称已更新，下次刷新天梯就能看到'
  } catch (err) {
    nickIsErr.value = true
    nickMsg.value = err.response?.data?.detail || '保存失败，请重试'
  } finally {
    nickSaving.value = false
  }
}
const gameStore = useGameStore()

const error = ref('')

// 存档卡横编统一用 400×225 webp 缩略图（public/images/covers，不打包进 bundle）
const worldImageMap = {
  '三国演义': '/images/covers/sanguo.webp',
  '水浒传': '/images/covers/shuihu.webp',
  '明代': '/images/covers/mingdai.webp',
  '清代': '/images/covers/qingdai.webp',
  '辛亥革命': '/images/covers/xinhai.webp',
  '西游记': '/images/covers/xiyou.webp',
  '金瓶梅': '/images/covers/jinpingmei.webp',
  '废土末世': '/images/covers/wasteland.webp',
  '红楼梦': '/images/covers/hongloumeng.webp',
  '封神演义': '/images/covers/fengshen.webp',
  '武侠江湖': '/images/covers/wuxia.webp',
  '仙侠修真': '/images/covers/xianxia.webp',
  '大唐长安·天宝末年': '/images/covers/datang.webp',
  '北宋汴京之变': '/images/covers/bianjing.webp',
  '东晋': '/images/covers/dongjin.webp'
}

const getWorldImage = (novel) => worldImageMap[novel] || worldImageMap['三国演义']

const formatDate = (dateStr) => {
  if (!dateStr) return ''
  const d = new Date(dateStr)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

const achTarget = ref(null)
const openAchievements = (session) => {
  achTarget.value = session
}

const deleteTarget = ref(null)
const isDeleting = ref(false)

const confirmDelete = (session) => {
  deleteTarget.value = session
}

const cancelDelete = () => {
  deleteTarget.value = null
}

const doDelete = async () => {
  if (!deleteTarget.value) return
  isDeleting.value = true
  try {
    await gameStore.deleteSession(deleteTarget.value.id)
    deleteTarget.value = null
  } catch (err) {
    error.value = '删除失败，请稍后重试'
    setTimeout(() => { error.value = '' }, 3000)
  } finally {
    isDeleting.value = false
  }
}

const shareTarget = ref(null)
const isSharing = ref(false)

const confirmShare = (session) => {
  if (!session) return
  shareTarget.value = session
}

const cancelShare = () => {
  if (!isSharing.value) shareTarget.value = null
}

const doShare = async () => {
  if (!shareTarget.value || isSharing.value) return
  const target = shareTarget.value
  isSharing.value = true
  try {
    await gameStore.setSessionShared(target.id, !target.is_shared)
    shareTarget.value = null
  } catch (err) {
    error.value = err.response?.data?.detail || '操作失败，请稍后重试'
    setTimeout(() => { error.value = '' }, 3000)
  } finally {
    isSharing.value = false
  }
}

const continueGame = async (sessionId) => {
  try {
    await gameStore.loadExistingSession(sessionId)
    router.push(`/game/${sessionId}`)
  } catch (err) {
    error.value = '加载游戏失败，请稍后重试'
    setTimeout(() => { error.value = '' }, 3000)
  }
}

onMounted(async () => {
  try {
    await gameStore.listSessions()
  } catch (err) {
    // 不吞错：给用户可见提示，避免页面永远停在“加载中”
    error.value = '存档列表加载失败，请刷新页面重试'
    setTimeout(() => { error.value = '' }, 5000)
  }
})
</script>

<style scoped>
.nick-card {
  display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between;
  margin: 0 0 18px; padding: 12px 16px; border-radius: 10px;
  background: rgba(255, 255, 255, 0.04); border: 1px solid rgba(255, 255, 255, 0.08);
}
.nick-info { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.nick-label { font-size: 13px; opacity: 0.6; }
.nick-value { font-size: 16px; letter-spacing: 0.5px; }
.nick-tip { font-size: 12px; opacity: 0.5; }
.nick-edit { display: flex; gap: 8px; align-items: center; }
.nick-input {
  width: 180px; padding: 6px 10px; border-radius: 8px; font-size: 14px;
  background: rgba(0, 0, 0, 0.25); border: 1px solid rgba(255, 255, 255, 0.12); color: inherit;
}
.nick-msg { margin: -10px 0 16px; font-size: 13px; color: #8fbf8f; }
.nick-msg.err { color: #e08a8a; }
/* 页面导航 */
.page-nav {
  margin-bottom: 1rem;
}

.back-link {
  display: inline-flex;
  align-items: center;
  color: var(--text-light);
  text-decoration: none;
  font-size: 0.95rem;
  padding: 0.35rem 0.75rem;
  border-radius: 6px;
  transition: all 0.2s;
}

.back-link:hover {
  color: var(--primary-color);
  background: rgba(44, 62, 80, 0.06);
}

.sessions-count {
  font-size: 0.9rem;
}

.game-card {
  padding: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.game-card-banner {
  height: 120px;
  background-size: cover;
  background-position: center;
  position: relative;
}

.game-card-banner-overlay {
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  padding: 0.5rem 1rem;
  background: linear-gradient(transparent, rgba(0, 0, 0, 0.6));
}

.game-card-banner-overlay .badge {
  font-size: 0.8rem;
}

.game-card-body {
  padding: 1.25rem;
  flex: 1;
  display: flex;
  flex-direction: column;
}

.game-card-body h3 {
  font-size: 1.2rem;
  margin-bottom: 0.75rem;
  border: none;
  padding: 0;
}

.stat-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.4rem 0;
  border-bottom: 1px solid var(--border-color);
  font-size: 0.9rem;
}

.stat-item:last-of-type {
  border-bottom: none;
}

.stat-label {
  color: var(--text-light);
  font-weight: 500;
}

.stat-value {
  color: var(--text-color);
}

.scene-preview {
  margin-top: 0.75rem;
  font-size: 0.85rem;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.time-info {
  margin-top: 0.5rem;
  margin-bottom: 1rem;
}

.text-sm {
  font-size: 0.8rem;
}

.error-toast {
  position: fixed;
  bottom: 2rem;
  left: 50%;
  transform: translateX(-50%);
  background: var(--error-color);
  color: white;
  padding: 0.75rem 2rem;
  border-radius: 8px;
  font-size: 0.95rem;
  z-index: 999;
  box-shadow: var(--shadow-md);
}

/* 删除按钮 */
.btn-delete {
  display: block;
  width: 100%;
  margin-top: 0.5rem;
  padding: 0.4rem 1rem;
  border: 1px solid var(--border-color);
  border-radius: 6px;
  font-size: 0.85rem;
  background: transparent;
  color: var(--text-light);
  cursor: pointer;
  transition: all 0.2s;
}

.btn-delete:hover {
  color: var(--error-color);
  border-color: var(--error-color);
  background: rgba(245, 34, 45, 0.05);
}

/* 分享按钮 */
.btn-share {
  display: block;
  width: 100%;
  margin-top: 0.5rem;
  padding: 0.4rem 1rem;
  border: 1px solid var(--border-color);
  border-radius: 6px;
  font-size: 0.85rem;
  background: transparent;
  color: var(--text-light);
  cursor: pointer;
  transition: all 0.2s;
}

.btn-share:hover {
  color: var(--primary-color);
  border-color: var(--primary-color);
  background: rgba(44, 62, 80, 0.05);
}

.btn-share.is-on {
  color: #3f8f5e;
  border-color: rgba(63, 143, 94, 0.55);
  background: rgba(63, 143, 94, 0.08);
}

.share-warn {
  display: inline-block;
  margin-top: 0.5rem;
  font-size: 0.88rem;
  color: #b36b3f;
}

/* 确认弹窗 */
.modal-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.5);
  display: flex;
  justify-content: center;
  align-items: center;
  z-index: 1000;
  padding: 1rem;
}

.confirm-dialog {
  background: var(--card-bg);
  border-radius: 12px;
  border: 2px solid var(--border-color);
  box-shadow: var(--shadow-lg);
  padding: 2rem;
  width: 100%;
  max-width: 420px;
}

.confirm-dialog h3 {
  margin-bottom: 1rem;
  font-size: 1.25rem;
}

.confirm-dialog p {
  margin-bottom: 1.5rem;
  line-height: 1.6;
  color: var(--text-color);
}

.confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 0.75rem;
}

.btn-delete-danger {
  background: var(--error-color);
  color: white;
  border-color: var(--error-color);
}

.btn-delete-danger:hover {
  background: #cf1322;
}

/* 弹窗过渡 */
.modal-enter-active,
.modal-leave-active {
  transition: opacity 0.2s ease;
}

.modal-enter-active .confirm-dialog,
.modal-leave-active .confirm-dialog {
  transition: transform 0.2s ease;
}

.modal-enter-from,
.modal-leave-to {
  opacity: 0;
}

.modal-enter-from .confirm-dialog {
  transform: scale(0.95);
}

.modal-leave-to .confirm-dialog {
  transform: scale(0.95);
}

.badge-camp {
  background: rgba(201, 169, 106, 0.18);
  border: 1px solid rgba(201, 169, 106, 0.5);
  color: #e9d3a3;
}
.camp-line {
  display: block;
  margin-top: 3px;
  font-style: normal;
  font-size: 11.5px;
  color: #b79a68;
  line-height: 1.5;
}
.ach-link {
  margin-left: 6px;
  padding: 0;
  border: none;
  background: none;
  color: #c9a227;
  font-size: 12px;
  cursor: pointer;
}
.ach-link:hover { text-decoration: underline; }
.ach-dialog { max-width: 420px; width: calc(100% - 32px); }
.ach-sub { margin: 4px 0 12px !important; color: var(--text-secondary); font-size: 12.5px; }
.ach-list { list-style: none; margin: 0 0 14px; padding: 0; max-height: 50vh; overflow-y: auto; text-align: left; }
.ach-list li {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  padding: 8px 0;
  border-bottom: 1px dashed var(--border-color);
  font-size: 14px;
  line-height: 1.5;
}
.ach-medal { flex: none; }
</style>

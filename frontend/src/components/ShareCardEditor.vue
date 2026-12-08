<template>
  <div class="share-mask" @click.self="$emit('close')">
    <div class="share-panel">
      <header class="share-head">
        <h3>生成战报</h3>
        <button class="share-x" @click="$emit('close')" aria-label="关闭">×</button>
      </header>

      <div class="share-body">
        <!-- 卡片预览：与分享页、保存的图片保持同一份内容 -->
        <div ref="cardEl" class="share-card">
          <div class="sc-bg" :style="bgStyle"></div>
          <div class="sc-inner">
            <p class="sc-kicker">{{ endingLabel }}</p>
            <h2 class="sc-title">{{ title || defaultTitle }}</h2>
            <p class="sc-world">{{ world }} · {{ timeline }}</p>
            <p class="sc-text">{{ summary || '生成后，这里会是一段这一局的剧情摘要…' }}</p>
            <div class="sc-stats">
              <span>{{ turns }} 回合</span>
              <span>{{ points }} 分</span>
              <span v-if="achievements.length">{{ achievements.length }} 成就</span>
            </div>
            <p class="sc-char" v-if="showName">{{ characterName }}</p>
            <p class="sc-foot">穿越模拟 · {{ disclaimer }}</p>
          </div>
        </div>

        <div class="share-form">
          <label class="sf-field">
            <span>标题（{{ (title || defaultTitle).length }}/40）</span>
            <input v-model="title" maxlength="40" :placeholder="defaultTitle">
          </label>
          <label class="sf-field">
            <span>剧情摘要（{{ (summary || sceneText).length }}/300）</span>
            <textarea v-model="summary" maxlength="300" rows="4"
              placeholder="留空则由 AI 根据这一局自动写一段摘要（约 100–160 字），生成后可以改"></textarea>
          </label>
          <label class="sf-check">
            <input v-model="showName" type="checkbox">
            <span>在公开页展示角色名</span>
          </label>
          <p class="sf-note">公开内容只含你看到的剧情和上面这些字段，不含账号、行动历史与私密记忆。</p>

          <div v-if="error" class="sf-error">{{ error }}</div>

          <div v-if="shareUrl" class="sf-result">
            <input readonly :value="shareUrl" @focus="$event.target.select()">
            <div class="sf-actions">
              <button class="btn-primary" @click="copyLink">{{ copied ? '已复制' : '复制链接' }}</button>
              <button class="btn-ghost" @click="saveImage">保存图片</button>
              <button v-if="canNativeShare" class="btn-ghost" @click="nativeShare">系统分享</button>
            </div>
            <p class="sf-hint">链接与图片一起发才有人点得进来。</p>
          </div>

          <div v-else class="sf-actions">
            <button class="btn-primary" :disabled="busy" @click="create">{{ busy ? '生成中…' : '生成分享链接' }}</button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { shareAPI } from '@/api'
import { bgLayers } from '@/utils/worldArt'

const props = defineProps({
  session: { type: Object, required: true },
})
defineEmits(['close'])

const session = props.session
const world = session.novel || ''
const timeline = session.timeline || ''
const characterName = session.character_name || ''
const points = session.points || 0
const achievements = (session.achievements || []).slice(0, 3)
const sceneText = (session.current_scene?.scene_description || '').replace(/\s+/g, ' ').slice(0, 400)
const turns = session.turn_count || session.turns || 0
const missionStatus = session.mission_state?.status || ''
const endingLabel = missionStatus === 'dead' ? '— 终局 —' : '— 战报 —'
const endingType = missionStatus === 'dead' ? 'dead' : 'in_progress'
const disclaimer = 'AI 生成剧情；每次挑战都会不同'

const title = ref('')
const summary = ref('')
const showName = ref(true)
const busy = ref(false)
const error = ref('')
const shareUrl = ref('')
const sharePayload = ref(null)
const copied = ref(false)
const cardEl = ref(null)

const defaultTitle = computed(() => {
  const who = showName.value && characterName ? characterName : ''
  if (endingType === 'dead') return `${who || '无名氏'}死在第 ${turns || 1} 回合`
  return who ? `第 ${turns || 1} 回合 · ${who}在${world}改变了什么` : `第 ${turns || 1} 回合 · ${world}里的这一步`
})
const bgStyle = computed(() => ({ backgroundImage: bgLayers(world) }))
const canNativeShare = computed(() => typeof navigator !== 'undefined' && !!navigator.share)

async function create() {
  busy.value = true
  error.value = ''
  try {
    const data = await shareAPI.create(session.id, {
      title: title.value || undefined,
      summary: summary.value || undefined,
      show_character_name: showName.value,
    })
    sharePayload.value = data
    shareUrl.value = data.share_url
    if (!title.value && data.snapshot?.title) title.value = data.snapshot.title
    if (!summary.value && data.snapshot?.ending_text) summary.value = data.snapshot.ending_text
  } catch (e) {
    const status = e?.response?.status
    if (status === 429) {
      error.value = e.response.data?.detail || '生成太频繁了，一分钟后再试'
    } else if (status === 400) {
      error.value = e.response.data?.detail || '这个存档还不能生成战报'
    } else {
      error.value = '生成失败，请稍后重试'
    }
  } finally {
    busy.value = false
  }
}

async function copyLink() {
  const text = shareUrl.value
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    const input = document.createElement('input')
    input.value = text
    document.body.appendChild(input)
    input.select()
    document.execCommand('copy')
    input.remove()
  }
  copied.value = true
  setTimeout(() => { copied.value = false }, 2000)
}

async function nativeShare() {
  try {
    await navigator.share({ title: title.value || defaultTitle.value, text: '来看看我在这个世界的结局', url: shareUrl.value })
  } catch {
    /* 用户取消，不提示 */
  }
}

// 1080×1350 竖版海报：与预览同一份文案，本地绘制，无需服务端字体
function saveImage() {
  const W = 1080
  const H = 1350
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')
  const gradient = ctx.createLinearGradient(0, 0, 0, H)
  gradient.addColorStop(0, '#12100e')
  gradient.addColorStop(0.55, '#1d1813')
  gradient.addColorStop(1, '#0b0908')
  ctx.fillStyle = gradient
  ctx.fillRect(0, 0, W, H)
  ctx.fillStyle = 'rgba(199, 152, 86, 0.18)'
  ctx.fillRect(64, 64, 8, H - 128)

  ctx.fillStyle = '#c79856'
  ctx.font = '30px "Noto Serif SC", "Songti SC", serif'
  ctx.fillText(endingLabel, 108, 150)

  ctx.fillStyle = '#f4ece0'
  ctx.font = 'bold 62px "Noto Serif SC", "Songti SC", serif'
  wrapText(ctx, title.value || defaultTitle.value, 108, 260, W - 216, 82)

  ctx.fillStyle = '#a9968a'
  ctx.font = '32px "Noto Serif SC", "Songti SC", serif'
  ctx.fillText(`${world} · ${timeline}`, 108, 480)

  ctx.fillStyle = '#e8ddcf'
  ctx.font = '36px "Noto Serif SC", "Songti SC", serif'
  wrapText(ctx, summary.value || sceneText, 108, 570, W - 216, 54)

  ctx.fillStyle = '#c79856'
  ctx.font = '34px "Noto Serif SC", "Songti SC", serif'
  ctx.fillText(`${turns} 回合 · ${points} 分 · ${achievements.length} 成就`, 108, H - 260)

  if (showName.value && characterName) {
    ctx.fillStyle = '#f4ece0'
    ctx.font = '40px "Noto Serif SC", "Songti SC", serif'
    ctx.fillText(characterName, 108, H - 200)
  }

  ctx.fillStyle = '#8c7d70'
  ctx.font = '26px "Noto Serif SC", "Songti SC", serif'
  ctx.fillText(`穿越模拟 · ${disclaimer}`, 108, H - 120)
  ctx.fillText(shareUrl.value.replace(/^https?:\/\//, ''), 108, H - 78)

  canvas.toBlob((blob) => {
    if (!blob) return
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `战报-${world}-${Date.now()}.png`
    a.click()
    URL.revokeObjectURL(url)
  }, 'image/png')
}

function wrapText(ctx, text, x, y, maxWidth, lineHeight) {
  let line = ''
  let cursorY = y
  for (const ch of String(text || '')) {
    const test = line + ch
    if (ctx.measureText(test).width > maxWidth && line) {
      ctx.fillText(line, x, cursorY)
      line = ch
      cursorY += lineHeight
      if (cursorY > H_LIMIT) break
    } else {
      line = test
    }
  }
  if (line) ctx.fillText(line, x, cursorY)
}
const H_LIMIT = 1180
</script>

<style scoped>
.share-mask {
  position: fixed; inset: 0; z-index: 60;
  background: rgba(6, 5, 4, 0.82);
  display: flex; align-items: center; justify-content: center;
  padding: 16px;
}
.share-panel {
  width: min(960px, 100%); max-height: 92vh; overflow: auto;
  background: #14110e; border: 1px solid rgba(199, 152, 86, 0.28);
  border-radius: 16px; color: #f4ece0;
}
.share-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 16px 20px; border-bottom: 1px solid rgba(199, 152, 86, 0.18);
}
.share-head h3 { margin: 0; font-size: 17px; letter-spacing: 0.06em; }
.share-x { background: none; border: 0; color: #a9968a; font-size: 24px; cursor: pointer; }
.share-body { display: grid; grid-template-columns: 360px 1fr; gap: 20px; padding: 20px; }
@media (max-width: 760px) { .share-body { grid-template-columns: 1fr; } }

.share-card {
  position: relative; aspect-ratio: 1080 / 1350; border-radius: 14px; overflow: hidden;
  border: 1px solid rgba(199, 152, 86, 0.35);
}
.sc-bg { position: absolute; inset: 0; background-size: cover; background-position: center; filter: brightness(0.55); }
.sc-inner { position: relative; height: 100%; padding: 18px; display: flex; flex-direction: column; gap: 8px; }
.sc-kicker { color: #c79856; font-size: 11px; letter-spacing: 0.2em; margin: 0; }
.sc-title { font-size: 20px; line-height: 1.35; margin: 0; }
.sc-world { color: #b9a898; font-size: 12px; margin: 0; }
.sc-text { color: #e8ddcf; font-size: 12px; line-height: 1.6; margin: 4px 0 0; overflow: hidden; }
.sc-stats { margin-top: auto; display: flex; gap: 10px; color: #c79856; font-size: 12px; }
.sc-char { margin: 0; font-size: 13px; }
.sc-foot { margin: 0; color: #8c7d70; font-size: 10px; }

.share-form { display: flex; flex-direction: column; gap: 12px; }
.sf-field { display: flex; flex-direction: column; gap: 6px; font-size: 12px; color: #b9a898; }
.sf-field input, .sf-field textarea {
  background: #0d0b09; border: 1px solid rgba(199, 152, 86, 0.25); border-radius: 8px;
  color: #f4ece0; padding: 9px 10px; font-size: 13px; font-family: inherit; resize: vertical;
}
.sf-check { display: flex; align-items: center; gap: 8px; font-size: 13px; }
.sf-note { font-size: 12px; color: #8c7d70; margin: 0; line-height: 1.5; }
.sf-error { color: #e38b7a; font-size: 13px; }
.sf-result input {
  width: 100%; background: #0d0b09; border: 1px solid rgba(199, 152, 86, 0.25);
  border-radius: 8px; color: #c79856; padding: 9px 10px; font-size: 12px;
}
.sf-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
.btn-primary {
  background: #c79856; color: #17120c; border: 0; border-radius: 8px;
  padding: 10px 16px; font-size: 13px; font-weight: 600; cursor: pointer;
}
.btn-primary:disabled { opacity: 0.6; cursor: default; }
.btn-ghost {
  background: transparent; color: #e8ddcf; border: 1px solid rgba(199, 152, 86, 0.4);
  border-radius: 8px; padding: 10px 16px; font-size: 13px; cursor: pointer;
}
.sf-hint { font-size: 12px; color: #8c7d70; margin: 6px 0 0; }
</style>

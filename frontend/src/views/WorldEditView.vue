<template>
  <div class="we-page">
    <header class="we-head">
      <div>
        <h1>{{ isEdit ? '✏️ 编辑世界' : '🏗️ 创建我的世界' }}</h1>
        <p class="we-sub">
          写下世界观、时间节点和角色，提交后由 AI 审核内容是否合规；通过后就可以开始游玩。只有你自己能看见。
        </p>
      </div>
      <router-link to="/my-worlds" class="we-btn ghost">← 我的世界</router-link>
    </header>

    <p v-if="loading" class="we-note">加载中…</p>

    <template v-else>
      <div v-if="error" class="we-alert bad">{{ error }}</div>
      <div v-if="result" class="we-alert" :class="result.ok ? 'good' : 'bad'">
        <strong>{{ result.message }}</strong>
        <div class="we-result-actions">
          <router-link to="/my-worlds" class="we-btn sm">回我的世界</router-link>
          <router-link v-if="result.worldId && result.status === 'approved'" :to="`/my-worlds/${result.worldId}/play`" class="we-btn primary sm">开始游戏 →</router-link>
        </div>
      </div>

      <div class="we-toolbar">
        <button class="we-btn sm" type="button" @click="fillSample">填入示例（照着改最快）</button>
        <span class="we-hint">世界名 {{ form.name.length }}/12 · 副标题 {{ form.tagline.length }}/24 · 世界观 {{ form.worldview.length }}/1500</span>
      </div>

      <section class="we-card">
        <h2>一、世界</h2>
        <label class="we-field">
          <span>世界名 <em>2–12 字，不能和站内公共世界重名</em></span>
          <input v-model="form.name" class="we-input" maxlength="12" placeholder="例如：潮汐城" />
        </label>
        <label class="we-field">
          <span>一句话副标题 <em>最多 24 字，显示在世界卡上</em></span>
          <input v-model="form.tagline" class="we-input" maxlength="24" placeholder="例如：大潮来了，下层的人要往上搬" />
        </label>
        <label class="we-field">
          <span>世界观 <em>50–1500 字：时代、地域、规则、势力、基调</em></span>
          <textarea
            v-model="form.worldview"
            class="we-textarea"
            rows="7"
            maxlength="1500"
            placeholder="故事发生在……这里有……规矩是……基调是……"
          ></textarea>
        </label>
      </section>

      <section class="we-card">
        <h2>二、时间节点 <em class="we-count">1–3 个</em></h2>
        <div v-for="(tl, i) in form.timelines" :key="i" class="we-item">
          <div class="we-item-head">
            <strong>节点 {{ i + 1 }}</strong>
            <button v-if="form.timelines.length > 1" class="we-btn danger sm" type="button" @click="form.timelines.splice(i, 1)">删除</button>
          </div>
          <label class="we-field">
            <span>节点名 <em>2–12 字</em></span>
            <input v-model="tl.name" class="we-input" maxlength="12" placeholder="例如：大潮之夜" />
          </label>
          <label class="we-field">
            <span>一句说明 <em>可选，最多 60 字</em></span>
            <input v-model="tl.desc" class="we-input" maxlength="60" placeholder="例如：十年一遇的大潮，水位超过旧城" />
          </label>
          <label class="we-field">
            <span>开局场景 <em>30–300 字：玩家睁眼看到的第一幕</em></span>
            <textarea v-model="tl.opening_scene" class="we-textarea" rows="3" maxlength="300" placeholder="水已经漫过第三级石阶……"></textarea>
          </label>
        </div>
        <button v-if="form.timelines.length < 3" class="we-btn sm" type="button" @click="addTimeline">＋ 再加一个时间节点</button>
      </section>

      <section class="we-card">
        <h2>三、可扮演的角色 <em class="we-count">1–4 个</em></h2>
        <div v-for="(ch, i) in form.characters" :key="i" class="we-item">
          <div class="we-item-head">
            <strong>角色 {{ i + 1 }}</strong>
            <button v-if="form.characters.length > 1" class="we-btn danger sm" type="button" @click="form.characters.splice(i, 1)">删除</button>
          </div>
          <div class="we-row">
            <label class="we-field">
              <span>姓名</span>
              <input v-model="ch.name" class="we-input" maxlength="12" placeholder="例如：沈渡" />
            </label>
            <label class="we-field narrow">
              <span>性别</span>
              <select v-model="ch.gender" class="we-input">
                <option value="男">男</option>
                <option value="女">女</option>
                <option value="其他">其他</option>
              </select>
            </label>
            <label class="we-field narrow">
              <span>年龄</span>
              <input v-model.number="ch.age" class="we-input" type="number" min="1" max="120" />
            </label>
          </div>
          <label class="we-field">
            <span>身份 <em>最多 16 字</em></span>
            <input v-model="ch.rank" class="we-input" maxlength="16" placeholder="例如：船帮记账人" />
          </label>
          <label class="we-field">
            <span>角色背景 <em>20–300 字：他是谁、手里有什么、欠着什么</em></span>
            <textarea v-model="ch.background" class="we-textarea" rows="3" maxlength="300" placeholder="在船帮做了六年账……"></textarea>
          </label>
        </div>
        <button v-if="form.characters.length < 4" class="we-btn sm" type="button" @click="addCharacter">＋ 再加一个角色</button>
      </section>

      <div class="we-submit-row">
        <button class="we-btn primary big" :disabled="submitting" @click="submit">
          {{ submitting ? '正在生成使命并审核（约 10–40 秒）…' : (isEdit ? '保存并重新审核' : '提交创建') }}
        </button>
        <span class="we-hint">提交会为每个角色生成开局使命，并调用 AI 审核内容；每天最多 {{ limits.max_reviews_per_day }} 次审核。</span>
      </div>
    </template>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { customWorldAPI } from '@/api'

const route = useRoute()
const router = useRouter()
const worldId = computed(() => (route.params.id ? Number(route.params.id) : 0))
const isEdit = computed(() => !!worldId.value)

const loading = ref(true)
const submitting = ref(false)
const error = ref('')
const result = ref(null)
const limits = ref({ max_reviews_per_day: 5 })

const form = reactive({
  name: '',
  tagline: '',
  worldview: '',
  timelines: [{ name: '', desc: '', opening_scene: '' }],
  characters: [{ name: '', gender: '男', age: 25, rank: '', background: '' }]
})

const addTimeline = () => form.timelines.length < 3 && form.timelines.push({ name: '', desc: '', opening_scene: '' })
const addCharacter = () =>
  form.characters.length < 4 && form.characters.push({ name: '', gender: '男', age: 25, rank: '', background: '' })

const fillSample = () => {
  form.name = '潮汐城'
  form.tagline = '大潮来了，下层的人要往上搬'
  form.worldview =
    '故事发生在近未来的一座人工岛城。城市靠潮汐发电运转，街区按水位高低分成三层：上层是议会与商团，中层是工匠与船帮，下层是被潮水淹过一半的旧城。每逢大潮，下层居民要往上迁，带走能带走的东西。城里没有警察，只有各街区自己雇的巡夜人，规矩由「水位会」裁定。基调：悬疑、群像、带一点冷幽默，不写超自然。'
  form.timelines = [
    {
      name: '大潮之夜',
      desc: '十年一遇的大潮，水位超过旧城',
      opening_scene:
        '水已经漫过第三级石阶，巷口的灯被潮气糊成灰黄。你抱着一只没封口的木箱站在摆渡摊前，摊主正在收缆绳，说最后一趟只载住户不载箱子。身后传来巡夜人的哨声，有人在高处喊你的名字。'
    }
  ]
  form.characters = [
    {
      name: '沈渡',
      gender: '男',
      age: 28,
      rank: '船帮记账人',
      background: '在船帮做了六年账，替两任会长算过潮汐分成账，知道每一船货真正从哪来。人缘不坏，但没人把他当自己人。'
    }
  ]
}

const validate = () => {
  if (form.name.trim().length < 2) return '世界名至少 2 个字'
  if (form.worldview.trim().length < 50) return '世界观至少写 50 字，太短 AI 领会不了这个世界'
  for (const [i, tl] of form.timelines.entries()) {
    if (tl.name.trim().length < 2) return `时间节点 ${i + 1} 还缺名字`
    if (tl.opening_scene.trim().length < 30) return `时间节点 ${i + 1} 的开局场景至少 30 字`
  }
  for (const [i, ch] of form.characters.entries()) {
    if (!ch.name.trim()) return `角色 ${i + 1} 还缺姓名`
    if ((ch.background || '').trim().length < 20) return `角色 ${i + 1} 的背景至少 20 字`
  }
  return ''
}

const submit = async () => {
  error.value = ''
  result.value = null
  const bad = validate()
  if (bad) {
    error.value = bad
    return
  }
  submitting.value = true
  const payload = {
    name: form.name.trim(),
    tagline: form.tagline.trim(),
    worldview: form.worldview.trim(),
    timelines: form.timelines.map((t) => ({
      name: t.name.trim(),
      desc: (t.desc || '').trim(),
      opening_scene: t.opening_scene.trim()
    })),
    characters: form.characters.map((c) => ({
      name: c.name.trim(),
      gender: c.gender,
      age: Number(c.age) || 25,
      rank: (c.rank || '').trim(),
      background: c.background.trim()
    }))
  }
  try {
    const d = isEdit.value
      ? await customWorldAPI.update(worldId.value, payload)
      : await customWorldAPI.create(payload)
    const w = d.world || {}
    const ok = w.status === 'approved'
    result.value = { ok, message: d.message || '已提交', worldId: w.id, status: w.status }
    if (ok) setTimeout(() => router.push('/my-worlds'), 1200)
  } catch (e) {
    const detail = e?.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : (detail?.[0]?.msg ? `${detail[0].loc?.slice(-1)}: ${detail[0].msg}` : '提交失败，请检查填写内容')
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  try {
    const d = await customWorldAPI.list()
    if (d.limits) limits.value = d.limits
    if (isEdit.value) {
      const w = (d.worlds || []).find((x) => x.id === worldId.value)
      if (!w) {
        error.value = '世界不存在'
      } else {
        form.name = w.name || ''
        form.tagline = w.tagline || ''
        form.worldview = w.worldview || ''
        form.timelines = (w.timelines || []).map((t) => ({ name: t.name || '', desc: t.desc || '', opening_scene: t.opening_scene || '' }))
        form.characters = (w.characters || []).map((c) => ({
          name: c.name || '',
          gender: c.gender || '男',
          age: c.age || 25,
          rank: c.rank || '',
          background: c.background || ''
        }))
      }
    }
  } catch (e) {
    error.value = e?.response?.data?.detail || '加载失败'
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.we-page { max-width: 900px; margin: 0 auto; padding: 26px 16px 70px; color: #e8e6e3; }
.we-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
.we-head h1 { margin: 0 0 6px; font-size: 1.45rem; }
.we-sub { margin: 0; font-size: 0.85rem; line-height: 1.7; color: #a8a49e; max-width: 600px; }
.we-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 12px; }
.we-hint { font-size: 0.76rem; color: #8f8b85; line-height: 1.6; }
.we-card {
  margin-bottom: 14px;
  padding: 16px 16px 6px;
  border-radius: 14px;
  border: 1px solid rgba(255, 255, 255, 0.09);
  background: rgba(255, 255, 255, 0.035);
}
.we-card h2 { margin: 0 0 12px; font-size: 1.02rem; display: flex; align-items: baseline; gap: 8px; }
.we-count { font-style: normal; font-size: 0.76rem; font-weight: 400; color: #8f8b85; }
.we-field { display: block; margin-bottom: 14px; }
.we-field > span { display: block; margin-bottom: 6px; font-size: 0.84rem; color: #cdc9c3; }
.we-field em { font-style: normal; font-size: 0.72rem; color: #8f8b85; margin-left: 6px; }
.we-input, .we-textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 9px 11px;
  border-radius: 9px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(0, 0, 0, 0.28);
  color: #f2efe9;
  font-size: 0.9rem;
  font-family: inherit;
}
.we-textarea { resize: vertical; line-height: 1.7; }
.we-row { display: flex; gap: 10px; flex-wrap: wrap; }
.we-row .we-field { flex: 1; min-width: 150px; }
.we-row .we-field.narrow { flex: 0 0 100px; min-width: 90px; }
.we-item {
  padding: 12px;
  margin-bottom: 12px;
  border-radius: 12px;
  border: 1px dashed rgba(255, 255, 255, 0.14);
}
.we-item-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 0.86rem; }
.we-btn {
  display: inline-block;
  padding: 8px 14px;
  border-radius: 9px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  background: transparent;
  color: #e8e6e3;
  font-size: 0.85rem;
  text-decoration: none;
  cursor: pointer;
}
.we-btn.sm { padding: 5px 10px; font-size: 0.78rem; }
.we-btn.big { padding: 11px 22px; font-size: 0.95rem; }
.we-btn.primary { border-color: rgba(240, 192, 64, 0.55); background: rgba(240, 192, 64, 0.2); color: #ffd479; }
.we-btn.ghost { color: #a8a49e; }
.we-btn.danger { color: #ff8a80; border-color: rgba(255, 138, 128, 0.35); }
.we-btn:disabled { opacity: 0.55; cursor: default; }
.we-submit-row { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; margin-top: 8px; }
.we-alert {
  margin-bottom: 12px;
  padding: 11px 14px;
  border-radius: 10px;
  font-size: 0.86rem;
  line-height: 1.7;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(255, 255, 255, 0.05);
}
.we-alert.bad { border-color: rgba(255, 138, 128, 0.45); color: #ffb4ad; }
.we-alert.good { border-color: rgba(139, 209, 124, 0.45); color: #a6e39a; }
.we-result-actions { display: flex; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
.we-note { padding: 30px 0; text-align: center; color: #a8a49e; font-size: 0.88rem; }
</style>

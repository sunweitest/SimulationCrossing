<template>
  <div v-if="open" class="wr-mask" @click.self="close">
    <div class="wr-card">
      <header class="wr-head">
        <div>
          <h3>世界评价 · {{ worldName }}</h3>
          <p class="wr-sub">
            <template v-if="count">
              <strong class="wr-avg">{{ avgText }}</strong> / 10
              <span>· {{ count }} 条评价{{ ratedCount ? `（${ratedCount} 人打分）` : '' }}</span>
            </template>
            <span v-else>还没有人评价，来当第一个吧</span>
          </p>
        </div>
        <button class="wr-x" type="button" @click="close">✕</button>
      </header>

      <div class="wr-body">
        <p v-if="loading" class="wr-note">加载中…</p>
        <p v-else-if="error" class="wr-note bad">{{ error }}</p>

        <template v-else>
          <!-- 我的评价 -->
          <section class="wr-form">
            <template v-if="isLoggedIn">
              <h4>{{ mine ? '修改我的评价' : '写评价 / 打分' }}</h4>
              <div class="wr-ratings">
                <button
                  v-for="n in 10"
                  :key="n"
                  type="button"
                  class="wr-rating"
                  :class="{ active: form.rating === n }"
                  @click="form.rating = form.rating === n ? null : n"
                >{{ n }}</button>
                <button
                  type="button"
                  class="wr-rating none"
                  :class="{ active: form.rating === null }"
                  @click="form.rating = null"
                >不打分</button>
              </div>
              <p class="wr-hint">评分 1–10 分（点数字选中，可不打分只写评语）；每个世界每人一条，可随时修改。</p>
              <textarea
                v-model="form.content"
                class="wr-text"
                rows="3"
                maxlength="200"
                placeholder="这个世界哪里吸引你？开局、角色、选项、节奏……说点具体的"
              ></textarea>
              <div class="wr-form-foot">
                <span class="wr-count">{{ form.content.length }}/200</span>
                <div class="wr-form-btns">
                  <button v-if="mine" type="button" class="wr-btn danger sm" :disabled="busy" @click="removeMine">删除</button>
                  <button type="button" class="wr-btn primary" :disabled="busy || !form.content.trim()" @click="submit">
                    {{ busy ? '提交中…' : (mine ? '保存修改' : '发布评价') }}
                  </button>
                </div>
              </div>
              <p v-if="formMsg" class="wr-note bad">{{ formMsg }}</p>
            </template>
            <template v-else>
              <p class="wr-note">
                登录后可以打分和写评价。
                <button type="button" class="wr-link" @click="goLogin">去登录 →</button>
              </p>
            </template>
          </section>

          <!-- 评价列表 -->
          <section class="wr-list">
            <p v-if="!reviews.length" class="wr-note">还没有评价。</p>
            <article v-for="r in reviews" :key="r.id" class="wr-item" :class="{ mine: r.is_mine }">
              <div class="wr-item-head">
                <span class="wr-who">
                  {{ r.display }}
                  <em v-if="r.is_mine">我的评价</em>
                </span>
                <span class="wr-score">
                  <template v-if="r.rating">{{ r.rating }}<small>/10</small></template>
                  <template v-else>未打分</template>
                </span>
              </div>
              <p class="wr-content">{{ r.content }}</p>
              <p class="wr-time">{{ fmt(r.updated_at || r.created_at) }}</p>
            </article>
          </section>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch } from 'vue'
import { useRouter } from 'vue-router'
import { reviewAPI } from '@/api'
import { useAuthStore } from '@/stores/auth'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  worldType: { type: String, default: 'official' },
  worldRef: { type: String, default: '' },
  worldName: { type: String, default: '' }
})
const emit = defineEmits(['update:modelValue', 'updated'])

const router = useRouter()
const authStore = useAuthStore()
const isLoggedIn = computed(() => authStore.isAuthenticated)

const open = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

const loading = ref(false)
const busy = ref(false)
const error = ref('')
const formMsg = ref('')
const avg = ref(null)
const count = ref(0)
const ratedCount = ref(0)
const reviews = ref([])
const mine = ref(null)
const form = reactive({ rating: null, content: '' })

const avgText = computed(() => (avg.value == null ? '暂无' : Number(avg.value).toFixed(1)))

const fmt = (s) => (s ? s.slice(0, 16).replace('T', ' ') : '')

const close = () => { open.value = false }

const goLogin = () => {
  router.push(`/login?redirect=${encodeURIComponent(window.location.pathname)}`)
}

const apply = (d) => {
  avg.value = d.avg
  count.value = d.count || 0
  ratedCount.value = d.rated_count || 0
  reviews.value = d.reviews || []
  mine.value = d.mine || null
  if (d.mine) {
    form.rating = d.mine.rating
    form.content = d.mine.content
  } else {
    form.rating = null
    form.content = ''
  }
}

const load = async () => {
  loading.value = true
  error.value = ''
  formMsg.value = ''
  try {
    const d = await reviewAPI.list(props.worldType, props.worldRef)
    apply(d)
  } catch (e) {
    error.value = e?.response?.data?.detail || '评价加载失败'
  } finally {
    loading.value = false
  }
}

const submit = async () => {
  const content = form.content.trim()
  if (!content) return
  busy.value = true
  formMsg.value = ''
  try {
    const d = await reviewAPI.submit({
      world_type: props.worldType,
      world_ref: props.worldRef,
      rating: form.rating,
      content
    })
    apply(d)
    emit('updated', { avg: d.avg, count: d.count })
  } catch (e) {
    formMsg.value = e?.response?.data?.detail || '提交失败，请稍后再试'
  } finally {
    busy.value = false
  }
}

const removeMine = async () => {
  if (!window.confirm('删除你对这个世界的评价？')) return
  busy.value = true
  formMsg.value = ''
  try {
    const d = await reviewAPI.remove(props.worldType, props.worldRef)
    apply(d)
    emit('updated', { avg: d.avg, count: d.count })
  } catch (e) {
    formMsg.value = e?.response?.data?.detail || '删除失败'
  } finally {
    busy.value = false
  }
}

watch(
  () => props.modelValue,
  (v) => { if (v) load() }
)
</script>

<style scoped>
.wr-mask {
  position: fixed;
  inset: 0;
  z-index: 2000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  background: rgba(6, 7, 10, 0.72);
  backdrop-filter: blur(4px);
}
.wr-card {
  width: min(580px, 100%);
  max-height: 86vh;
  display: flex;
  flex-direction: column;
  border-radius: 16px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: #15161a;
  color: #e8e6e3;
  overflow: hidden;
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.55);
}
.wr-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
  padding: 14px 16px 10px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}
.wr-head h3 { margin: 0 0 4px; font-size: 1rem; color: #f5f2ec; }
.wr-sub { margin: 0; font-size: 0.8rem; color: #a8a49e; }
.wr-avg { font-size: 1.25rem; color: #ffd479; }
.wr-x {
  flex: 0 0 auto;
  width: 30px; height: 30px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: transparent;
  color: #a8a49e;
  cursor: pointer;
}
.wr-body { padding: 12px 16px 16px; overflow-y: auto; }
.wr-note { margin: 8px 0; font-size: 0.84rem; color: #a8a49e; line-height: 1.7; }
.wr-note.bad { color: #ff9b93; }
.wr-link { border: 0; background: transparent; color: #ffd479; cursor: pointer; font-size: 0.84rem; padding: 0; }
.wr-form { padding-bottom: 12px; border-bottom: 1px dashed rgba(255, 255, 255, 0.12); margin-bottom: 10px; }
.wr-form h4 { margin: 0 0 8px; font-size: 0.86rem; color: #f0e6d3; }
.wr-ratings { display: flex; flex-wrap: wrap; gap: 6px; }
.wr-rating {
  width: 38px; height: 34px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: rgba(255, 255, 255, 0.04);
  color: #cdc9c3;
  font-size: 0.86rem;
  cursor: pointer;
}
.wr-rating.none { width: auto; padding: 0 10px; font-size: 0.78rem; }
.wr-rating.active {
  border-color: rgba(240, 192, 64, 0.75);
  background: rgba(240, 192, 64, 0.22);
  color: #ffd479;
}
.wr-hint { margin: 6px 0 8px; font-size: 0.72rem; color: #8f8b85; line-height: 1.6; }
.wr-text {
  width: 100%;
  box-sizing: border-box;
  padding: 9px 11px;
  border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(0, 0, 0, 0.3);
  color: #f2efe9;
  font-size: 0.86rem;
  font-family: inherit;
  line-height: 1.7;
  resize: vertical;
}
.wr-form-foot { display: flex; justify-content: space-between; align-items: center; margin-top: 8px; gap: 8px; }
.wr-count { font-size: 0.72rem; color: #8f8b85; }
.wr-form-btns { display: flex; gap: 8px; }
.wr-btn {
  padding: 8px 16px;
  border-radius: 9px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  background: transparent;
  color: #e8e6e3;
  font-size: 0.84rem;
  cursor: pointer;
}
.wr-btn.sm { padding: 6px 10px; font-size: 0.78rem; }
.wr-btn.primary { border-color: rgba(240, 192, 64, 0.6); background: rgba(240, 192, 64, 0.2); color: #ffd479; }
.wr-btn.danger { color: #ff8a80; border-color: rgba(255, 138, 128, 0.35); }
.wr-btn:disabled { opacity: 0.5; cursor: default; }
.wr-item {
  padding: 10px 0;
  border-bottom: 1px solid rgba(255, 255, 255, 0.06);
}
.wr-item.mine { background: rgba(240, 192, 64, 0.05); border-radius: 8px; padding: 10px 8px; }
.wr-item-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.wr-who { font-size: 0.82rem; color: #f0e6d3; }
.wr-who em { font-style: normal; margin-left: 6px; font-size: 0.68rem; color: #ffd479; border: 1px solid rgba(240, 192, 64, 0.4); border-radius: 999px; padding: 1px 6px; }
.wr-score { font-size: 0.86rem; color: #ffd479; white-space: nowrap; }
.wr-score small { font-size: 0.68rem; color: #8f8b85; margin-left: 2px; }
.wr-content { margin: 6px 0 4px; font-size: 0.86rem; line-height: 1.75; color: #cdc9c3; white-space: pre-wrap; word-break: break-word; }
.wr-time { margin: 0; font-size: 0.7rem; color: #7d7973; }
</style>

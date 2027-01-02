<template>
  <div class="pricing-page">
    <div class="pricing-shell">
      <router-link to="/character-create" class="back">← 返回游戏</router-link>

      <header class="head">
        <h1>定价</h1>
        <p class="order-hint">
          选套餐 → 支付宝/微信扫码付款 → 上传「付款成功」截图 → 作者核对后开通，通常当天生效。付款金额请与所选套餐一致。
        
        <p class="pricing-note-extra">娱乐模式下，积分可兑换行动次数：50 积分 = 本局 1 次行动，每人每天最多 10 次，仅限当前娱乐存档（战役与专业模式不支持兑换）。</p>
        <p class="pricing-note-extra">专业模式（三国演义灰度）按 agent 行动次数扣次：一回合通常 3–6 次，降级时只扣 1 次，详见《服务条款》。</p></p>
        <p class="sub">
          这不是订阅制小说，是每一次 AI 生成都要付钱的服务。所以价格按真实成本定，而不是按章节卖。
        </p>
      </header>

      <section class="plans">
        <article
          v-for="plan in PLANS"
          :key="plan.id"
          :class="['plan', { featured: plan.highlight, free: plan.id === 'free' }]"
        >
          <div class="plan-head">
            <span class="plan-name">{{ plan.name }}</span>
            <span v-if="plan.highlight" class="plan-badge">最多人选</span>
          </div>
          <p class="plan-price">
            <span class="currency">¥</span>{{ plan.price }}<span class="unit">{{ plan.unit }}</span>
          </p>
          <p class="plan-tag">{{ plan.tag }}</p>
          <ul class="plan-quota">
            <li v-for="(q, i) in plan.quota" :key="i">{{ q }}</li>
          </ul>
          <p class="plan-note">{{ plan.note }}</p>
          <router-link v-if="plan.id === 'free'" to="/character-create" class="plan-cta ghost-cta">
            {{ plan.cta }}
          </router-link>
          <button v-else class="plan-cta" @click="openPay(plan)">
            {{ plan.cta }}
          </button>
        </article>
      </section>

      <section class="faq">
        <h2>常见问题</h2>
        <details v-for="(item, i) in PRICING_FAQ" :key="i" class="faq-item">
          <summary>{{ item.q }}</summary>
          <p>{{ item.a }}</p>
        </details>
      </section>

      <section ref="panelEl" v-if="selected" class="pay-panel">
        <h2>开通「{{ selected.name }}」 · ¥{{ amountOf(selected) }}</h2>
        <p class="pay-step">① 扫码付 ¥{{ amountOf(selected) }}　② 上传「付款成功」截图　③ 作者核对后开通，通常当天生效</p>

        <div class="pay-tabs">
          <button
            v-for="m in methods"
            :key="m.id"
            :class="['pay-tab', { active: method === m.id }]"
            @click="method = m.id; wechatMissing = false"
          >{{ m.name }}</button>
        </div>

        <div class="qr-box">
          <img
            v-if="qrOf(method) && !wechatMissing"
            :src="qrOf(method)"
            :alt="method + ' 收款码'"
            @error="wechatMissing = true"
          />
          <p v-if="wechatMissing" class="qr-missing">这个收款码还没配好，先换另一种，或加作者 QQ 付款后把截图补给作者。</p>
        </div>

        <div class="pay-form">
          <label class="file-row">
            <span class="file-label">付款截图</span>
            <input type="file" accept="image/*" @change="onFile" />
            <em v-if="file" class="file-name">{{ file.name }}</em>
          </label>
          <input
            v-model="note"
            class="note-input"
            type="text"
            maxlength="80"
            placeholder="备注（可选）：付款账号尾号 / 付款时间，方便核对"
          />
          <button class="submit-btn" :disabled="submitting" @click="submit">
            {{ submitting ? '提交中…' : '提交审核' }}
          </button>
        </div>

        <p v-if="!auth.isAuthenticated" class="pay-login">
          <router-link :to="{ path: '/login', query: { redirect: '/pricing' } }">登录</router-link>
          之后再提交，订单才能对应到你的账号
        </p>
        <p v-if="error" class="pay-error">{{ error }}</p>
        <p v-if="okMsg" class="pay-ok">{{ okMsg }}</p>
      </section>

      <section class="my-orders" v-if="auth.isAuthenticated">
        <h2>我的订单</h2>
        <p v-if="loadingOrders" class="order-empty">加载中…</p>
        <p v-else-if="!orders.length" class="order-empty">还没有提交过订单。</p>
        <ul v-else class="order-list">
          <li v-for="o in orders" :key="o.id" class="order-item">
            <span class="oi-plan">{{ o.plan_name }} · ¥{{ o.amount }}</span>
            <span class="oi-meta">{{ o.method_name }} · {{ (o.created_at || '').slice(5, 16).replace('T', ' ') }}</span>
            <span :class="['oi-status', o.status]">{{ orderStatus(o.status) }}</span>
            <span v-if="o.admin_note" class="oi-note">{{ o.admin_note }}</span>
          </li>
        </ul>
        <p class="order-tip">审核通过后会员直接加到账号上，对局页右上角的次数会变成「不限次数」。</p>
      </section>

      <nav class="legal-nav">
        <router-link to="/terms">服务条款</router-link>
        <span>·</span>
        <router-link to="/refund">退款政策</router-link>
        <span>·</span>
        <router-link to="/privacy">隐私政策</router-link>
      </nav>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { PLANS, PRICING_FAQ } from '@/content/pricing'
import { paymentAPI } from '@/api'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const route = useRoute()

const serverPlans = ref([])
const methods = ref([])
const selected = ref(null)
const method = ref('alipay')
const file = ref(null)
const note = ref('')
const submitting = ref(false)
const error = ref('')
const okMsg = ref('')
const orders = ref([])
const loadingOrders = ref(false)
const wechatMissing = ref(false)
const panelEl = ref(null)

// 金额以服务端套餐表为准（前端 PLANS 只用来排版）；拿不到就退回本地价格
const amountOf = (plan) => {
  const s = serverPlans.value.find((p) => p.id === plan.id)
  return s ? s.amount : Number(plan.price)
}

const qrOf = (m) => {
  const found = methods.value.find((x) => x.id === m)
  return found ? found.qr : ''
}

const orderStatus = (s) => ({ pending: '待审核', approved: '已开通', rejected: '已驳回' }[s] || s)

async function loadPlans() {
  try {
    const d = await paymentAPI.plans()
    serverPlans.value = d.plans || []
    methods.value = d.methods || []
    if (methods.value.length && !methods.value.some((m) => m.id === method.value)) {
      method.value = methods.value[0].id
    }
  } catch (e) {
    methods.value = [
      { id: 'alipay', name: '支付宝', qr: '/images/pay/alipay.webp' },
      { id: 'wechat', name: '微信支付', qr: '/images/pay/wechat.webp' }
    ]
  }
}

async function loadOrders() {
  if (!auth.isAuthenticated) { orders.value = []; return }
  loadingOrders.value = true
  try {
    orders.value = (await paymentAPI.myOrders()).orders || []
  } catch (e) {
    orders.value = []
  } finally {
    loadingOrders.value = false
  }
}

function openPay(plan) {
  selected.value = plan
  error.value = ''
  okMsg.value = ''
  file.value = null
  note.value = ''
  wechatMissing.value = false
  setTimeout(() => panelEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 30)
}

function onFile(e) {
  const f = e.target.files?.[0]
  file.value = f || null
  error.value = ''
}

async function submit() {
  if (!auth.isAuthenticated) {
    error.value = '请先登录再提交，订单才能对应到你的账号'
    return
  }
  if (!selected.value) return
  if (!file.value) {
    error.value = '请选择「付款成功」的截图'
    return
  }
  submitting.value = true
  error.value = ''
  okMsg.value = ''
  try {
    const fd = new FormData()
    fd.append('plan', selected.value.id)
    fd.append('method', method.value)
    fd.append('payer_note', note.value || '')
    fd.append('screenshot', file.value)
    const res = await paymentAPI.createOrder(fd)
    okMsg.value = res.message || '已提交，等作者审核'
    file.value = null
    note.value = ''
    await loadOrders()
  } catch (e) {
    error.value = e?.response?.data?.detail || '提交失败，请稍后再试'
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  await loadPlans()
  await loadOrders()
  const want = route.query.plan
  if (want) {
    const p = PLANS.find((x) => x.id === String(want))
    if (p) openPay(p)
  }
})
</script>

<style scoped>
.pricing-page {
  min-height: 100vh;
  padding: 28px 16px 48px;
  background: linear-gradient(180deg, #fffdf6 0%, #f7f1e3 100%);
  color: #2f2a22;
}

.pricing-shell {
  max-width: 980px;
  margin: 0 auto;
}

.back {
  display: inline-block;
  margin-bottom: 18px;
  font-size: 0.86rem;
  color: #8a6d2f;
  text-decoration: none;
}

.head {
  text-align: center;
  margin-bottom: 26px;
}

.order-hint {
  margin: 10px auto 0;
  max-width: 620px;
  font-size: 13px;
  line-height: 1.8;
  color: rgba(240, 230, 211, 0.62);
}

.head h1 {
  margin: 0 0 10px;
  font-size: 1.8rem;
  letter-spacing: 0.08em;
}

.sub {
  max-width: 620px;
  margin: 0 auto;
  line-height: 1.7;
  font-size: 0.92rem;
  color: #6b6153;
}

.plans {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 14px;
}

.plan {
  display: flex;
  flex-direction: column;
  padding: 18px 16px;
  border: 1px solid rgba(212, 175, 55, 0.35);
  border-radius: 14px;
  background: #fffef9;
  box-shadow: 0 2px 10px rgba(120, 95, 40, 0.06);
}

.plan.featured {
  border-color: #c9a227;
  box-shadow: 0 6px 22px rgba(201, 162, 39, 0.18);
  transform: translateY(-4px);
}

.plan.free {
  background: #fbf8ef;
}

.plan-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.plan-name {
  font-weight: 600;
  letter-spacing: 0.06em;
}

.plan-badge {
  padding: 2px 8px;
  border-radius: 999px;
  background: #c9a227;
  color: #fff;
  font-size: 0.7rem;
}

.plan-price {
  margin: 0 0 6px;
  font-size: 2rem;
  font-weight: 700;
  color: #8a6d2f;
  line-height: 1.1;
}

.currency {
  font-size: 1rem;
  margin-right: 2px;
}

.unit {
  margin-left: 4px;
  font-size: 0.8rem;
  font-weight: 400;
  color: #8a8578;
}

.plan-tag {
  margin: 0 0 12px;
  font-size: 0.82rem;
  color: #6b6153;
  min-height: 1.6em;
}

.plan-quota {
  margin: 0 0 10px;
  padding: 0;
  list-style: none;
  font-size: 0.85rem;
  line-height: 1.9;
}

.plan-quota li::before {
  content: '·';
  margin-right: 6px;
  color: #c9a227;
}

.plan-note {
  margin: auto 0 14px;
  font-size: 0.76rem;
  line-height: 1.6;
  color: #8a8578;
}

.plan-cta {
  padding: 10px 0;
  border: none;
  border-radius: 999px;
  background: #8a6d2f;
  color: #fff;
  font-size: 0.88rem;
  cursor: pointer;
}

.plan-cta:hover {
  background: #6f5624;
}

.plan.featured .plan-cta {
  background: #c9a227;
  color: #2b2417;
  font-weight: 600;
}

.plan.featured .plan-cta:hover {
  background: #b8911f;
}

.plan-cta.ghost-cta {
  display: block;
  text-align: center;
  text-decoration: none;
  background: transparent;
  border: 1px solid rgba(138, 109, 47, 0.45);
  color: #8a6d2f;
}

.faq,
.contact {
  margin-top: 34px;
}

.faq h2,
.contact h2 {
  margin: 0 0 12px;
  font-size: 1.06rem;
  letter-spacing: 0.04em;
}

.contact p {
  margin: 0 0 10px;
  font-size: 0.9rem;
  line-height: 1.8;
  color: #4a4338;
}

.faq-item {
  padding: 12px 0;
  border-bottom: 1px solid rgba(212, 175, 55, 0.22);
}

.faq-item summary {
  cursor: pointer;
  font-size: 0.92rem;
  color: #2f2a22;
}

.faq-item p {
  margin: 10px 0 0;
  font-size: 0.86rem;
  line-height: 1.8;
  color: #6b6153;
}

.contact-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin: 12px 0 8px;
}

.qq {
  padding: 6px 12px;
  border-radius: 8px;
  background: #fff8e5;
  border: 1px dashed #c9a227;
  font-family: 'SFMono-Regular', Consolas, monospace;
  font-size: 1rem;
  letter-spacing: 0.08em;
}

.btn {
  padding: 8px 16px;
  border: none;
  border-radius: 999px;
  background: #8a6d2f;
  color: #fff;
  font-size: 0.85rem;
  cursor: pointer;
  text-decoration: none;
}

.btn.ghost {
  background: transparent;
  border: 1px solid rgba(138, 109, 47, 0.5);
  color: #8a6d2f;
}

.contact-tip {
  font-size: 0.8rem;
  color: #8a8578;
}

.legal-nav {
  display: flex;
  justify-content: center;
  gap: 8px;
  margin-top: 30px;
  font-size: 0.82rem;
  color: #8a8578;
}

.legal-nav a {
  color: #8a6d2f;
  text-decoration: none;
}

@media (max-width: 860px) {
  .plans {
    grid-template-columns: repeat(2, 1fr);
  }
}

@media (max-width: 520px) {
  .plans {
    grid-template-columns: 1fr;
  }

  .plan.featured {
    transform: none;
  }
}

/* ===== 扫码付款 + 我的订单 ===== */
.pay-panel {
  margin-top: 34px;
  padding: 20px 18px 18px;
  border: 1px solid rgba(201, 162, 39, 0.45);
  border-radius: 16px;
  background: #fffdf4;
  box-shadow: 0 8px 26px rgba(160, 128, 50, 0.1);
}

.pay-panel h2 {
  margin: 0 0 6px;
  font-size: 1.08rem;
  letter-spacing: 0.04em;
}

.pay-step {
  margin: 0 0 14px;
  font-size: 0.82rem;
  line-height: 1.7;
  color: #6b6153;
}

.pay-tabs {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
}

.pay-tab {
  padding: 7px 16px;
  border: 1px solid rgba(138, 109, 47, 0.35);
  border-radius: 999px;
  background: transparent;
  color: #8a6d2f;
  font-size: 0.84rem;
  cursor: pointer;
}

.pay-tab.active {
  background: #8a6d2f;
  border-color: #8a6d2f;
  color: #fff;
}

.qr-box {
  display: flex;
  justify-content: center;
  padding: 12px;
  margin-bottom: 14px;
  border-radius: 12px;
  background: #fff;
  border: 1px dashed rgba(138, 109, 47, 0.3);
}

.qr-box img {
  width: min(300px, 72vw);
  height: auto;
  display: block;
  border-radius: 8px;
}

.qr-missing {
  margin: 18px 0;
  font-size: 0.85rem;
  color: #a4522c;
  text-align: center;
  line-height: 1.7;
}

.pay-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.file-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 0.85rem;
  color: #4a4338;
}

.file-label {
  padding: 4px 10px;
  border-radius: 8px;
  background: #f3ead3;
  color: #8a6d2f;
}

.file-name {
  font-style: normal;
  font-size: 0.78rem;
  color: #8a8578;
  word-break: break-all;
}

.note-input {
  padding: 9px 12px;
  border: 1px solid rgba(138, 109, 47, 0.3);
  border-radius: 10px;
  background: #fff;
  font-size: 0.86rem;
  color: #2f2a22;
}

.note-input:focus {
  outline: none;
  border-color: #c9a227;
}

.submit-btn {
  padding: 11px 0;
  border: none;
  border-radius: 999px;
  background: #c9a227;
  color: #2b2417;
  font-size: 0.92rem;
  font-weight: 600;
  cursor: pointer;
}

.submit-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.pay-login,
.pay-error,
.pay-ok {
  margin: 10px 0 0;
  font-size: 0.84rem;
  line-height: 1.7;
}

.pay-login { color: #8a6d2f; }
.pay-login a { color: #8a6d2f; font-weight: 600; }
.pay-error { color: #b1361f; }
.pay-ok { color: #2f7a3c; }

.my-orders {
  margin-top: 30px;
}

.my-orders h2 {
  margin: 0 0 12px;
  font-size: 1.06rem;
  letter-spacing: 0.04em;
}

.order-empty {
  margin: 0;
  font-size: 0.86rem;
  color: #8a8578;
}

.order-list {
  margin: 0;
  padding: 0;
  list-style: none;
  border-top: 1px solid rgba(212, 175, 55, 0.25);
}

.order-item {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 10px 2px;
  border-bottom: 1px solid rgba(212, 175, 55, 0.18);
  font-size: 0.85rem;
}

.oi-plan { font-weight: 600; }
.oi-meta { color: #8a8578; font-size: 0.8rem; }

.oi-status {
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 0.76rem;
  background: #f0e9d6;
  color: #8a6d2f;
}

.oi-status.approved { background: #e4f2e2; color: #2f7a3c; }
.oi-status.rejected { background: #fbe6e1; color: #b1361f; }

.oi-note {
  flex-basis: 100%;
  font-size: 0.78rem;
  color: #8a8578;
}

.order-tip {
  margin: 10px 0 0;
  font-size: 0.78rem;
  color: #8a8578;
}
</style>

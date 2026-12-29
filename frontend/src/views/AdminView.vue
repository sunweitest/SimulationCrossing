<template>
  <div class="admin-page">
    <!-- 密钥门控 -->
    <div v-if="!authenticated" class="gate-overlay">
      <div class="gate-card">
        <h1>🔧 管理后台</h1>
        <p class="gate-desc">请输入管理密钥以访问后台功能</p>
        <div class="gate-row">
          <input
            v-model="adminKey"
            type="password"
            class="input"
            placeholder="管理密钥"
            @keyup.enter="authenticate"
          />
          <button class="btn btn-primary" @click="authenticate" :disabled="authenticating">
            {{ authenticating ? '验证中...' : '进入' }}
          </button>
        </div>
        <div v-if="gateError" class="error-message">{{ gateError }}</div>
      </div>
    </div>

    <!-- 管理内容 -->
    <template v-if="authenticated">
      <!-- 顶部栏 -->
      <div class="top-bar">
        <h1>🔧 管理后台</h1>
        <div class="tab-nav">
          <button :class="['tab-btn', { active: activeTab === 'users' }]" @click="activeTab = 'users'">用户管理</button>
          <button :class="['tab-btn', { active: activeTab === 'active' }]" @click="openActiveTab">活跃用户</button>
          <button :class="['tab-btn', { active: activeTab === 'obs' }]" @click="activeTab = 'obs'">可观测性</button>
          <button :class="['tab-btn', { active: activeTab === 'novels' }]" @click="activeTab = 'novels'">小说/时间线</button>
          <button :class="['tab-btn', { active: activeTab === 'characters' }]" @click="activeTab = 'characters'">角色管理</button>
          <button :class="['tab-btn', { active: activeTab === 'payments' }]" @click="openPaymentsTab">
            支付审核
            <span v-if="payStats.pending" class="tab-badge">{{ payStats.pending }}</span>
          </button>
          <button :class="['tab-btn', { active: activeTab === 'cworlds' }]" @click="openCwTab">
            自定义世界
            <span v-if="cwStats.pending_review" class="tab-badge">{{ cwStats.pending_review }}</span>
          </button>
          <button :class="['tab-btn', { active: activeTab === 'reviews' }]" @click="openArTab">评价管理</button>
        </div>
        <router-link to="/character-create" class="back-link">← 返回</router-link>
      </div>

      <!-- 消息提示 -->
      <div v-if="message" :class="messageType === 'error' ? 'toast toast-error' : 'toast toast-success'">{{ message }}</div>


      <!-- 可观测性 -->
      <section v-if="activeTab === 'obs'" class="obs-panel">
        <div class="obs-metrics" v-if="metrics">
          <div class="obs-card"><span>HTTP 总请求</span><strong>{{ metrics.http.total }}</strong></div>
          <div class="obs-card"><span>5xx</span><strong>{{ metrics.http['5xx'] }}</strong></div>
          <div class="obs-card"><span>慢请求(&gt;3s)</span><strong>{{ metrics.http.slow_3s }}</strong></div>
          <div class="obs-card"><span>p95 延迟</span><strong>{{ metrics.http.latency_ms.p95 }} ms</strong></div>
          <div class="obs-card"><span>LLM 24h 调用</span><strong>{{ metrics.llm_24h.calls }}</strong></div>
          <div class="obs-card"><span>LLM 失败</span><strong>{{ metrics.llm_24h.failed }}</strong></div>
          <div class="obs-card"><span>LLM p95</span><strong>{{ metrics.llm_24h.p95_ms }} ms</strong></div>
          <div class="obs-card"><span>tokens in/out</span><strong>{{ metrics.llm_24h.prompt_tokens }}/{{ metrics.llm_24h.completion_tokens }}</strong></div>
        </div>
        <div class="obs-search">
          <input v-model="obsSessionId" class="input" placeholder="输入存档 ID（如 1064）" @keyup.enter="loadTrace" />
          <button class="btn btn-primary" @click="loadTrace" :disabled="obsLoading">{{ obsLoading ? '查询中…' : '查全链路' }}</button>
          <button class="btn btn-secondary" @click="loadMetrics">刷新指标</button>
        </div>
        <p v-if="obsError" class="error-message">{{ obsError }}</p>

        <template v-if="trace">
          <div class="obs-session">
            <strong>#{{ trace.session.id }} {{ trace.session.character }}</strong>
            <span>{{ trace.session.novel }} · {{ trace.session.timeline }} · {{ trace.session.mode }}</span>
            <span>摘要回合 {{ trace.session.summary_turn_count }} · 死局账本 {{ (trace.session.campaign_state && trace.session.campaign_state.absent) ? trace.session.campaign_state.absent.join(',') : '—' }}</span>
          </div>

          <h3>回合（{{ trace.turns.length }}）</h3>
          <div class="obs-turn" v-for="t in trace.turns" :key="t.turn_index">
            <div class="obs-turn-head">
              <span>T{{ t.turn_index }}</span>
              <span v-if="t.created_at" class="turn-time">{{ fmtTurnTime(t.created_at) }}</span>
              <em>{{ t.action || '开局' }}</em>
            </div>
            <p>{{ (t.scene || '').slice(0, 160) }}</p>
          </div>

          <h3>模型调用（{{ trace.llm_calls.length }}）</h3>
          <div class="obs-call" v-for="c in trace.llm_calls" :key="c.id">
            <div class="obs-call-head" @click="toggleCall(c.id)">
              <span class="obs-stage" :class="c.ok ? '' : 'bad'">{{ c.stage }}</span>
              <span class="obs-trace">{{ c.trace_id }}</span>
              <span>{{ c.latency_ms }}ms</span>
              <span>{{ c.prompt_tokens }}/{{ c.completion_tokens }}</span>
              <span v-if="!c.ok" class="bad">{{ c.error }}</span>
            </div>
            <pre v-if="expandedCall === c.id" class="obs-pre">{{ c.prompt }}

--- 响应 ---
{{ c.response }}</pre>
          </div>
        </template>
      </section>

      <!-- 活跃用户趋势（含未登录游客） -->
      <section v-if="activeTab === 'active'" class="active-panel">
        <div class="active-toolbar">
          <button
            v-for="r in ACTIVE_RANGES"
            :key="r.id"
            :class="['pay-filter', { active: activeRange === r.id }]"
            @click="loadActive(r.id)"
          >
            {{ r.label }}
          </button>
          <button class="pay-filter" @click="loadActive(activeRange)" :disabled="activeLoading">
            {{ activeLoading ? '加载中…' : '刷新' }}
          </button>
        </div>

        <template v-if="activeData">
          <div class="active-cards">
            <div class="active-card">
              <span>今日活跃</span>
              <strong>{{ activeData.summary.today.total }}</strong>
              <em>登录 {{ activeData.summary.today.registered }} · 游客 {{ activeData.summary.today.guests }}</em>
            </div>
            <div class="active-card">
              <span>昨日活跃</span>
              <strong>{{ activeData.summary.yesterday.total }}</strong>
              <em>登录 {{ activeData.summary.yesterday.registered }} · 游客 {{ activeData.summary.yesterday.guests }}</em>
            </div>
            <div class="active-card">
              <span>近 7 日日均</span>
              <strong>{{ activeData.summary.avg_7d }}</strong>
              <em>按自然日</em>
            </div>
            <div class="active-card">
              <span>近 30 日日均</span>
              <strong>{{ activeData.summary.avg_30d }}</strong>
              <em>峰值 {{ activeData.summary.peak_30d.total }}（{{ activeData.summary.peak_30d.date.slice(5) }}）</em>
            </div>
          </div>

          <div class="active-chart-box">
            <div class="active-chart-head">
              <strong>{{ activeRange === 'today' ? '今日分时活跃（0–23 时）' : activeRange === '7d' ? '近 7 日活跃' : '近 30 日活跃' }}</strong>
              <span class="chart-sub">单位：人 / 每桶去重</span>
            </div>
            <svg :viewBox="`0 0 ${CHART.w} ${CHART.h}`" class="chart-svg" preserveAspectRatio="xMidYMid meet">
              <g v-for="tk in chart.ticks" :key="tk.v">
                <line
                  :x1="CHART.padL" :x2="CHART.w - CHART.padR" :y1="tk.y" :y2="tk.y"
                  stroke="rgba(255,255,255,0.08)" stroke-width="1"
                />
                <text :x="CHART.padL - 8" :y="tk.y + 4" text-anchor="end" class="chart-label">{{ tk.v }}</text>
              </g>
              <polyline
                v-for="s in chart.lines" :key="s.key"
                :points="s.points" fill="none" :stroke="s.color"
                :stroke-width="s.width" stroke-linejoin="round" stroke-linecap="round"
              />
              <circle
                v-for="d in chart.dots" :key="d.key"
                :cx="d.x" :cy="d.y" r="2.6" :fill="d.color"
              />
              <text
                v-for="l in chart.xLabels" :key="l.i"
                :x="l.x" :y="CHART.h - 8" text-anchor="middle" class="chart-label"
              >{{ l.t }}</text>
            </svg>
            <div class="chart-legend">
              <span v-for="s in chart.lines" :key="s.key"><i :style="{ background: s.color }"></i>{{ s.name }}</span>
            </div>
            <p class="chart-note">{{ activeData.note }}</p>
          </div>
        </template>
        <p v-else-if="activeLoading" class="empty-hint">加载中…</p>
      </section>

      <!-- Tab 1: 用户管理 -->
      <div v-if="activeTab === 'users'" class="tab-content">
        <div class="card">
          <div class="section-header">
            <h3>用户列表 <span class="text-muted" style="font-size:0.85rem;font-weight:normal">共 {{ userTotal }} 人</span></h3>
            <button class="btn btn-sm btn-secondary" @click="loadUsers(userPage)" :disabled="userListLoading">
              {{ userListLoading ? '加载中...' : '刷新' }}
            </button>
          </div>
          <div class="lookup-row">
            <input v-model="userListQuery" type="text" class="input" placeholder="按昵称 / 邮箱 / 手机号过滤，留空显示全部" @keyup.enter="loadUsers(1)" />
            <button class="btn btn-primary" @click="loadUsers(1)" :disabled="userListLoading">搜索</button>
          </div>

          <div v-if="!userListLoading && userList.length === 0" class="text-muted" style="padding:1rem 0">暂无用户</div>

          <div v-if="userList.length > 0" class="user-table">
            <div class="user-row user-row-head">
              <span>ID</span>
              <span>昵称</span>
              <span>账号</span>
              <span>注册时间</span>
              <span class="sortable" @click="toggleUserSort">会话 {{ userSort === 'sessions_asc' ? '↑' : userSort === 'sessions_desc' ? '↓' : '⇅' }}</span>
              <span>额外次数</span>
              <span>包月</span>
              <span></span>
            </div>
            <div
              v-for="u in userList"
              :key="u.id"
              :class="['user-row', { active: user && user.id === u.id }]"
              @click="selectUserFromList(u)"
            >
              <span>#{{ u.id }}</span>
              <span class="user-nick">
                {{ u.nickname || '—' }}
                <span v-if="u.banned" class="badge badge-danger" title="封禁原因">封禁</span>
              </span>
              <span class="user-account">{{ u.email || u.phone || '—' }}</span>
              <span class="text-muted">{{ formatDate(u.created_at) }}</span>
              <span><a class="link-btn" @click.stop="openUserSessions(u)">{{ u.session_count }}</a></span>
              <span>{{ u.extra_quota }}</span>
              <span>
                <span v-if="u.is_unlimited" class="badge badge-success">
                  {{ tierShort(u.tier) }} · 剩 {{ u.unlimited_days_left }} 天
                </span>
                <span v-else class="text-muted">—</span>
              </span>
              <span>
                <button class="btn btn-sm btn-secondary" @click.stop="selectUserFromList(u)">管理</button>
                <button v-if="!u.banned" class="btn btn-sm btn-danger" @click.stop="banUser(u)">封禁</button>
                <button v-else class="btn btn-sm" @click.stop="unbanUser(u)">解封</button>
              </span>
            </div>
          </div>

          <div v-if="userTotal > userPageSize" class="pager">
            <button class="btn btn-sm btn-secondary" :disabled="userPage <= 1 || userListLoading" @click="loadUsers(userPage - 1)">上一页</button>
            <span class="text-muted">第 {{ userPage }} / {{ Math.ceil(userTotal / userPageSize) }} 页</span>
            <button class="btn btn-sm btn-secondary" :disabled="userPage * userPageSize >= userTotal || userListLoading" @click="loadUsers(userPage + 1)">下一页</button>
          </div>
        </div>

        <div class="card">
          <h3>查找用户</h3>
          <div class="lookup-row">
            <input v-model="searchQuery" type="text" class="input" placeholder="输入邮箱或手机号" @keyup.enter="lookupUser" />
            <button class="btn btn-primary" @click="lookupUser" :disabled="lookingUp">
              {{ lookingUp ? '查找中...' : '查找' }}
            </button>
          </div>
        </div>

        <div v-if="user" class="card">
          <h3>用户信息</h3>
          <div class="user-detail">
            <div class="stat-item"><span class="stat-label">ID</span><span class="stat-value">{{ user.id }}</span></div>
            <div class="stat-item"><span class="stat-label">邮箱</span><span class="stat-value">{{ user.email || '—' }}</span></div>
            <div class="stat-item"><span class="stat-label">手机号</span><span class="stat-value">{{ user.phone || '—' }}</span></div>
            <div class="stat-item"><span class="stat-label">注册时间</span><span class="stat-value">{{ formatDate(user.created_at) }}</span></div>
            <div class="stat-item">
              <span class="stat-label">额外配额</span>
              <span class="stat-value"><span :class="user.extra_quota > 0 ? 'badge badge-success' : 'badge'">{{ user.extra_quota }} 次</span></span>
            </div>
            <div class="stat-item">
              <span class="stat-label">会员档位</span>
              <span class="stat-value">
                <span v-if="user.is_unlimited" class="badge badge-success">
                  {{ tierLabel(user.tier) }}（剩 {{ user.unlimited_days_left }} 天 · 每日 {{ user.daily_cap }} 次）
                </span>
                <span v-else class="text-muted">未开通</span>
              </span>
            </div>
          </div>
          <div class="actions">
            <div class="action-card">
              <h4>追加次数</h4>
              <div class="action-row">
                <input v-model.number="quotaAmount" type="number" class="input" placeholder="输入次数" min="1" style="max-width:200px" />
                <button class="btn btn-primary" @click="addQuota" :disabled="!quotaAmount || addingQuota">{{ addingQuota ? '处理中...' : '追加' }}</button>
              </div>
            </div>
            <div class="action-card">
              <h4>会员档位（单日上限：标准 60 / Plus 120 / Pro 200 / Max 420）</h4>
              <div class="action-row tier-row">
                <button class="btn btn-secondary" @click="setTier('standard', 30)" :disabled="settingUnlimited">标准 30 天</button>
                <button class="btn btn-secondary" @click="setTier('standard', 365)" :disabled="settingUnlimited">标准 1 年</button>
                <button class="btn btn-primary" @click="setTier('plus', 30)" :disabled="settingUnlimited">Plus 30 天</button>
                <button class="btn btn-primary" @click="setTier('pro', 30)" :disabled="settingUnlimited">Pro 30 天</button>
                <button class="btn btn-primary" @click="setTier('max', 30)" :disabled="settingUnlimited">Max 30 天</button>
                <button v-if="user.is_unlimited" class="btn btn-delete-danger" @click="cancelTier" :disabled="cancelingUnlimited">取消会员</button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- Tab: 支付审核（扫码付款 → 核对截图 → 开通） -->
      <div v-if="activeTab === 'payments'" class="tab-content">
        <div class="pay-toolbar">
          <button
            v-for="s in PAY_FILTERS"
            :key="s.id"
            :class="['pay-filter', { active: payStatus === s.id }]"
            @click="payStatus = s.id; loadPayOrders()"
          >
            {{ s.label }}
            <span v-if="payStats[s.id]" class="pay-count">{{ payStats[s.id] }}</span>
          </button>
          <button class="pay-filter" @click="loadPayOrders(); loadPayStats()">刷新</button>
        </div>

        <p v-if="payLoading" class="empty-hint">加载中…</p>
        <p v-else-if="!payOrders.length" class="empty-hint">这里没有订单。</p>
        <div v-else class="pay-table">
          <div class="pay-row pay-head">
            <span>时间</span><span>用户</span><span>套餐 / 金额</span><span>方式</span><span>备注</span><span>操作</span>
          </div>
          <div v-for="o in payOrders" :key="o.id" class="pay-row">
            <span class="pay-time">{{ (o.created_at || '').slice(5, 16).replace('T', ' ') }}</span>
            <span class="pay-user">{{ o.user_nickname || o.user_email || o.user_phone || ('#' + o.user_id) }}</span>
            <span>{{ o.plan_name }} · ¥{{ o.amount }}</span>
            <span>{{ o.method_name }}</span>
            <span class="pay-note">{{ o.payer_note || '—' }}</span>
            <span class="pay-actions">
              <button class="mini-btn" @click="openPayShot(o)">看截图</button>
              <template v-if="o.status === 'pending'">
                <button class="mini-btn ok" @click="approvePay(o)">通过</button>
                <button class="mini-btn danger" @click="rejectPay(o)">驳回</button>
              </template>
              <span v-else class="pay-state">
                {{ o.status === 'approved' ? '已开通 ' + (o.granted_days || '') + ' 天' : '已驳回' }}
              </span>
            </span>
          </div>
        </div>

        <div v-if="payShot.open" class="shot-mask" @click.self="closePayShot">
          <div class="shot-card">
            <div class="shot-head">
              <span>
                {{ payShot.order?.plan_name }} · ¥{{ payShot.order?.amount }} ·
                {{ payShot.order?.user_email || payShot.order?.user_phone || payShot.order?.user_nickname }}
              </span>
              <button class="mini-btn" @click="closePayShot">关闭</button>
            </div>
            <p v-if="payShot.loading" class="empty-hint">加载中…</p>
            <img v-else-if="payShot.url" :src="payShot.url" class="shot-img" alt="付款截图" />
            <p v-else class="empty-hint">截图加载失败</p>
          </div>
        </div>
      </div>

      <!-- Tab: 用户自建世界（AI 审核 → 人工复核/下架） -->
      <div v-if="activeTab === 'cworlds'" class="tab-content">
        <div class="pay-toolbar">
          <button
            v-for="s in CW_FILTERS"
            :key="s.id || 'all'"
            :class="['pay-filter', { active: cwStatus === s.id }]"
            @click="cwStatus = s.id; loadCw()"
          >
            {{ s.label }}
            <span v-if="s.id && cwStats[s.id]" class="pay-count">{{ cwStats[s.id] }}</span>
          </button>
          <input v-model="cwQ" class="cw-search" placeholder="搜世界名 / 世界观" @keyup.enter="loadCw" />
          <button class="pay-filter" @click="loadCw(); loadCwStats()">刷新</button>
        </div>

        <p v-if="cwLoading" class="empty-hint">加载中…</p>
        <p v-else-if="!cwList.length" class="empty-hint">这里没有自建世界。</p>
        <div v-else class="cw-grid">
          <article v-for="w in cwList" :key="w.id" class="cw-card">
            <header>
              <strong>{{ w.name }}</strong>
              <span class="cw-state" :class="'s-' + w.status">{{ cwStatusText(w.status) }}</span>
            </header>
            <p class="cw-tag">{{ w.tagline || '（无副标题）' }}</p>
            <p class="cw-user">
              {{ w.user_email || w.user_phone || ('#' + w.user_id) }} ·
              {{ (w.updated_at || '').slice(0, 16).replace('T', ' ') }}
            </p>
            <p v-if="w.review_reason" class="cw-review">{{ w.review_reason }}</p>
            <div class="cw-actions">
              <button class="mini-btn" @click="cwDetail = w">看详情</button>
              <button v-if="w.status !== 'approved'" class="mini-btn ok" @click="cwApprove(w)">通过</button>
              <button v-if="w.status !== 'rejected'" class="mini-btn" @click="cwReject(w)">驳回</button>
              <button v-if="w.status !== 'takedown'" class="mini-btn" @click="cwTakedown(w)">下架</button>
              <button class="mini-btn danger" @click="cwDelete(w)">删除</button>
            </div>
          </article>
        </div>

        <div v-if="cwDetail" class="shot-mask" @click.self="cwDetail = null">
          <div class="shot-card cw-detail">
            <div class="shot-head">
              <span>{{ cwDetail.name }} · {{ cwDetail.user_email || cwDetail.user_phone || ('#' + cwDetail.user_id) }}</span>
              <button class="mini-btn" @click="cwDetail = null">关闭</button>
            </div>
            <div class="cw-detail-body">
              <p class="cw-tag">{{ cwDetail.tagline }}</p>
              <h4>世界观</h4>
              <p class="cw-pre">{{ cwDetail.worldview }}</p>
              <template v-for="tl in cwDetail.timelines" :key="tl.name">
                <h4>时间节点：{{ tl.name }}<span v-if="tl.desc"> — {{ tl.desc }}</span></h4>
                <p class="cw-pre">{{ tl.opening_scene }}</p>
              </template>
              <template v-for="c in cwDetail.characters" :key="c.name">
                <h4>角色：{{ c.name }}（{{ c.gender }} · {{ c.age }}岁 · {{ c.rank || '无身份' }}）</h4>
                <p class="cw-pre">{{ c.background }}</p>
                <p v-if="(c.mission || {}).title" class="cw-mission">
                  预生成使命：{{ c.mission.title }} — {{ c.mission.goal || '' }}
                </p>
              </template>
              <p v-if="cwDetail.review_reason" class="cw-review">
                审核意见：{{ cwDetail.review_reason }}（{{ cwDetail.reviewed_by || '—' }}）
              </p>
              <p v-if="cwDetail.reviewed_at" class="cw-user">审核时间：{{ cwDetail.reviewed_at.slice(0, 16).replace('T', ' ') }}</p>
            </div>
          </div>
        </div>
      </div>

      <!-- Tab: 世界评价管理 -->
      <div v-if="activeTab === 'reviews'" class="tab-content">
        <div class="pay-toolbar">
          <button
            v-for="f in AR_FILTERS"
            :key="f.id || 'all'"
            :class="['pay-filter', { active: arType === f.id }]"
            @click="arType = f.id; loadAr()"
          >{{ f.label }}</button>
          <input v-model="arQ" class="cw-search" placeholder="搜评语 / 世界" @keyup.enter="loadAr" />
          <span class="ar-total" v-if="!arLoading">共 {{ arTotal }} 条</span>
          <button class="pay-filter" @click="loadAr">刷新</button>
        </div>

        <p v-if="arLoading" class="empty-hint">加载中…</p>
        <p v-else-if="!arList.length" class="empty-hint">暂无评价。</p>
        <div v-else class="ar-list">
          <div v-for="r in arList" :key="r.id" class="ar-row">
            <div class="ar-head">
              <span class="ar-world">{{ r.world_type === 'official' ? '官方' : '社区' }} · {{ r.world_ref }}</span>
              <span class="ar-score" :class="{ none: !r.rating }">{{ r.rating ? r.rating + ' / 10' : '未打分' }}</span>
              <span class="ar-user">{{ r.user_nickname || r.user_email || ('#' + r.user_id) }}</span>
              <span class="ar-time">{{ (r.updated_at || r.created_at || '').slice(0, 16).replace('T', ' ') }}</span>
              <button class="mini-btn danger" @click="arDelete(r)">删除</button>
            </div>
            <p class="ar-content">{{ r.content }}</p>
          </div>
        </div>
      </div>

      <!-- Tab 2: 小说/时间线管理 -->
      <div v-if="activeTab === 'novels'" class="tab-content">
        <div class="novel-layout">
          <div class="novel-list">
            <div class="section-header">
              <h3>小说列表</h3>
              <button class="btn btn-sm btn-primary" @click="openNovelForm()">+ 新建</button>
            </div>
            <div v-if="novelsLoading" class="text-muted">加载中...</div>
            <div v-for="(n, i) in novels" :key="n.id" :class="['novel-item', { active: selectedNovel?.id === n.id }]" @click="selectNovel(n)">
              <span class="novel-sort">{{ n.sort_order }}</span>
              <span class="novel-name">{{ n.name }}</span>
              <span class="novel-meta">{{ n.timeline_count }} 时间线</span>
              <span :class="['novel-status', n.is_active === false ? 'off' : 'on']">{{ n.is_active === false ? '已下架' : '上架中' }}</span>
              <div class="novel-actions">
                <button class="btn-icon" @click.stop="toggleNovelActive(n)" :title="n.is_active === false ? '上架' : '下架'">{{ n.is_active === false ? '⬆️' : '⬇️' }}</button>
                <button class="btn-icon" @click.stop="moveNovel(i, -1)" :disabled="i===0" title="上移">▲</button>
                <button class="btn-icon" @click.stop="moveNovel(i, 1)" :disabled="i===novels.length-1" title="下移">▼</button>
                <button class="btn-icon" @click.stop="openNovelForm(n)" title="编辑">✏️</button>
                <button class="btn-icon" @click.stop="deleteNovelConfirm(n)" title="删除">🗑️</button>
              </div>
            </div>
          </div>

          <div class="timeline-panel">
            <div v-if="selectedNovel" class="section-header">
              <h3>{{ selectedNovel.name }} — 时间节点</h3>
              <button class="btn btn-sm btn-primary" @click="openTimelineForm()">+ 新建</button>
            </div>
            <div v-if="!selectedNovel" class="text-muted" style="padding:2rem;text-align:center">← 选择左侧小说查看时间节点</div>
            <div v-if="selectedNovel && timelinesLoading" class="text-muted">加载中...</div>
            <div v-for="t in timelines" :key="t.id" class="timeline-item">
              <div class="tl-info">
                <strong>{{ t.name }}</strong>
                <span class="tl-desc">{{ t.description || '—' }}</span>
                <span class="tl-sort">排序: {{ t.sort_order }}</span>
              </div>
              <div class="tl-actions">
                <button class="btn-icon" @click="openTimelineForm(t)" title="编辑">✏️</button>
                <button class="btn-icon" @click="deleteTimelineConfirm(t)" title="删除">🗑️</button>
              </div>
            </div>
          </div>
        </div>

        <!-- 小说编辑弹窗 -->
        <div v-if="novelForm" class="modal-mask" @click.self="novelForm = null">
          <div class="modal-card">
            <h3>{{ editingNovel ? '编辑小说' : '新建小说' }}</h3>
            <div class="input-group"><label>名称</label><input v-model="novelForm.name" class="input" /></div>
            <div class="input-group"><label>描述</label><input v-model="novelForm.description" class="input" /></div>
            <div class="input-group"><label>排序</label><input v-model.number="novelForm.sort_order" type="number" class="input" style="max-width:120px" /></div>
            <div v-if="novelFormError" class="error-message">{{ novelFormError }}</div>
            <div class="modal-actions">
              <button class="btn" @click="novelForm = null">取消</button>
              <button class="btn btn-primary" @click="saveNovel" :disabled="novelSaving">{{ novelSaving ? '保存中...' : '保存' }}</button>
            </div>
          </div>
        </div>

        <!-- 时间线编辑弹窗 -->
        <div v-if="timelineForm" class="modal-mask" @click.self="timelineForm = null">
          <div class="modal-card">
            <h3>{{ editingTimeline ? '编辑时间节点' : '新建时间节点' }}</h3>
            <div class="input-group"><label>名称</label><input v-model="timelineForm.name" class="input" /></div>
            <div class="input-group"><label>描述</label><input v-model="timelineForm.description" class="input" /></div>
            <div class="input-group"><label>排序</label><input v-model.number="timelineForm.sort_order" type="number" class="input" style="max-width:120px" /></div>
            <div v-if="timelineFormError" class="error-message">{{ timelineFormError }}</div>
            <div class="modal-actions">
              <button class="btn" @click="timelineForm = null">取消</button>
              <button class="btn btn-primary" @click="saveTimeline" :disabled="timelineSaving">{{ timelineSaving ? '保存中...' : '保存' }}</button>
            </div>
          </div>
        </div>

        <!-- 删除确认 -->
        <div v-if="deleteTarget" class="modal-mask" @click.self="deleteTarget = null">
          <div class="modal-card modal-sm">
            <h3>确认删除</h3>
            <p>确定要删除「{{ deleteTarget.name }}」吗？此操作不可撤销。</p>
            <div v-if="deleteError" class="error-message">{{ deleteError }}</div>
            <div class="modal-actions">
              <button class="btn" @click="deleteTarget = null">取消</button>
              <button class="btn btn-delete-danger" @click="execDelete" :disabled="deleting">{{ deleting ? '删除中...' : '确认删除' }}</button>
            </div>
          </div>
        </div>
      </div>

      <!-- Tab 3: 角色管理 -->
      <div v-if="activeTab === 'characters'" class="tab-content">
        <div class="char-toolbar">
          <select v-model="charFilterNovel" class="input" style="max-width:180px" @change="loadAdminCharacters">
            <option value="">全部小说</option>
            <option v-for="n in novels" :key="n.id" :value="n.name">{{ n.name }}</option>
          </select>
          <input v-model="charFilterSearch" class="input" placeholder="搜索角色名..." style="max-width:200px" @keyup.enter="loadAdminCharacters" />
          <button class="btn btn-primary" @click="loadAdminCharacters">筛选</button>
          <div style="margin-left:auto;display:flex;gap:8px;">
            <button class="btn" @click="downloadTemplate">📥 模板</button>
            <label class="btn btn-primary" style="cursor:pointer">
              📤 批量导入
              <input type="file" accept=".xlsx,.xls" @change="handleFileUpload" style="display:none" />
            </label>
          </div>
          <button class="btn btn-primary" @click="openCharForm()">+ 新建角色</button>
        </div>

        <div v-if="importResult" :class="importResult.errors?.length ? 'toast toast-error' : 'toast toast-success'" style="position:static;margin-bottom:16px;transform:none;">
          {{ importResult.message }}
          <span v-if="importResult.errors?.length">（{{ importResult.errors.length }} 个错误）</span>
        </div>

        <div v-if="adminCharactersLoading" class="text-muted" style="padding:2rem;text-align:center">加载中...</div>

        <div v-for="c in adminCharacters" :key="c.id" class="char-card">
          <div class="char-main">
            <div class="char-info">
              <strong>{{ c.name }}</strong>
              <span>{{ c.gender }} · {{ c.age }}岁 · {{ c.rank }}</span>
              <span class="char-novel">{{ c.novel }} · {{ c.timelines.length }} 时间节点 · {{ c.starting_points }} 积分</span>
            </div>
            <div class="char-actions">
              <button class="btn btn-sm" @click="openCharForm(c)">✏️ 编辑</button>
              <button class="btn btn-sm btn-delete-danger" @click="deleteCharConfirm(c)">🗑️ 删除</button>
            </div>
          </div>
          <div v-if="c.background" class="char-bg">{{ c.background }}</div>
          <div v-if="c.timelines.length" class="char-timelines">
            <span class="tl-tag" v-for="t in c.timelines" :key="t.timeline">{{ t.timeline }}</span>
          </div>
        </div>

        <!-- 角色编辑弹窗 -->
        <div v-if="charForm" class="modal-mask" @click.self="charForm = null">
          <div class="modal-card modal-lg">
            <h3>{{ editingChar ? '编辑角色' : '新建角色' }}</h3>
            <div class="char-form-grid">
              <div class="input-group"><label>小说</label><input v-model="charForm.novel" class="input" /></div>
              <div class="input-group"><label>姓名</label><input v-model="charForm.name" class="input" /></div>
              <div class="input-group"><label>性别</label>
                <select v-model="charForm.gender" class="input"><option>男性</option><option>女性</option></select>
              </div>
              <div class="input-group"><label>年龄</label><input v-model.number="charForm.age" type="number" class="input" /></div>
              <div class="input-group"><label>身份</label><input v-model="charForm.rank" class="input" /></div>
              <div class="input-group"><label>初始积分</label><input v-model.number="charForm.starting_points" type="number" class="input" /></div>
            </div>
            <div class="input-group"><label>角色背景</label><textarea v-model="charForm.background" class="input" rows="3"></textarea></div>

            <div class="char-timelines-editor">
              <div class="section-header"><h4>时间节点配置</h4><button class="btn btn-sm btn-primary" @click="addTimelineEntry">+ 添加</button></div>
              <div v-for="(tl, i) in charForm.timelines" :key="i" class="tl-entry">
                <div class="tl-entry-row">
                  <input v-model="tl.timeline" class="input" placeholder="时间节点名" style="flex:1" />
                  <button class="btn btn-sm btn-delete-danger" @click="charForm.timelines.splice(i,1)">✕</button>
                </div>
                <input v-model="tl.background" class="input" placeholder="时间节点背景（可选）" />
                <textarea v-model="tl.initial_scene" class="input" rows="2" placeholder="初始场景描述"></textarea>
              </div>
            </div>

            <div v-if="charFormError" class="error-message">{{ charFormError }}</div>
            <div class="modal-actions">
              <button class="btn" @click="charForm = null">取消</button>
              <button class="btn btn-primary" @click="saveChar" :disabled="charSaving">{{ charSaving ? '保存中...' : '保存' }}</button>
            </div>
          </div>
        </div>

        <!-- 删除确认 -->
        <div v-if="charDeleteTarget" class="modal-mask" @click.self="charDeleteTarget = null">
          <div class="modal-card modal-sm">
            <h3>确认删除</h3>
            <p>确定要删除角色「{{ charDeleteTarget.name }}」吗？</p>
            <div v-if="deleteError" class="error-message">{{ deleteError }}</div>
            <div class="modal-actions">
              <button class="btn" @click="charDeleteTarget = null">取消</button>
              <button class="btn btn-delete-danger" @click="execCharDelete" :disabled="deleting">{{ deleting ? '删除中...' : '确认删除' }}</button>
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>

    <!-- 用户存档 & 回合明细 -->
    <div v-if="sessModal.open" class="modal-mask" @click.self="sessModal.open = false">
      <div class="sess-modal">
        <div class="sess-head">
          <strong>{{ sessModal.user?.email || sessModal.user?.phone }} 的存档</strong>
          <button class="btn btn-sm" @click="sessModal.open = false">关闭</button>
        </div>
        <div v-if="sessModal.loading" class="text-muted">加载中…</div>
        <div v-else-if="!sessModal.sessions.length" class="text-muted">暂无存档</div>
        <template v-else>
          <div class="sess-list">
            <button
              v-for="g in sessModal.sessions" :key="g.id"
              :class="['sess-item', { active: sessModal.activeId === g.id }]"
              @click="loadTurns(g.id)"
            >
              <b>#{{ g.id }} {{ g.character }}</b>
              <span>{{ g.novel }} · {{ g.timeline }}</span>
              <span class="text-muted">{{ g.turns }} 回合 · {{ g.mode }} · {{ formatDate(g.updated_at) }}</span>
            </button>
          </div>
          <div class="sess-turns">
            <div v-if="sessModal.loadingTurns" class="text-muted">读取回合…</div>
            <template v-else-if="sessModal.turns.length">
              <div class="turn-row" v-for="t in sessModal.turns" :key="t.turn_index">
                <div class="turn-index">T{{ t.turn_index }}</div>
                <div class="turn-body">
                  <div class="turn-time">{{ fmtTurnTime(t.created_at) || '时间未知' }}</div>
                  <div class="turn-in"><b>玩家</b>{{ t.input || '（开局）' }}</div>
                  <div class="turn-out"><b>系统</b>{{ t.output }}</div>
                </div>
              </div>
            </template>
            <div v-else class="text-muted">选择左侧存档查看逐回合内容</div>
          </div>
        </template>
      </div>
    </div>

</template>

<script setup>
import { ref, reactive, watch, computed } from 'vue'
import { adminAPI } from '@/api'

// ====== 密钥门控 ======
const authenticated = ref(false)
const authenticating = ref(false)
const gateError = ref('')
const adminKey = ref('')
const activeTabObs = ref(false)
const metrics = ref(null)
const trace = ref(null)
const obsSessionId = ref('')
const obsLoading = ref(false)
const obsError = ref('')
const expandedCall = ref(null)

const loadMetrics = async () => {
  try { metrics.value = await adminAPI.metrics(adminKey.value) } catch (e) { obsError.value = '指标加载失败' }
}
const loadTrace = async () => {
  const sid = (obsSessionId.value || '').trim()
  if (!sid) { obsError.value = '请输入存档 ID'; return }
  obsLoading.value = true; obsError.value = ''
  try { trace.value = await adminAPI.trace(sid, adminKey.value) }
  catch (e) { obsError.value = e?.response?.data?.detail || '查询失败'; trace.value = null }
  finally { obsLoading.value = false }
}
const toggleCall = (id) => { expandedCall.value = expandedCall.value === id ? null : id }

const sessModal = reactive({
  open: false, loading: false, loadingTurns: false,
  user: null, sessions: [], activeId: null, turns: []
})
const openUserSessions = async (u) => {
  Object.assign(sessModal, { open: true, loading: true, user: u, sessions: [], activeId: null, turns: [] })
  try { sessModal.sessions = await adminAPI.userSessions(u.id, adminKey.value) }
  catch (e) { sessModal.sessions = [] }
  finally { sessModal.loading = false }
}
const loadTurns = async (sid) => {
  sessModal.activeId = sid; sessModal.loadingTurns = true; sessModal.turns = []
  try {
    const d = await adminAPI.sessionTurns(sid, adminKey.value)
    sessModal.turns = d.turns || []
  } finally { sessModal.loadingTurns = false }
}

const authenticate = async () => {
  if (!adminKey.value) { gateError.value = '请输入管理密钥'; return }
  authenticating.value = true
  gateError.value = ''
  try {
    await adminAPI.listNovels(adminKey.value)
    authenticated.value = true
    loadUsers(1)
    loadPayStats()
  } catch (err) {
    gateError.value = err.response?.data?.detail || err.response?.status === 403 ? '密钥无效' : '验证失败，请检查网络'
  } finally {
    authenticating.value = false
  }
}

// ====== Tab ======
const activeTab = ref('users')

// ====== 活跃用户 ======
const ACTIVE_RANGES = [
  { id: 'today', label: '今日' },
  { id: '7d', label: '近 7 日' },
  { id: '30d', label: '近 30 日' }
]
const activeRange = ref('7d')
const activeData = ref(null)
const activeLoading = ref(false)

const loadActive = async (r) => {
  activeRange.value = r
  activeLoading.value = true
  try {
    activeData.value = await adminAPI.activeUsers(r, adminKey.value)
  } catch (e) {
    showMessage(e?.response?.data?.detail || '活跃数据加载失败', 'error')
  } finally {
    activeLoading.value = false
  }
}

const openActiveTab = () => {
  activeTab.value = 'active'
  loadActive(activeRange.value)
}

// 手写 SVG 折线图（不引图表库）
const CHART = { w: 760, h: 250, padL: 44, padR: 18, padT: 16, padB: 34 }
const niceCeil = (v) => {
  if (v <= 5) return 5
  const pow = Math.pow(10, Math.floor(Math.log10(v)))
  const n = v / pow
  // 1 / 2 / 2.5 / 3 / 4 / 5 / 6 / 8 / 10 档，避免峰值 56 被抬到 100 让曲线缩在底部
  const m = [1, 2, 2.5, 3, 4, 5, 6, 8, 10].find((x) => n <= x) || 10
  return m * pow
}
const chart = computed(() => {
  const s = activeData.value?.series || []
  const n = s.length
  if (!n) return { ticks: [], lines: [], dots: [], xLabels: [] }
  const ceil = niceCeil(Math.max(1, ...s.map((p) => p.total)))
  const x = (i) =>
    n <= 1
      ? (CHART.padL + CHART.w - CHART.padR) / 2
      : CHART.padL + ((CHART.w - CHART.padL - CHART.padR) * i) / (n - 1)
  const y = (v) => CHART.padT + (CHART.h - CHART.padT - CHART.padB) * (1 - v / ceil)
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => ({ v: Math.round(ceil * f), y: y(ceil * f) }))
  const mk = (key, name, color, width, val) => ({
    key, name, color, width,
    points: s.map((p, i) => `${x(i).toFixed(1)},${y(val(p)).toFixed(1)}`).join(' ')
  })
  const lines = [
    mk('total', '合计', '#3fb950', 2.4, (p) => p.total),
    mk('registered', '登录用户', '#58a6ff', 1.8, (p) => p.registered),
    mk('guests', '游客（按对局）', '#d29922', 1.8, (p) => p.guests)
  ]
  // 点太多就不画圆点，避免糊成一片
  const dots = n <= 7
    ? lines.flatMap((ln, li) =>
        s.map((p, i) => ({
          key: `${ln.key}-${i}`, x: x(i),
          y: y(li === 0 ? p.total : li === 1 ? p.registered : p.guests),
          color: ln.color
        }))
      )
    : []
  const step = n <= 7 ? 1 : n === 24 ? 3 : 5
  const xLabels = s
    .map((p, i) => ({ i, t: p.label, x: x(i) }))
    .filter((o) => o.i % step === 0 || o.i === n - 1)
  return { ticks, lines, dots, xLabels }
})

// ====== 世界评价管理 ======
const AR_FILTERS = [
  { id: '', label: '全部' },
  { id: 'official', label: '官方世界' },
  { id: 'community', label: '社区世界' }
]
const arType = ref('')
const arQ = ref('')
const arList = ref([])
const arTotal = ref(0)
const arLoading = ref(false)

const loadAr = async () => {
  arLoading.value = true
  try {
    const params = { limit: 200 }
    if (arType.value) params.world_type = arType.value
    if (arQ.value.trim()) params.q = arQ.value.trim()
    const d = await adminAPI.listReviews(params, adminKey.value)
    arList.value = d.reviews || []
    arTotal.value = d.total || 0
  } catch (e) {
    showMessage(e?.response?.data?.detail || '评价加载失败', 'error')
    arList.value = []
  } finally {
    arLoading.value = false
  }
}

const openArTab = () => {
  activeTab.value = 'reviews'
  loadAr()
}

const arDelete = async (r) => {
  if (!window.confirm('删除这条评价？删除后世界评分会同步变化。')) return
  try {
    await adminAPI.deleteReview(r.id, adminKey.value)
    showMessage('评价已删除')
    loadAr()
  } catch (e) {
    showMessage(e?.response?.data?.detail || '删除失败', 'error')
  }
}

// ====== 自建世界 ======
const CW_FILTERS = [
  { id: 'pending_review', label: '待审核' },
  { id: 'approved', label: '已通过' },
  { id: 'rejected', label: '未通过' },
  { id: 'takedown', label: '已下架' },
  { id: '', label: '全部' }
]
const cwStatus = ref('pending_review')
const cwList = ref([])
const cwStats = ref({ pending_review: 0, approved: 0, rejected: 0, takedown: 0 })
const cwLoading = ref(false)
const cwQ = ref('')
const cwDetail = ref(null)
const cwStatusText = (s) =>
  ({ approved: '已通过', pending_review: '待审核', rejected: '未通过', takedown: '已下架' }[s] || s)

const loadCwStats = async () => {
  try { cwStats.value = await adminAPI.customWorldStats(adminKey.value) } catch (e) { /* 静默 */ }
}

const loadCw = async () => {
  cwLoading.value = true
  try {
    const params = { limit: 100 }
    if (cwStatus.value) params.status = cwStatus.value
    if (cwQ.value.trim()) params.q = cwQ.value.trim()
    const d = await adminAPI.listCustomWorlds(params, adminKey.value)
    cwList.value = d.worlds || []
  } catch (e) {
    showMessage(e?.response?.data?.detail || '自建世界加载失败', 'error')
    cwList.value = []
  } finally {
    cwLoading.value = false
  }
}

const openCwTab = () => {
  activeTab.value = 'cworlds'
  loadCw()
  loadCwStats()
}

const cwApprove = async (w) => {
  if (!window.confirm(`通过「${w.name}」？通过后该用户就可以开始游玩。`)) return
  try {
    const d = await adminAPI.approveCustomWorld(w.id, adminKey.value)
    showMessage(d.message || '已通过')
    loadCw(); loadCwStats()
  } catch (e) { showMessage(e?.response?.data?.detail || '操作失败', 'error') }
}

const cwReject = async (w) => {
  const reason = window.prompt('驳回理由（会展示给用户）', '内容不符合规范，请修改后重新提交')
  if (reason === null) return
  try {
    const d = await adminAPI.rejectCustomWorld(w.id, adminKey.value, reason)
    showMessage(d.message || '已驳回')
    loadCw(); loadCwStats()
  } catch (e) { showMessage(e?.response?.data?.detail || '操作失败', 'error') }
}

const cwTakedown = async (w) => {
  const reason = window.prompt('下架理由（会展示给用户）', '管理员下架')
  if (reason === null) return
  try {
    const d = await adminAPI.takedownCustomWorld(w.id, adminKey.value, reason)
    showMessage(d.message || '已下架')
    loadCw(); loadCwStats()
  } catch (e) { showMessage(e?.response?.data?.detail || '操作失败', 'error') }
}

const cwDelete = async (w) => {
  if (!window.confirm(`删除「${w.name}」？删除不可恢复，已有存档会失去世界设定。`)) return
  try {
    const d = await adminAPI.deleteCustomWorld(w.id, adminKey.value)
    showMessage(d.message || '已删除')
    loadCw(); loadCwStats()
  } catch (e) { showMessage(e?.response?.data?.detail || '操作失败', 'error') }
}

// ====== 支付审核 ======
const PAY_FILTERS = [
  { id: 'pending', label: '待审核' },
  { id: 'approved', label: '已通过' },
  { id: 'rejected', label: '已驳回' }
]
const payStatus = ref('pending')
const payOrders = ref([])
const payStats = ref({ pending: 0, approved: 0, rejected: 0 })
const payLoading = ref(false)
const payShot = reactive({ open: false, loading: false, url: '', order: null })

const loadPayStats = async () => {
  try { payStats.value = await adminAPI.paymentStats(adminKey.value) } catch (e) { /* 静默 */ }
}

const loadPayOrders = async () => {
  payLoading.value = true
  try {
    const d = await adminAPI.listPayments({ status: payStatus.value, limit: 100 }, adminKey.value)
    payOrders.value = d.orders || []
  } catch (e) {
    showMessage(e?.response?.data?.detail || '订单加载失败', 'error')
    payOrders.value = []
  } finally {
    payLoading.value = false
  }
}

const openPaymentsTab = () => {
  activeTab.value = 'payments'
  loadPayOrders()
  loadPayStats()
}

const openPayShot = async (o) => {
  Object.assign(payShot, { open: true, loading: true, url: '', order: o })
  try {
    const blob = await adminAPI.paymentScreenshot(o.id, adminKey.value)
    payShot.url = URL.createObjectURL(blob)
  } catch (e) {
    showMessage('截图加载失败', 'error')
  } finally {
    payShot.loading = false
  }
}

const closePayShot = () => {
  if (payShot.url) URL.revokeObjectURL(payShot.url)
  Object.assign(payShot, { open: false, loading: false, url: '', order: null })
}

const approvePay = async (o) => {
  const ok = window.confirm(`确认已收到 ¥${o.amount}（${o.plan_name}）？\n通过后立刻给 ${o.user_nickname || o.user_email || ('#' + o.user_id)} 开通 ${o.tier} 档会员。`)
  if (!ok) return
  try {
    const res = await adminAPI.approvePayment(o.id, adminKey.value)
    showMessage(res.message || '已通过')
    await Promise.all([loadPayOrders(), loadPayStats()])
  } catch (e) {
    showMessage(e?.response?.data?.detail || '操作失败', 'error')
  }
}

const rejectPay = async (o) => {
  const reason = window.prompt('驳回理由（用户能看到）', '截图看不清，请重新上传')
  if (reason === null) return
  try {
    await adminAPI.rejectPayment(o.id, adminKey.value, reason)
    showMessage('已驳回')
    await Promise.all([loadPayOrders(), loadPayStats()])
  } catch (e) {
    showMessage(e?.response?.data?.detail || '操作失败', 'error')
  }
}

// ====== 消息 ======
const message = ref('')
const messageType = ref('success')
const showMessage = (msg, type = 'success') => {
  message.value = msg; messageType.value = type
  setTimeout(() => { message.value = '' }, 4000)
}

// ====== 用户管理 ======
const tierLabel = (tier) => ({
  standard: '标准会员', plus: 'Plus 会员', pro: 'Pro 会员', max: 'Max 会员',
}[tier] || '会员')
const tierShort = (tier) => ({ standard: '标准', plus: 'Plus', pro: 'Pro', max: 'Max' }[tier] || '会员')

const setTier = async (tier, days) => {
  if (!user.value) return
  settingUnlimited.value = true
  try {
    const res = await adminAPI.setTier(user.value.id, tier, days, adminKey.value)
    alert(res.message || '已开通')
    await lookupUser()
    await loadUsers(userPage.value)
  } catch (e) {
    alert(e.response?.data?.detail || '开通失败')
  } finally {
    settingUnlimited.value = false
  }
}

const cancelTier = async () => {
  if (!user.value) return
  if (!confirm('确定取消该用户的会员？')) return
  cancelingUnlimited.value = true
  try {
    const res = await adminAPI.cancelTier(user.value.id, adminKey.value)
    alert(res.message || '已取消')
    await lookupUser()
    await loadUsers(userPage.value)
  } catch (e) {
    alert(e.response?.data?.detail || '取消失败')
  } finally {
    cancelingUnlimited.value = false
  }
}
const searchQuery = ref('')
const lookingUp = ref(false)
const user = ref(null)
const quotaAmount = ref(null)
const addingQuota = ref(false)
const settingUnlimited = ref(false)
const cancelingUnlimited = ref(false)

// 用户列表
const userList = ref([])
const userListLoading = ref(false)
const userListQuery = ref('')
const userSort = ref('')
const banUser = async (u) => {
  const reason = window.prompt('封禁原因（会记录在后台，可留空）', 'manual')
  if (reason === null) return
  try {
    await adminAPI.banUser(u.id, reason || 'manual', adminKey.value)
    showMessage(`已封禁 #${u.id} ${u.nickname || u.email || u.phone || ''}`, 'success')
    await loadUsers(userPage.value)
  } catch (e) {
    showMessage(e.response?.data?.detail || '封禁失败', 'error')
  }
}
const unbanUser = async (u) => {
  try {
    await adminAPI.unbanUser(u.id, adminKey.value)
    showMessage(`已解封 #${u.id}`, 'success')
    await loadUsers(userPage.value)
  } catch (e) {
    showMessage(e.response?.data?.detail || '解封失败', 'error')
  }
}
const toggleUserSort = () => {
  userSort.value = userSort.value === 'sessions_desc' ? 'sessions_asc'
    : userSort.value === 'sessions_asc' ? '' : 'sessions_desc'
  loadUsers(1)
}
const userPage = ref(1)
const userPageSize = 20
const userTotal = ref(0)

const loadUsers = async (page = 1) => {
  userListLoading.value = true
  try {
    const params = { page, page_size: userPageSize }
    if (userListQuery.value.trim()) params.q = userListQuery.value.trim()
    if (userSort.value) params.sort = userSort.value
    const data = await adminAPI.listUsers(params, adminKey.value)
    userList.value = data.items || []
    userTotal.value = data.total || 0
    userPage.value = data.page || page
  } catch (err) {
    showMessage(err.response?.data?.detail || '加载用户列表失败', 'error')
  } finally {
    userListLoading.value = false
  }
}

// 从列表里点某个用户 → 直接进入下方的用户信息/操作区
const selectUserFromList = (u) => {
  user.value = u
  searchQuery.value = u.email || u.phone || ''
}

// 操作完成后刷新详情 + 列表（列表里点开的用户没有 searchQuery 也能刷）
const refreshUser = async () => {
  if (!user.value) return
  const q = user.value.email || user.value.phone
  if (q) {
    searchQuery.value = q
    await lookupUser()
  }
  await loadUsers(userPage.value)
}


const formatDate = (d) => d ? new Date(d).toLocaleString('zh-CN') : ''
// 回合时间：2026-12-24 15:36（取到分钟，避免每行过长）
const fmtTurnTime = (d) => (d || '').slice(0, 16).replace('T', ' ')

const lookupUser = async () => {
  if (!searchQuery.value.trim()) { showMessage('请输入邮箱或手机号', 'error'); return }
  lookingUp.value = true; user.value = null
  try {
    user.value = await adminAPI.lookupUser(searchQuery.value.trim(), adminKey.value)
  } catch (err) {
    showMessage(err.response?.data?.detail || '查找失败', 'error')
  } finally { lookingUp.value = false }
}

const addQuota = async () => {
  if (!quotaAmount.value || quotaAmount.value < 1) return
  addingQuota.value = true
  try {
    const r = await adminAPI.addQuota(user.value.id, quotaAmount.value, adminKey.value)
    showMessage(r.message || '追加成功'); quotaAmount.value = null; await refreshUser()
  } catch (err) { showMessage(err.response?.data?.detail || '操作失败', 'error') }
  finally { addingQuota.value = false }
}

// 上架 / 下架：只动 is_active，不删内容
const toggleNovelActive = async (novel) => {
  const next = novel.is_active === false
  try {
    const updated = await adminAPI.updateNovel(novel.id, { is_active: next }, adminKey.value)
    const idx = novels.value.findIndex((x) => x.id === novel.id)
    if (idx >= 0) novels.value[idx] = { ...novels.value[idx], ...updated }
    if (selectedNovel.value?.id === novel.id) selectedNovel.value = novels.value[idx]
    showMessage(next ? `已上架「${novel.name}」` : `已下架「${novel.name}」`)
  } catch (err) {
    showMessage(err.response?.data?.detail || '操作失败', 'error')
  }
}

const setUnlimited = async (days = 30) => {
  settingUnlimited.value = true
  try { await adminAPI.setUnlimited(user.value.id, adminKey.value, days); showMessage(`已开通 ${days} 天不限次`); await refreshUser() }
  catch (err) { showMessage(err.response?.data?.detail || '操作失败', 'error') }
  finally { settingUnlimited.value = false }
}

const cancelUnlimited = async () => {
  cancelingUnlimited.value = true
  try { await adminAPI.cancelUnlimited(user.value.id, adminKey.value); showMessage('已取消'); await refreshUser() }
  catch (err) { showMessage(err.response?.data?.detail || '操作失败', 'error') }
  finally { cancelingUnlimited.value = false }
}

// ====== 小说/时间线管理 ======
const novels = ref([])
const novelsLoading = ref(false)
const selectedNovel = ref(null)
const timelines = ref([])
const timelinesLoading = ref(false)

const loadNovels = async () => {
  novelsLoading.value = true
  try { novels.value = await adminAPI.listNovels(adminKey.value) }
  catch (err) { showMessage(err.response?.data?.detail || '加载小说失败', 'error') }
  finally { novelsLoading.value = false }
}

const moveNovel = async (index, direction) => {
  const a = novels.value[index]
  const b = novels.value[index + direction]
  if (!a || !b) return
  const tmp = a.sort_order
  // 交换排序值
  await adminAPI.updateNovel(a.id, { sort_order: b.sort_order }, adminKey.value)
  await adminAPI.updateNovel(b.id, { sort_order: tmp }, adminKey.value)
  await loadNovels()
}

const selectNovel = async (n) => {
  selectedNovel.value = n
  timelinesLoading.value = true
  try { timelines.value = await adminAPI.listTimelines(n.id, adminKey.value) }
  catch (err) { showMessage(err.response?.data?.detail || '加载时间节点失败', 'error') }
  finally { timelinesLoading.value = false }
}

// 小说表单
const novelForm = ref(null)
const editingNovel = ref(null)
const novelSaving = ref(false)
const novelFormError = ref('')

const openNovelForm = (n) => {
  editingNovel.value = n || null
  novelForm.value = n
    ? { name: n.name, description: n.description || '', sort_order: n.sort_order }
    : { name: '', description: '', sort_order: 0 }
  novelFormError.value = ''
}

const saveNovel = async () => {
  if (!novelForm.value.name.trim()) { novelFormError.value = '请输入名称'; return }
  novelSaving.value = true; novelFormError.value = ''
  try {
    if (editingNovel.value) {
      await adminAPI.updateNovel(editingNovel.value.id, novelForm.value, adminKey.value)
    } else {
      await adminAPI.createNovel(novelForm.value, adminKey.value)
    }
    novelForm.value = null; editingNovel.value = null
    await loadNovels(); showMessage('保存成功')
  } catch (err) { novelFormError.value = err.response?.data?.detail || '保存失败' }
  finally { novelSaving.value = false }
}

// 时间线表单
const timelineForm = ref(null)
const editingTimeline = ref(null)
const timelineSaving = ref(false)
const timelineFormError = ref('')

const openTimelineForm = (t) => {
  editingTimeline.value = t || null
  timelineForm.value = t
    ? { name: t.name, description: t.description || '', sort_order: t.sort_order }
    : { name: '', description: '', sort_order: 0 }
  timelineFormError.value = ''
}

const saveTimeline = async () => {
  if (!timelineForm.value.name.trim()) { timelineFormError.value = '请输入名称'; return }
  timelineSaving.value = true; timelineFormError.value = ''
  try {
    if (editingTimeline.value) {
      await adminAPI.updateTimeline(editingTimeline.value.id, timelineForm.value, adminKey.value)
    } else {
      await adminAPI.createTimeline({ ...timelineForm.value, novel_id: selectedNovel.value.id }, adminKey.value)
    }
    timelineForm.value = null; editingTimeline.value = null
    await selectNovel(selectedNovel.value); showMessage('保存成功')
  } catch (err) { timelineFormError.value = err.response?.data?.detail || '保存失败' }
  finally { timelineSaving.value = false }
}

// 删除
const deleteTarget = ref(null)
const deleting = ref(false)
const deleteError = ref('')

const deleteNovelConfirm = (n) => { deleteTarget.value = { ...n, _type: 'novel' }; deleteError.value = '' }
const deleteTimelineConfirm = (t) => { deleteTarget.value = { ...t, _type: 'timeline' }; deleteError.value = '' }

const execDelete = async () => {
  deleting.value = true; deleteError.value = ''
  try {
    if (deleteTarget.value._type === 'novel') {
      await adminAPI.deleteNovel(deleteTarget.value.id, adminKey.value)
      selectedNovel.value = null; timelines.value = []
      await loadNovels()
    } else {
      await adminAPI.deleteTimeline(deleteTarget.value.id, adminKey.value)
      await selectNovel(selectedNovel.value)
    }
    deleteTarget.value = null; showMessage('已删除')
  } catch (err) { deleteError.value = err.response?.data?.detail || '删除失败' }
  finally { deleting.value = false }
}

// ====== 角色管理 ======
const adminCharacters = ref([])
const adminCharactersLoading = ref(false)
const charFilterNovel = ref('')
const charFilterSearch = ref('')
const charForm = ref(null)
const editingChar = ref(null)
const charSaving = ref(false)
const charFormError = ref('')
const charDeleteTarget = ref(null)

const loadAdminCharacters = async () => {
  adminCharactersLoading.value = true
  try {
    const params = {}
    if (charFilterNovel.value) params.novel = charFilterNovel.value
    if (charFilterSearch.value) params.search = charFilterSearch.value
    adminCharacters.value = await adminAPI.listCharacters(params, adminKey.value)
  } catch (err) { showMessage(err.response?.data?.detail || '加载角色失败', 'error') }
  finally { adminCharactersLoading.value = false }
}

const openCharForm = (c) => {
  editingChar.value = c || null
  charForm.value = c
    ? {
        novel: c.novel, name: c.name, gender: c.gender, age: c.age,
        rank: c.rank, background: c.background || '', starting_points: c.starting_points,
        timelines: c.timelines.map(t => ({ ...t })),
      }
    : {
        novel: '', name: '', gender: '男性', age: 25, rank: '未知',
        background: '', starting_points: 0, timelines: [],
      }
  charFormError.value = ''
}

const addTimelineEntry = () => {
  charForm.value.timelines.push({ timeline: '', background: '', initial_scene: '' })
}

const saveChar = async () => {
  if (!charForm.value.name.trim()) { charFormError.value = '请输入角色姓名'; return }
  if (!charForm.value.novel.trim()) { charFormError.value = '请输入小说名称'; return }
  charSaving.value = true; charFormError.value = ''
  try {
    if (editingChar.value) {
      await adminAPI.updateCharacter(editingChar.value.id, charForm.value, adminKey.value)
    } else {
      await adminAPI.createCharacter(charForm.value, adminKey.value)
    }
    charForm.value = null; editingChar.value = null
    await loadAdminCharacters(); showMessage('保存成功')
  } catch (err) { charFormError.value = err.response?.data?.detail || '保存失败' }
  finally { charSaving.value = false }
}

const deleteCharConfirm = (c) => { charDeleteTarget.value = c; deleteError.value = '' }

const execCharDelete = async () => {
  deleting.value = true; deleteError.value = ''
  try {
    await adminAPI.deleteCharacter(charDeleteTarget.value.id, adminKey.value)
    charDeleteTarget.value = null; await loadAdminCharacters(); showMessage('已删除')
  } catch (err) { deleteError.value = err.response?.data?.detail || '删除失败' }
  finally { deleting.value = false }
}

// ====== 批量导入 ======
const importResult = ref(null)

const downloadTemplate = () => {
  const a = document.createElement('a')
  a.href = `/api/admin/characters/template`
  // Pass admin key via query param for simplicity
  a.href += `?token=${encodeURIComponent(adminKey.value)}`
  // Actually, we need to use the header. Let's use a fetch-based download instead.
  // Since it's a GET with header, we use fetch + blob
  fetch('/api/admin/character-template', {
    headers: { 'X-Admin-Key': adminKey.value }
  })
    .then(r => {
      if (!r.ok) throw new Error('下载失败')
      return r.blob()
    })
    .then(blob => {
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'character_import_template.xlsx'
      a.click()
      URL.revokeObjectURL(url)
    })
    .catch(err => showMessage(err.message || '模板下载失败', 'error'))
}

const handleFileUpload = async (e) => {
  const file = e.target.files?.[0]
  if (!file) return
  importResult.value = null
  try {
    const formData = new FormData()
    formData.append('file', file)
    const resp = await fetch('/api/admin/character-import', {
      method: 'POST',
      headers: { 'X-Admin-Key': adminKey.value },
      body: formData,
    })
    const data = await resp.json()
    if (!resp.ok) throw new Error(data.detail || '导入失败')
    importResult.value = data
    showMessage(data.message)
    await loadAdminCharacters()
  } catch (err) {
    showMessage(err.message || '导入失败', 'error')
  }
  e.target.value = ''  // reset file input
}

// ====== 初始化 ======
watch(authenticated, (val) => {
  if (val) { loadNovels(); loadAdminCharacters() }
})
</script>

<style scoped>
.admin-page {
  min-height: 100vh;
  background: #0d1117;
  color: #c9d1d9;
}

/* ===== 密钥门控 ===== */
.gate-overlay {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  padding: 2rem;
}

.gate-card {
  background: #161b22;
  border: 1px solid #30363d;
  border-radius: 12px;
  padding: 3rem;
  max-width: 440px;
  width: 100%;
  text-align: center;
}

.gate-card h1 { font-size: 1.6rem; margin-bottom: 0.5rem; }
.gate-desc { color: #8b949e; margin-bottom: 1.5rem; }

.gate-row {
  display: flex;
  gap: 0.75rem;
}

.gate-row .input {
  flex: 1;
  padding: 10px 14px;
  border-radius: 8px;
  border: 1px solid #30363d;
  background: #0d1117;
  color: #c9d1d9;
  font-size: 0.95rem;
}

/* ===== 顶部栏 ===== */
.top-bar {
  display: flex;
  align-items: center;
  gap: 1.5rem;
  padding: 16px 28px;
  background: #161b22;
  border-bottom: 1px solid #30363d;
  position: sticky;
  top: 0;
  z-index: 100;
}

.top-bar h1 { font-size: 1.2rem; margin: 0; white-space: nowrap; }

.tab-nav { display: flex; gap: 4px; }

.tab-btn {
  padding: 7px 18px;
  border: 1px solid transparent;
  background: transparent;
  color: #8b949e;
  border-radius: 6px;
  cursor: pointer;
  font-size: 0.9rem;
  transition: all 0.2s;
}

.tab-btn:hover { color: #c9d1d9; background: rgba(255,255,255,0.05); }
.tab-btn.active { color: #58a6ff; background: rgba(88,166,255,0.1); border-color: rgba(88,166,255,0.3); }

.back-link {
  margin-left: auto;
  color: #8b949e;
  text-decoration: none;
  font-size: 0.9rem;
}

.back-link:hover { color: #58a6ff; }

/* ===== Tab 内容 ===== */
.tab-content {
  max-width: 1200px;
  margin: 0 auto;
  padding: 24px;
}

/* ===== 卡片 ===== */
.card {
  background: #161b22;
  border: 1px solid #30363d;
  border-radius: 10px;
  padding: 20px 24px;
  margin-bottom: 20px;
}

.card h3 { margin: 0 0 16px; font-size: 1.05rem; }
.card h4 { margin: 0 0 10px; font-size: 0.95rem; }

/* ===== 表单 ===== */
.input, select {
  padding: 8px 12px;
  border-radius: 6px;
  border: 1px solid #30363d;
  background: #0d1117;
  color: #c9d1d9;
  font-size: 0.9rem;
  outline: none;
  width: 100%;
  box-sizing: border-box;
}

.input:focus, select:focus { border-color: #58a6ff; }

select option { background: #161b22; color: #c9d1d9; }

textarea.input { resize: vertical; font-family: inherit; }

.input-group { margin-bottom: 12px; }
.input-group label { display: block; font-size: 0.82rem; margin-bottom: 4px; color: #8b949e; }

/* ===== 按钮 ===== */
.btn {
  padding: 8px 16px;
  border-radius: 6px;
  border: 1px solid #30363d;
  background: #21262d;
  color: #c9d1d9;
  cursor: pointer;
  font-size: 0.88rem;
  transition: all 0.15s;
}
.btn:hover { background: #30363d; }
.btn:disabled { opacity: 0.5; cursor: default; }

.btn-primary { background: #238636; border-color: #2ea043; color: white; }
.btn-primary:hover { background: #2ea043; }

.btn-secondary { background: #30363d; }

.btn-sm { padding: 5px 12px; font-size: 0.82rem; }

.btn-delete-danger { background: #da3633; border-color: #f85149; color: white; }
.btn-delete-danger:hover { background: #f85149; }

.btn-icon { background: none; border: none; cursor: pointer; font-size: 1rem; padding: 2px 4px; }

/* ===== 用户管理 ===== */
.lookup-row { display: flex; gap: 0.75rem; }
.lookup-row .input { flex: 1; max-width: 400px; }

.user-detail { padding: 0.5rem 0; }
.stat-item { display: flex; justify-content: space-between; padding: 0.5rem 0; border-bottom: 1px solid #21262d; }
.stat-label { font-weight: 600; color: #c9d1d9; }
.stat-value { color: #8b949e; }

.actions { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; margin-top: 16px; }
.action-card { padding: 16px; border: 1px solid #30363d; border-radius: 8px; background: #0d1117; }
.action-row { display: flex; gap: 0.75rem; align-items: center; }

/* ===== 小说/时间线布局 ===== */
.novel-layout { display: grid; grid-template-columns: 1fr 1.5fr; gap: 20px; }

.novel-list, .timeline-panel {
  background: #161b22;
  border: 1px solid #30363d;
  border-radius: 10px;
  padding: 16px;
}

.section-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 14px;
  padding-bottom: 10px;
  border-bottom: 1px solid #21262d;
}
.section-header h3, .section-header h4 { margin: 0; font-size: 1rem; }

.novel-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 6px;
  cursor: pointer;
  transition: background 0.15s;
}
.novel-item:hover { background: #21262d; }
.novel-item.active { background: rgba(88,166,255,0.1); border: 1px solid rgba(88,166,255,0.3); }

.novel-sort {
  font-size: 0.75rem;
  color: #58a6ff;
  background: rgba(88,166,255,0.1);
  padding: 1px 6px;
  border-radius: 4px;
  min-width: 22px;
  text-align: center;
}
.novel-name { font-weight: 600; flex: 1; }
.novel-status {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid transparent;
}
.novel-status.on { color: #7ee787; border-color: rgba(126, 231, 135, 0.4); }
.novel-status.off { color: #ff9b9b; border-color: rgba(255, 155, 155, 0.4); }
.novel-meta { font-size: 0.82rem; color: #8b949e; }
.novel-actions { display: flex; gap: 4px; opacity: 0.3; transition: opacity 0.15s; }
.novel-item:hover .novel-actions { opacity: 1; }

.timeline-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 12px;
  border-bottom: 1px solid #21262d;
}
.timeline-item:last-child { border-bottom: none; }

.tl-info { display: flex; flex-direction: column; gap: 2px; }
.tl-desc { font-size: 0.82rem; color: #8b949e; }
.tl-sort { font-size: 0.78rem; color: #484f58; }
.tl-actions { display: flex; gap: 4px; }

/* ===== 角色管理 ===== */
.char-toolbar { display: flex; gap: 10px; margin-bottom: 20px; align-items: center; flex-wrap: wrap; }

.char-card {
  background: #161b22;
  border: 1px solid #30363d;
  border-radius: 8px;
  padding: 16px 20px;
  margin-bottom: 12px;
}

.char-main { display: flex; justify-content: space-between; align-items: flex-start; }

.char-info { display: flex; flex-direction: column; gap: 4px; }
.char-info strong { font-size: 1.05rem; }
.char-novel { font-size: 0.82rem; color: #8b949e; }

.char-bg { margin-top: 8px; font-size: 0.85rem; color: #8b949e; }

.char-timelines { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.tl-tag { padding: 2px 10px; background: rgba(88,166,255,0.12); border-radius: 12px; font-size: 0.78rem; color: #58a6ff; }

.char-actions { display: flex; gap: 6px; }

.char-form-grid { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }

.char-timelines-editor { margin-top: 16px; }

.tl-entry {
  border: 1px solid #30363d;
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 10px;
  background: #0d1117;
}

.tl-entry-row { display: flex; gap: 8px; margin-bottom: 8px; align-items: center; }

/* ===== 弹窗 ===== */
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(0,0,0,0.6);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 200;
  padding: 20px;
}

.modal-card {
  background: #161b22;
  border: 1px solid #30363d;
  border-radius: 12px;
  padding: 24px 28px;
  width: 100%;
  max-width: 520px;
  max-height: 85vh;
  overflow-y: auto;
}

.modal-sm { max-width: 400px; }
.modal-lg { max-width: 700px; }

.modal-card h3 { margin: 0 0 16px; font-size: 1.1rem; }
.modal-card p { color: #8b949e; margin-bottom: 16px; }

.modal-actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 20px; }

/* ===== Toast ===== */
.toast {
  position: fixed;
  top: 80px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 300;
  padding: 10px 24px;
  border-radius: 8px;
  font-size: 0.9rem;
  animation: fadeIn 0.2s;
}

.toast-success { background: #238636; color: white; }
.toast-error { background: #da3633; color: white; }

@keyframes fadeIn { from { opacity: 0; transform: translateX(-50%) translateY(-8px); } to { opacity: 1; transform: translateX(-50%) translateY(0); } }

/* ===== 工具类 ===== */
.error-message {
  padding: 0.7rem 1rem;
  background: rgba(248,81,73,0.15);
  border: 1px solid rgba(248,81,73,0.3);
  color: #f85149;
  border-radius: 6px;
  margin-bottom: 12px;
  font-size: 0.85rem;
}

.text-muted { color: #8b949e; }
.badge { padding: 2px 8px; border-radius: 10px; font-size: 0.78rem; background: #21262d; color: #8b949e; }
.badge-success { background: rgba(35,134,54,0.2); color: #3fb950; }

/* ===== 用户列表 ===== */
.user-table {
  margin-top: 0.75rem;
  border: 1px solid #30363d;
  border-radius: 8px;
  overflow: hidden;
}

.user-row {
  display: grid;
  grid-template-columns: 60px 110px minmax(150px, 1fr) 150px 66px 80px 104px 64px;
  gap: 0.5rem;
  align-items: center;
  padding: 10px 14px;
  border-bottom: 1px solid #21262d;
  font-size: 0.88rem;
  cursor: pointer;
  transition: background 0.15s;
}

.user-row:last-child { border-bottom: none; }
.user-row:hover { background: #161b22; }
.user-row.active { background: #1f6feb22; box-shadow: inset 2px 0 0 #58a6ff; }

.user-row-head {
  background: #161b22;
  color: #8b949e;
  font-size: 0.8rem;
  cursor: default;
  font-weight: 600;
}
.user-row-head:hover { background: #161b22; }

.user-account {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 1rem;
  margin-top: 0.9rem;
  font-size: 0.85rem;
}

/* ===== 响应式 ===== */
@media (max-width: 768px) {
  .top-bar { flex-wrap: wrap; gap: 0.75rem; padding: 12px 16px; }
  .top-bar h1 { font-size: 1rem; }
  .tab-btn { font-size: 0.8rem; padding: 5px 12px; }
  .tab-content { padding: 12px; }
  .novel-layout { grid-template-columns: 1fr; }
  .char-form-grid { grid-template-columns: 1fr 1fr; }
  .gate-card { padding: 2rem 1.5rem; }
  /* 窄屏：去掉注册时间列与包月列，保留可用的核心信息 */
  .user-row { grid-template-columns: 54px 1fr 50px 70px 64px; }
  .user-row > span:nth-child(3),
  .user-row > span:nth-child(6) { display: none; }
}

.tier-row { flex-wrap: wrap; gap: 8px; }

.obs-panel { padding: 16px; }
.obs-metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; margin-bottom: 14px; }
.obs-card { background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 10px; padding: 10px 12px; display: flex; flex-direction: column; gap: 4px; }
.obs-card span { font-size: 12px; color: var(--text-secondary); }
.obs-card strong { font-size: 18px; }
.obs-search { display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
.obs-session { display: flex; gap: 12px; flex-wrap: wrap; font-size: 13px; margin-bottom: 12px; color: var(--text-secondary); }
.obs-turn { border-left: 2px solid var(--border-color); padding: 4px 10px; margin-bottom: 6px; font-size: 13px; }
.obs-turn-head { display: flex; gap: 8px; align-items: baseline; }
.obs-turn-head em { color: var(--text-secondary); font-style: normal; font-size: 12px; }
.obs-call { border-bottom: 1px solid var(--border-color); padding: 6px 0; font-size: 13px; }
.obs-call-head { display: flex; gap: 10px; align-items: center; cursor: pointer; flex-wrap: wrap; }
.obs-stage { background: var(--accent-color); color: #fff; border-radius: 6px; padding: 1px 8px; font-size: 12px; }
.obs-stage.bad, .bad { color: #e5484d; }
.obs-trace { font-family: monospace; color: var(--text-secondary); }
.obs-pre { white-space: pre-wrap; background: #0f1115; color: #d7dae0; padding: 10px; border-radius: 8px; max-height: 420px; overflow: auto; font-size: 12px; line-height: 1.5; margin-top: 8px; }

.link-btn { color: var(--accent-color); cursor: pointer; text-decoration: underline dotted; }
.modal-mask { position: fixed; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; z-index: 2000; padding: 16px; }
.sess-modal { background: var(--bg-color); border: 1px solid var(--border-color); border-radius: 12px; width: min(980px, 96vw); max-height: 86vh; display: flex; flex-direction: column; padding: 14px; gap: 10px; }
.sess-head { display: flex; justify-content: space-between; align-items: center; }
.sess-list { display: flex; gap: 8px; overflow-x: auto; padding-bottom: 6px; }
.sess-item { display: flex; flex-direction: column; gap: 2px; min-width: 190px; text-align: left; padding: 8px 10px; border: 1px solid var(--border-color); border-radius: 10px; background: var(--card-bg); cursor: pointer; font-size: 12px; }
.sess-item.active { border-color: var(--accent-color); }
.sess-turns { overflow-y: auto; flex: 1; border-top: 1px solid var(--border-color); padding-top: 8px; }
.turn-row { display: flex; gap: 10px; padding: 8px 0; border-bottom: 1px dashed var(--border-color); }
.turn-time { font-size: 11px; color: var(--text-secondary); margin-bottom: 3px; letter-spacing: 0.2px; }
.turn-index { width: 34px; color: var(--text-secondary); font-size: 12px; }
.turn-body { flex: 1; font-size: 13px; line-height: 1.6; }
.turn-in b, .turn-out b { display: inline-block; width: 44px; color: var(--text-secondary); font-weight: 600; }
.turn-in { margin-bottom: 4px; }

/* ===== 支付审核 ===== */
.tab-badge {
  margin-left: 4px;
  padding: 0 6px;
  border-radius: 999px;
  background: #d9534f;
  color: #fff;
  font-size: 0.68rem;
}

.pay-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}

.pay-filter {
  padding: 6px 14px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 999px;
  background: transparent;
  color: #c9d1d9;
  font-size: 0.8rem;
  cursor: pointer;
}

.pay-filter.active {
  border-color: rgba(88, 166, 255, 0.5);
  background: rgba(88, 166, 255, 0.12);
  color: #58a6ff;
}

.pay-count {
  margin-left: 4px;
  padding: 0 5px;
  border-radius: 999px;
  background: rgba(217, 83, 79, 0.85);
  color: #fff;
  font-size: 0.68rem;
}

.pay-table {
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 8px;
  overflow-x: auto;
}

.pay-row {
  display: grid;
  grid-template-columns: 96px minmax(120px, 1.2fr) 130px 70px minmax(120px, 1.4fr) 190px;
  gap: 8px;
  align-items: center;
  padding: 9px 12px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.06);
  font-size: 0.8rem;
  color: #c9d1d9;
}

.pay-row:last-child { border-bottom: none; }

.pay-head {
  background: rgba(255, 255, 255, 0.04);
  color: #8b949e;
  font-size: 0.75rem;
}

.pay-time { color: #8b949e; font-size: 0.75rem; }
.pay-user { word-break: break-all; }
.pay-note { color: #8b949e; font-size: 0.75rem; }
.pay-actions { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.pay-state { font-size: 0.75rem; color: #8b949e; }

.mini-btn {
  padding: 4px 10px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 6px;
  background: transparent;
  color: #c9d1d9;
  font-size: 0.75rem;
  cursor: pointer;
}

.mini-btn:hover { border-color: rgba(88, 166, 255, 0.5); color: #58a6ff; }
.mini-btn.ok { border-color: rgba(63, 185, 80, 0.5); color: #3fb950; }
.mini-btn.danger { border-color: rgba(248, 81, 73, 0.5); color: #f85149; }

.shot-mask {
  position: fixed;
  inset: 0;
  z-index: 60;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.72);
  padding: 20px;
}

.shot-card {
  max-width: min(720px, 94vw);
  max-height: 92vh;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px;
  border-radius: 10px;
  background: #161b22;
  border: 1px solid rgba(255, 255, 255, 0.1);
}

.shot-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 0.82rem;
  color: #c9d1d9;
}

.shot-img {
  max-width: 100%;
  max-height: 78vh;
  object-fit: contain;
  border-radius: 6px;
  background: #000;
}

/* ===== 活跃用户 ===== */
.active-panel .pay-filter:disabled { opacity: 0.6; cursor: default; }
.active-toolbar { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }

.active-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}

.active-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px 14px;
  border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  background: rgba(255, 255, 255, 0.03);
}

.active-card span { font-size: 0.75rem; color: #8b949e; }
.active-card strong { font-size: 1.6rem; line-height: 1.1; color: #e6edf3; }
.active-card em { font-size: 0.72rem; font-style: normal; color: #8b949e; }

.active-chart-box {
  padding: 14px 14px 10px;
  border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  background: rgba(255, 255, 255, 0.02);
}

.active-chart-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 6px;
  font-size: 0.85rem;
  color: #c9d1d9;
}

.chart-sub { font-size: 0.72rem; color: #8b949e; }
.chart-svg { width: 100%; height: auto; display: block; }
.chart-label { font-size: 10px; fill: #7d8590; }

.chart-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin-top: 8px;
  font-size: 0.78rem;
  color: #c9d1d9;
}

.chart-legend i {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
  margin-right: 5px;
  vertical-align: -1px;
}

.chart-note { margin: 6px 0 0; font-size: 0.72rem; color: #7d8590; line-height: 1.6; }

/* ===== 自建世界 ===== */
.cw-search {
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: rgba(0, 0, 0, 0.25);
  color: #e8e6e3;
  font-size: 0.82rem;
  min-width: 180px;
}
.cw-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
.cw-card {
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  background: rgba(255, 255, 255, 0.035);
}
.cw-card header { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.cw-card header strong { font-size: 0.95rem; color: #f5f2ec; }
.cw-state { font-size: 0.7rem; padding: 2px 8px; border-radius: 999px; border: 1px solid rgba(255, 255, 255, 0.16); color: #a8a49e; white-space: nowrap; }
.cw-state.s-approved { color: #8bd17c; border-color: rgba(139, 209, 124, 0.45); }
.cw-state.s-rejected, .cw-state.s-takedown { color: #ff8a80; border-color: rgba(255, 138, 128, 0.45); }
.cw-state.s-pending_review { color: #ffd479; border-color: rgba(255, 212, 121, 0.45); }
.cw-tag { margin: 6px 0 4px; font-size: 0.82rem; color: #cdc9c3; }
.cw-user { margin: 0 0 6px; font-size: 0.74rem; color: #8f8b85; }
.cw-review { margin: 0 0 8px; font-size: 0.78rem; line-height: 1.6; color: #ff9b93; }
.cw-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.cw-detail { max-width: 720px; width: 92vw; }
.cw-detail-body { max-height: 70vh; overflow-y: auto; padding: 4px 2px 8px; font-size: 0.86rem; line-height: 1.8; color: #cdc9c3; }
.cw-detail-body h4 { margin: 14px 0 4px; font-size: 0.88rem; color: #f0e6d3; }
.cw-pre { margin: 0; white-space: pre-wrap; }
.cw-mission { margin: 4px 0 0; font-size: 0.8rem; color: #ffd479; }

/* ===== 世界评价管理 ===== */
.ar-total { font-size: 0.76rem; color: #8f8b85; }
.ar-list { display: flex; flex-direction: column; gap: 8px; }
.ar-row {
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.09);
  background: rgba(255, 255, 255, 0.03);
}
.ar-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 0.78rem; color: #a8a49e; }
.ar-world { color: #f0e6d3; }
.ar-score { color: #ffd479; font-weight: 600; }
.ar-score.none { color: #8f8b85; font-weight: 400; }
.ar-user { color: #cdc9c3; }
.ar-time { margin-left: auto; color: #8f8b85; font-size: 0.72rem; }
.ar-content { margin: 6px 0 0; font-size: 0.84rem; line-height: 1.75; color: #cdc9c3; white-space: pre-wrap; word-break: break-word; }
</style>

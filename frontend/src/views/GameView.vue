<template>
  <div class="game-immersive" :class="{ 'has-mission': !!mission }">
    <!-- ===== 全屏背景层 ===== -->
    <div
      class="game-bg"
      :style="{ backgroundImage: bgImageStyle }"
    ></div>

    <!-- ===== 顶部信息栏 ===== -->
    <div class="top-bar">
      <div class="top-bar-left">
        <button class="player-chip" @click="openProfile" title="查看角色资料" aria-label="查看角色资料">
          <img v-if="playerAvatar" :src="playerAvatar" :alt="playerName" class="player-avatar">
          <span v-else class="player-avatar player-avatar-fallback">{{ playerInitial }}</span>
        </button>
        <span v-if="isProMode" class="pro-badge" title="专业模式：角色各自行动，结果按依据结算">专业</span>
        <span v-if="gameStore.isGenerating" class="top-streaming-dot" :title="streamStatus"></span>
      </div>
      <div class="top-bar-right">
        <span v-if="quota" :class="['top-stat', 'quota-stat', { 'quota-empty': quota.remaining === 0 && !quota.bonus_actions }]" :title="quotaTitle">
          <template v-if="quota.is_unlimited">♾️ {{ tierLabel }}</template>
          <template v-else-if="quota.plan && quota.plan !== 'none'">♾️ {{ quota.unlimited_used }}/{{ quota.unlimited_cap }}</template>
          <template v-else-if="quota.remaining === null || quota.remaining === undefined">💬 —</template>
          <template v-else>💬 剩 {{ quota.remaining }} 次<template v-if="quota.bonus_actions"> · 🎁{{ quota.bonus_actions }}</template></template>
        </span>
        <span class="top-stat hide-sm">⭐ {{ gameStore.currentSession?.points || 0 }}</span>
        <span class="top-stat hide-sm">🏅 {{ gameStore.currentSession?.achievements?.length || 0 }}</span>
        <button class="top-menu-btn" @click="toggleSound" :title="soundOn ? '关闭音效' : '开启音效'">
          {{ soundOn ? '🔊' : '🔇' }}
        </button>
        <button class="top-menu-btn share-top-btn" @click="openShare" title="生成战报，分享这一局">📤</button>
        <button class="top-menu-btn" @click="openTurns" title="回到之前的回合">⏪</button>
        <button class="top-menu-btn" @click="showSidebar = !showSidebar" title="菜单">
          ☰
        </button>
      </div>
    </div>

    <!-- ===== 使命条 ===== -->
    <div v-if="mission" ref="missionDockEl" class="mission-dock" :style="missionStyle">
      <div
        ref="missionBarEl"
        class="mission-bar"
        :class="{ 'mb-open': missionOpen, 'mb-failed': mission.status === 'failed', 'mb-done': mission.status === 'done', 'mb-dragging': missionDragging }"
        @pointerdown="onMissionPointerDown"
        @click="toggleMission"
      >
        <span class="mb-mark">◎</span>
        <span v-if="campaign" class="mb-chip mb-camp">战役 {{ campaign.beat_index }}/{{ campaign.beat_count }}</span>
        <span v-if="mission.act >= 2" class="mb-chip mb-act">{{ actLabel }}</span>
        <span class="mb-title">{{ mission.title }}</span>
        <span v-if="mission.status === 'done'" class="mb-chip mb-chip-done">使命达成</span>
        <span v-else-if="mission.status === 'failed'" class="mb-chip mb-chip-failed">使命未竟</span>
        <template v-else>
          <span class="mb-chip">阶段 {{ Math.min(mission.stage_index + 1, mission.stage_count) }}/{{ mission.stage_count }}</span>
          <span class="mb-chip mb-days" :class="{ 'mb-urgent': mission.days_left <= 3 }">剩 {{ mission.days_left }} 回合</span>
        </template>
        <span v-if="mission.last_label" class="mb-last" :class="`mb-last-${mission.last_label}`">{{ mission.last_label }}</span>
      </div>

      <div
        v-if="missionOpen"
        ref="missionPanelEl"
        class="mission-panel"
        :class="{ 'panel-up': missionPanelUp }"
      >
        <p v-if="campaign" class="mp-camp">
          第 {{ campaign.beat_index }}/{{ campaign.beat_count }} 幕 · {{ campaign.beat_title }}
          <span v-if="campaign.finished" class="mp-camp-done">全剧终</span>
          <span class="mp-camp-goal">{{ campaign.beat_objective }}</span>
          <span v-if="campaign.sources && campaign.sources.length" class="mp-camp-src">史料：{{ campaign.sources.join('、') }}</span>
        </p>
        <p v-if="!campaign" class="mp-goal">{{ mission.goal }}</p>
        <ol class="mp-stages">
        <li
          v-for="(stage, i) in mission.stages"
          :key="i"
          :class="{ 'mp-done': i < mission.stage_index, 'mp-current': i === mission.stage_index }"
        >
          <span class="mp-dot">{{ i < mission.stage_index ? '✓' : i + 1 }}</span>{{ stage }}
        </li>
      </ol>
        <p class="mp-stakes">赌注：{{ mission.stakes }}</p>
        <p v-if="mission.last_note" class="mp-note">上一回合：{{ mission.last_note }}</p>
      </div>
    </div>

    <!-- ===== 剧情文字浮层（居中，固定尺寸，带滑动） ===== -->
    <div v-if="currentScene" class="story-overlay" :class="{ 'is-hidden': immersive }">
      <button
        v-if="!immersive"
        class="story-hide-btn"
        title="隐藏剧情，看完整背景图"
        aria-label="隐藏剧情"
        @click="toggleImmersive"
      >👁</button>
      <div class="story-text" ref="storyTextEl">
        <p>{{ displayedScene }}</p>
      </div>
      <Transition name="waiting-quote">
        <aside
          v-if="showWaitingQuote && currentWaitingQuote"
          class="waiting-quote"
          aria-live="polite"
          aria-label="等待剧情生成时的国学名句"
        >
          <div class="waiting-quote-status">
            <span class="waiting-quote-spinner" aria-hidden="true"></span>
            <span>{{ streamStatus }}</span>
          </div>
          <p class="waiting-quote-original">{{ currentWaitingQuote.original }}</p>
          <p class="waiting-quote-translation">{{ currentWaitingQuote.translation }}</p>
          <p class="waiting-quote-source">出自 {{ currentWaitingQuote.source }}</p>
        </aside>
      </Transition>
      <div v-if="proActivity" class="pro-panel">
        <button class="pro-toggle" @click="proOpen = !proOpen">
          ⚔ 本回合公开行动 {{ proOpen ? '▾' : '▸' }}
        </button>
        <div v-if="proOpen" class="pro-body">
          <p v-if="proActivity.brief" class="pro-brief">{{ proActivity.brief }}</p>
          <p v-if="proActivity.pressure" class="pro-pressure">压力：{{ proActivity.pressure }}</p>
          <p v-if="proActivity.charge" class="pro-charge">本回合消耗 {{ proActivity.charge }} 次</p>
          <p v-for="c in proActivity.cards" :key="c.character" class="pro-card">
            <strong>{{ c.character }}</strong>{{ c.public ? '：' + c.public : '' }}
          </p>
        </div>
      </div>
    </div>

    <!-- ===== 沉浸模式的恢复按钮（剧情与行动栏都藏起来时） ===== -->
    <button
      v-if="currentScene && immersive && !mission?.ended"
      class="story-restore-btn"
      @click="toggleImmersive"
    >← 显示剧情</button>

    <!-- ===== 终局面板 ===== -->
    <div v-if="mission?.ended" class="ending-mask">
      <div class="ending-card">
        <p class="ending-kicker">— 终局 —</p>
        <h2 class="ending-title">{{ gameStore.currentSession?.character_name }} 死了</h2>
        <p class="ending-line">{{ endingLine }}</p>
        <div class="ending-stats">
          <div><span class="es-num">{{ gameStore.currentSession?.points || 0 }}</span><span class="es-label">积分</span></div>
          <div><span class="es-num">{{ gameStore.currentSession?.achievements?.length || 0 }}</span><span class="es-label">成就</span></div>
        </div>
        <div class="ending-actions">
          <button class="ending-btn primary" @click="openShare">生成战报</button>
          <button class="ending-btn" @click="restartSameCharacter">用同一个角色重开</button>
          <button class="ending-btn" @click="backToHome">回到主界面</button>
        </div>
        <p class="ending-hint">这一局已经存档，可在「我的游戏」里回看</p>
      </div>
    </div>

    <!-- ===== 底部行动栏 ===== -->
    <div
      v-if="currentScene && !mission?.ended"
      class="bottom-bar"
      :class="{ 'is-hidden': immersive }"
      ref="bottomBarEl"
    >
      <!-- 稀有事件：使命阶段达成，提示可以做战报（停在行动栏内部，不遮按钮） -->
      <div v-if="shareHint" class="share-hint">
        <span class="sh-dot"></span>
        <span class="sh-text">使命阶段「{{ shareHint.stage }}」已达成</span>
        <button class="sh-btn" @click="shareHint = null; openShare()">做成战报</button>
        <button class="sh-x" aria-label="关闭" @click="shareHint = null">×</button>
      </div>

      <div class="action-buttons">
        <button
          v-for="(choice, index) in currentScene.choices"
          :key="index"
          @click="performAction(choice)"
          :disabled="gameStore.isGenerating || isAwaitingOptions"
          class="action-btn"
        >
          {{ choice }}
        </button>
        <button
          v-if="isAwaitingOptions || !currentScene.choices?.length"
          class="action-btn"
          disabled
        >
          正在生成行动选项...
        </button>
      </div>

      <div class="free-action-row">
        <textarea
          ref="actionTextarea"
          v-model="customAction"
          class="free-action-input"
          placeholder="输入自定义行动..."
          maxlength="200"
          rows="1"
          @input="autoResize"
          @keyup.enter.exact="performCustomAction"
        ></textarea>
        <button
          @click="performCustomAction"
          class="free-action-submit"
          :disabled="gameStore.isGenerating || isAwaitingOptions || !customAction.trim()
            || (gameStore.currentSession?.points ?? 0) < FREE_ACTION_COST"
        >
          执行
        </button>
      </div>
      <p class="free-action-hint">
        自由行动消耗 {{ FREE_ACTION_COST }} 积分（当前 {{ gameStore.currentSession?.points ?? 0 }}）；
        点选项行动不消耗
      </p>
    </div>

    <!-- 加载失败 -->
    <div v-if="loadFailed && !currentScene" class="initial-hint">
      <p class="load-failed-text">{{ error }}</p>
      <div class="load-failed-actions">
        <button class="load-failed-btn" @click="goMyGames">去我的游戏</button>
        <button class="load-failed-btn ghost" @click="backToHome">回到主界面</button>
      </div>
    </div>

    <!-- 无场景（初始加载） -->
    <div v-else-if="!currentScene && !gameStore.isGenerating" class="initial-hint">
      <p>加载游戏中...</p>
    </div>

    <!-- 错误提示 -->
    <Transition name="fade">
      <div v-if="error" class="error-toast">
        <p>{{ error }}</p>
        <router-link v-if="needsLogin" :to="{ path: '/login', query: { redirect: route.fullPath } }" class="error-login-link">前往登录</router-link>
        <button @click="error = ''" class="error-close">✕</button>
      </div>
    </Transition>

    <!-- 登录用户次数用完：弹窗直接给三档价 + 一键复制开通信息 -->
      <div v-if="showQuotaModal" class="quota-modal-mask" @click.self="showQuotaModal = false">
        <div class="quota-modal">
          <div class="quota-modal-icon">{{ capReached ? '🛡️' : '⏳' }}</div>
          <h3>{{ capReached ? (isTopTier ? '今天的额度用完了' : '今天的会员额度用完了') : '今天的次数用完了' }}</h3>
          <p v-if="capReached" class="quota-modal-desc">
            <template v-if="isTopTier">
              {{ tierName }}每天 {{ capValue }} 次行动，今天已经用满，明天 0 点自动恢复。
              这个额度正常手速碰不到；确实需要更多，可以加作者 QQ 说明用途。
            </template>
            <template v-else>
              你的{{ tierName }}每天含 {{ capValue }} 次行动。战役/专业一回合 3–6 次，很快就到底了。
              <strong>升到更高档可以接着打</strong>，也可以等明天 0 点恢复。
            </template>
          </p>
          <p v-else class="quota-modal-desc">
            每天 0 点自动恢复。想现在继续，选一档，扫码付款后把「付款成功」截图传上来，我核对后开通。
          </p>

          <!-- 积分兑换行动次数：仅娱乐模式非战役；入口只在次数用完后出现 -->
          <div v-if="authStore.isAuthenticated && exchangeInfo" class="exchange-box">
            <div class="exchange-title">🎁 用积分兑换行动次数</div>

            <div v-if="exchangeSuccess" class="exchange-ok">
              <p>✅ 已成功兑换 1 次行动：扣除 {{ exchangeInfo.price }} 积分，本局现有 {{ exchangeInfo.bonus_actions }} 次兑换行动可用。</p>
              <div class="exchange-actions">
                <button class="btn-exchange" @click="showQuotaModal = false">去行动</button>
              </div>
            </div>

            <template v-else-if="exchangeInfo.eligible">
              <p class="exchange-desc">
                {{ exchangeInfo.price }} 积分 = 本局 1 次行动；只能用于当前存档，删档不退。战役与专业模式不支持兑换。
              </p>
              <p class="exchange-meta">
                当前积分 <strong>{{ exchangeInfo.points }}</strong> · 今日已兑换 {{ exchangeInfo.exchanged_today }}/{{ exchangeInfo.daily_limit }} 次 · 本局已有 {{ exchangeInfo.bonus_actions }} 次
              </p>
              <div v-if="!showExchangeConfirm" class="exchange-actions">
                <button class="btn-exchange" @click="showExchangeConfirm = true">用 {{ exchangeInfo.price }} 积分换 1 次行动</button>
              </div>
              <div v-else class="exchange-confirm">
                <p>
                  确认扣 <strong>{{ exchangeInfo.price }} 积分</strong>，获得本局 1 次行动？<br>
                  兑换后积分与天梯分数立即减少；次数只能用于当前存档，删除存档不退还；行动失败或被内容审核拦截不扣这次数。
                </p>
                <p v-if="exchangeError" class="exchange-err">{{ exchangeError }}</p>
                <div class="exchange-actions">
                  <button class="btn-exchange" :disabled="exchangeSubmitting" @click="doExchange">
                    {{ exchangeSubmitting ? '兑换中…' : '确认兑换' }}
                  </button>
                  <button class="btn-exchange-cancel" :disabled="exchangeSubmitting" @click="showExchangeConfirm = false">取消</button>
                </div>
              </div>
            </template>

            <p v-else class="exchange-desc exchange-na">{{ exchangeReason }}</p>
          </div>

          <div v-if="modalPlans.length" class="plan-list">
            <button
              v-for="plan in modalPlans"
              :key="plan.id"
              :class="['plan-row', { picked: selectedPlan === plan.id }]"
              @click="selectedPlan = plan.id"
            >
              <span class="plan-name">{{ plan.name }}</span>
              <span class="plan-price">¥{{ plan.price }}</span>
              <span class="plan-tag">{{ plan.tag }}</span>
            </button>
          </div>

          <p v-if="!authStore.isAuthenticated" class="quota-modal-tip">
            登录后可以直接扫码付款，订单自动记到你的账号上。
          </p>

          <div v-else-if="!modalPlans.length" class="quota-modal-tip">
            已经是最高档，明天 0 点额度自动恢复。
          </div>

          <div v-else class="pay-inline">
            <div class="pay-method-tabs">
              <button
                v-for="m in PAY_METHODS"
                :key="m.id"
                :class="['pay-method-tab', { active: payMethod === m.id }]"
                @click="payMethod = m.id; payQrBroken = false"
              >
                {{ m.name }}
              </button>
            </div>

            <div class="pay-qr-box">
              <img
                v-if="!payQrBroken"
                :src="qrOf(payMethod)"
                :alt="payMethod === 'wechat' ? '微信收款码' : '支付宝收款码'"
                @error="payQrBroken = true"
              />
              <p v-else class="pay-qr-missing">这个收款码还没配好，换另一种试试。</p>
            </div>

            <p class="pay-amount">
              扫上面付 <strong>¥{{ selectedPlanObj.price }}</strong>（{{ selectedPlanObj.name }}），
              付完把「付款成功」截图传上来
            </p>

            <label class="pay-file-row">
              <span class="pay-file-btn">{{ payFile ? '已选截图' : '选择付款截图' }}</span>
              <input type="file" accept="image/*" @change="onPayFile" />
              <em v-if="payFile" class="pay-file-name">{{ payFile.name }}</em>
            </label>

            <p v-if="payError" class="pay-error">{{ payError }}</p>
            <p v-if="payOk" class="pay-ok">{{ payOk }}</p>
          </div>

          <div class="quota-modal-actions">
            <button
              v-if="authStore.isAuthenticated"
              class="btn-pricing"
              :disabled="paySubmitting || !payFile"
              @click="submitQuotaPay"
            >
              {{ paySubmitting ? '提交中…' : '提交，等作者审核' }}
            </button>
            <router-link
              v-else
              class="btn-pricing"
              :to="{ path: '/login', query: { redirect: route.fullPath } }"
            >
              去登录再付款
            </router-link>
            <button class="btn-later" @click="showQuotaModal = false">明天再说</button>
          </div>

          <p class="quota-modal-tip">
            核对金额后开通，通常当天生效；截图只用来核这一笔，不会公开。
          </p>
        </div>
      </div>

    <!-- 当前角色详情 -->
    <Transition name="fade">
      <div v-if="showProfile" class="quota-modal-mask" @click.self="showProfile = false">
        <div class="profile-modal">
          <div class="profile-head">
            <img v-if="playerAvatar" :src="playerAvatar" :alt="playerName" class="profile-avatar">
            <span v-else class="profile-avatar profile-avatar-fallback">{{ playerInitial }}</span>
            <div class="profile-title">
              <h3>{{ playerName }}</h3>
              <p>{{ profileRank }} · {{ gameStore.currentSession?.novel }}</p>
              <p class="profile-timeline">{{ gameStore.currentSession?.timeline }}</p>
            </div>
          </div>

          <div class="profile-stats">
            <div><span class="ps-num">{{ playerGender }}</span><span class="ps-label">性别</span></div>
            <div v-if="playerAge !== '—'"><span class="ps-num">{{ playerAge }}</span><span class="ps-label">年龄</span></div>
            <div><span class="ps-num">{{ gameStore.currentSession?.points || 0 }}</span><span class="ps-label">积分</span></div>
            <div><span class="ps-num">{{ currentTurn ?? '—' }}</span><span class="ps-label">已过回合</span></div>
          </div>

          <div v-if="currentMission" class="profile-mission">
            <span class="pm-label">当前使命</span>
            <strong>{{ currentMission.title }}</strong>
            <p>{{ currentMission.goal }}</p>
            <p class="pm-meta">
              阶段 {{ (currentMission.stage_index || 0) + 1 }}/{{ currentMission.stage_count || 3 }}
              · 剩 {{ currentMission.days_left ?? '—' }} 回合
            </p>
          </div>

          <div v-if="playerBackground" class="profile-bg">
            <h4>角色背景</h4>
            <p>{{ playerBackground }}</p>
          </div>

          <div class="profile-actions">
            <button class="btn-relations" @click="goRelations">人物关系</button>
            <button class="btn-later" @click="showProfile = false">关闭</button>
          </div>
        </div>
      </div>
    </Transition>

    <!-- 回合回溯 -->
    <Transition name="fade">
      <div v-if="showTurnsPanel" class="quota-modal-mask" @click.self="closeTurns">
        <div class="quota-modal turns-modal">
          <h3>⏪ 回到之前的回合</h3>
          <p class="quota-modal-desc">
            选一个回合重来，之后的剧情会被丢弃，积分和成就一起回退。<br>
            <span class="turns-note">回溯不消耗次数</span>
          </p>

          <div class="turns-list">
            <button
              v-for="t in turns"
              :key="t.turn_index"
              class="turn-item"
              :class="{ 'turn-current': t.is_current, 'turn-selected': rewindTarget === t.turn_index }"
              @click="rewindTarget = t.turn_index"
            >
              <div class="turn-head">
                <span class="turn-no">{{ t.turn_index === 0 ? '🎬 开局' : `第 ${t.turn_index} 回合` }}</span>
                <span v-if="t.points_awarded" class="turn-points" :class="{ negative: t.points_awarded < 0 }">{{ t.points_awarded > 0 ? '+' : '' }}{{ t.points_awarded }}</span>
                <span v-if="t.is_current" class="turn-now">当前</span>
              </div>
              <div class="turn-preview">{{ t.preview }}</div>
              <div v-if="t.choice" class="turn-choice">你当时选了：{{ t.choice }}</div>
            </button>
            <p v-if="!turns.length" class="turns-empty">还没有回合记录</p>
          </div>

          <div class="quota-modal-actions">
            <button
              class="btn-copy-qq"
              :disabled="rewinding || rewindTarget === null || rewindTarget === currentTurn"
              @click="doRewind"
            >
              {{ rewinding ? '回溯中…' : (rewindTarget === currentTurn ? '已经在当前回合' : '回到这一回合') }}
            </button>
            <button class="btn-later" @click="closeTurns">取消</button>
          </div>
        </div>
      </div>
    </Transition>

    <!-- ===== 侧边栏（滑出） ===== -->
    <Transition name="panel-slide">
      <div v-if="showSidebar" class="sidebar-panel" @click.self="showSidebar = false">
        <div class="sidebar-inner">
          <div class="sidebar-header">
            <h2>📜 角色信息</h2>
            <button @click="showSidebar = false" class="sidebar-close">✕</button>
          </div>

          <div class="sidebar-section">
            <div class="stat-item">
              <span>姓名</span>
              <span class="stat-value">{{ gameStore.currentSession?.character_name }}</span>
            </div>
            <div class="stat-item">
              <span>身份</span>
              <span class="stat-value">{{ gameStore.currentSession?.character_rank }}</span>
            </div>
            <div class="stat-item">
              <span>世界</span>
              <span class="stat-value">{{ gameStore.currentSession?.novel }}</span>
            </div>
            <div class="stat-item">
              <span>时间节点</span>
              <span class="stat-value">{{ gameStore.currentSession?.timeline }}</span>
            </div>
          </div>

          <div v-if="worldIntro" class="sidebar-section">
            <h3>📖 世界简介</h3>
            <p class="sidebar-intro">{{ worldIntro }}</p>
          </div>

          <div class="sidebar-section">
            <h3>🏅 成就列表</h3>
            <ul class="achievement-list">
              <li
                v-for="(achievement, index) in gameStore.currentSession?.achievements"
                :key="index"
                class="achievement-item"
              >
                {{ achievement }}
              </li>
            </ul>
            <div v-if="!gameStore.currentSession?.achievements?.length" class="text-muted">
              暂无成就
            </div>
          </div>

          <div class="sidebar-section sidebar-actions">
            <router-link to="/character-relations" class="sidebar-link" @click="showSidebar = false">
              👥 人物关系
            </router-link>
            <router-link v-if="authStore.isAuthenticated" to="/my-games" class="sidebar-link" @click="showSidebar = false">
              📋 我的游戏
            </router-link>
            <button @click="showSidebar = false; openTurns()" class="sidebar-link">
              ⏪ 回到之前的回合
            </button>
            <button @click="showSidebar = false; openShare()" class="sidebar-link">
              📤 生成战报，分享这一局
            </button>
            <button @click="backToHome" class="sidebar-link">
              ← 回到主界面
            </button>
            <p class="sidebar-hint">进度已自动保存，可在「我的游戏」继续</p>
          </div>
        </div>
      </div>
    </Transition>

    <!-- ===== 成就解锁 Toast ===== -->
    <Transition name="toast">
      <div v-if="achievementToast?.visible" class="achievement-toast">
        <span class="toast-icon">🏆</span>
        <span class="toast-text">成就解锁：{{ achievementToast.name }}</span>
      </div>
    </Transition>

    <!-- 分享战报：任意回合都能生成，不打断剧情 -->
    <ShareCardEditor
      v-if="showShareEditor && gameStore.currentSession"
      :session="gameStore.currentSession"
      @close="showShareEditor = false"
    />

    <!-- 账号封禁提示 -->
    <div v-if="bannedNotice" class="ban-mask">
      <div class="ban-card">
        <h3>账号已被封禁</h3>
        <p>你提交的内容违反了内容规范，账号已停止使用。</p>
        <p>如有异议，请联系作者申诉：</p>
        <p class="ban-qq">QQ {{ bannedQQ }}</p>
        <div class="ban-actions">
          <button class="btn btn-primary" @click="bannedNotice = false">我知道了</button>
        </div>
      </div>
    </div>
  </div>
  </template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useGameStore } from '@/stores/game'
import { useAuthStore } from '@/stores/auth'
import { gameAPI, communityAPI, paymentAPI } from '@/api'
import { WORLD_AMBIENCE, AMBIENCE_VOLUME, AMBIENCE_DUCKED } from '@/content/ambience'
import WAITING_QUOTES from '@/content/waiting_quotes.json'
import { createQuoteShuffler } from '@/content/quoteOrder'
import ShareCardEditor from '@/components/ShareCardEditor.vue'
import { WORLD_ART, heroOf, thumbOf, captionOf, bgLayers } from '@/utils/worldArt'
import { PLANS } from '@/content/pricing'
import { AUTHOR_QQ } from '@/content/contact'

const FREE_ACTION_COST = 8
const bannedNotice = ref(false)
const bannedQQ = AUTHOR_QQ

const router = useRouter()
const route = useRoute()
const gameStore = useGameStore()
const authStore = useAuthStore()

const customAction = ref('')
const actionTextarea = ref(null)
const error = ref('')
const needsLogin = ref(false)
const loadFailed = ref(false)

// 登录用户次数用完 → 弹窗引导充值
const QQ_NUMBER = AUTHOR_QQ
const showProfile = ref(false)
const playerAvatar = ref('')
const showQuotaModal = ref(false)
const playerName = computed(() => gameStore.currentSession?.character_name || '我')

// 世界简介：按当前对局的世界名，从 /api/game/novels 的 intro 取（自建世界没有就是空）
const worldIntros = ref({})
const worldIntro = computed(() => worldIntros.value[gameStore.currentSession?.novel] || '')
const loadWorldIntros = async () => {
  if (Object.keys(worldIntros.value).length) return
  try {
    const list = await gameAPI.getNovels()
    const map = {}
    ;(list || []).forEach((n) => { if (n.intro) map[n.novel_name] = n.intro })
    worldIntros.value = map
  } catch (e) { /* 简介加载失败不影响游戏 */ }
}
const playerInitial = computed(() => (playerName.value || '我').trim().slice(0, 1))
const profileRank = computed(() => gameStore.currentSession?.character_rank || '身份未定')
const playerGender = computed(() => gameStore.currentSession?.character_gender || '—')
const playerAge = computed(() => gameStore.currentSession?.character_age ?? '—')
const playerBackground = computed(() => gameStore.currentSession?.character_background || '')
const currentMission = computed(() => {
  const session = gameStore.currentSession
  return session?.mission_state?.mission || session?.current_scene?.mission || null
})

const goRelations = () => {
  const s = gameStore.currentSession
  if (!s) return
  showProfile.value = false
  router.push({ path: '/character-relations', query: { novel: s.novel, name: s.character_name, timeline: s.timeline } })
}

// 预设角色有头像；自定义角色没有，就用首字兜底
const openProfile = async () => {
  showProfile.value = true
  const sid = gameStore.currentSession?.id
  if (!sid || turns.value.length) return
  try {
    const list = await gameAPI.getTurns(sid)
    turns.value = Array.isArray(list) ? list : []
  } catch {
    /* 只是显示用，拿不到就留「—」 */
  }
}

const loadPlayerAvatar = async () => {
  const session = gameStore.currentSession
  if (!session?.novel || !session?.character_name) return
  try {
    const data = await communityAPI.getWorldCharacters(session.novel)
    const hit = (data.characters || []).find((c) => c.name === session.character_name)
    playerAvatar.value = hit?.image || ''
  } catch {
    playerAvatar.value = ''
  }
}

const goPricing = () => {
  showQuotaModal.value = false
  router.push('/pricing')
}
// 弹窗内直接扫码付款：收款码 + 上传截图
const PAY_METHODS = [
  { id: 'alipay', name: '支付宝' },
  { id: 'wechat', name: '微信支付' }
]
const payMethod = ref('alipay')
const payFile = ref(null)
const payError = ref('')
const payOk = ref('')
const paySubmitting = ref(false)
const payQrBroken = ref(false)
const selectedPlanObj = computed(
  () => paidPlans.value.find((p) => p.id === selectedPlan.value) || paidPlans.value[0] || { name: '', price: '' }
)
const qrOf = (m) => (m === 'wechat' ? '/images/pay/wechat.webp' : '/images/pay/alipay.webp')

const onPayFile = (e) => {
  payFile.value = e.target.files?.[0] || null
  payError.value = ''
  payOk.value = ''
}

const submitQuotaPay = async () => {
  if (!payFile.value) { payError.value = '请先选择付款成功的截图'; return }
  paySubmitting.value = true
  payError.value = ''
  payOk.value = ''
  try {
    const fd = new FormData()
    fd.append('plan', selectedPlan.value)
    fd.append('method', payMethod.value)
    fd.append('payer_note', '对局内弹窗提交')
    fd.append('screenshot', payFile.value)
    await paymentAPI.createOrder(fd)
    payOk.value = '已提交，作者核对后开通（通常当天）'
    payFile.value = null
  } catch (e) {
    payError.value = e?.response?.data?.detail || '提交失败，请稍后再试'
  } finally {
    paySubmitting.value = false
  }
}
// 只列需要付钱的三档；免费档没有购买动作
const paidPlans = computed(() => PLANS.filter((p) => p.id !== 'free'))
const TIER_RANK = { none: 0, standard: 1, plus: 2, pro: 3, max: 4 }
const tierLabel = computed(() => ({ standard: '不限次', plus: 'Plus', pro: 'Pro', max: 'Max' }[quota.value?.plan] || '不限次'))
// 会员额度用满时只推更高档：低档对不限次用户没有意义
const modalPlans = computed(() => {
  if (!capReached.value) return paidPlans.value
  const cur = TIER_RANK[quota.value?.plan] ?? 0
  return paidPlans.value.filter((p) => (TIER_RANK[p.tier] ?? 0) > cur)
})
const capReached = ref(false)
const capIsPlus = ref(false)
const capValue = ref(60)
const tierName = computed(() => ({ standard: '会员', plus: 'Plus 会员', pro: 'Pro 会员', max: 'Max 会员' }[quota.value?.plan] || '会员'))
const isTopTier = computed(() => quota.value?.plan === 'max')
const selectedPlan = ref('month')
const displayedScene = ref('')
const achievementToast = ref(null)
const isAwaitingOptions = ref(false)
const currentSceneImage = ref(null)
const soundOn = ref(localStorage.getItem('sfx_enabled') !== '0')
let lastSfxAt = 0
let lastSfxName = ''
let lastSfxKey = ''
let currentSfxAudio = null

const toggleSound = () => {
  soundOn.value = !soundOn.value
  localStorage.setItem('sfx_enabled', soundOn.value ? '1' : '0')
  if (!soundOn.value) {
    if (currentSfxAudio) {
      currentSfxAudio.pause()
      currentSfxAudio = null
    }
    stopAmbience(400)
  } else if (gameStore.currentSession?.novel) {
    startAmbience(gameStore.currentSession.novel)
  }
}

// 环境音床：每世界一条 20 秒循环，默认开，音量压得很低
let ambientAudio = null
let ambientSrc = ''
let ambientUnlockBound = false
let ambientUnlock = null

const fadeTo = (audio, target, ms = 600) => {
  if (!audio) return
  const from = audio.volume
  const steps = 12
  let i = 0
  const timer = setInterval(() => {
    i += 1
    const v = from + ((target - from) * i) / steps
    audio.volume = Math.min(1, Math.max(0, v))
    if (i >= steps) clearInterval(timer)
  }, ms / steps)
}

const detachUnlock = () => {
  if (!ambientUnlock) return
  document.removeEventListener('pointerdown', ambientUnlock)
  document.removeEventListener('keydown', ambientUnlock)
  ambientUnlock = null
  ambientUnlockBound = false
}

const stopAmbience = (fadeMs = 500) => {
  if (!ambientAudio) return
  const audio = ambientAudio
  ambientAudio = null
  ambientSrc = ''
  fadeTo(audio, 0, fadeMs)
  setTimeout(() => {
    try { audio.pause() } catch { /* 忽略 */ }
  }, fadeMs + 80)
}

const startAmbience = async (novel) => {
  const src = WORLD_AMBIENCE[novel] || ''
  if (!soundOn.value || !src) {
    if (!src) stopAmbience(300)
    return
  }
  if (ambientAudio && ambientSrc === src) {
    if (ambientAudio.paused) ambientAudio.play().catch(() => {})
    return
  }
  stopAmbience(300)
  const audio = new Audio(src)
  audio.loop = true
  audio.muted = true      // 先静音播放：浏览器允许，避免被自动播放策略拦掉
  audio.volume = 0
  ambientAudio = audio
  ambientSrc = src
  const unmute = () => {
    if (!ambientAudio) return
    ambientAudio.muted = false
    fadeTo(ambientAudio, AMBIENCE_VOLUME, 1200)
    detachUnlock()
  }
  try {
    await audio.play()
    // 静音状态下已在播放，等用户第一次交互再出声
    if (!ambientUnlockBound) {
      ambientUnlockBound = true
      ambientUnlock = unmute
      document.addEventListener('pointerdown', ambientUnlock)
      document.addEventListener('keydown', ambientUnlock)
    }
  } catch {
    // 连静音播放都被拒（极少数策略）：退回到「等手势再播」
    if (!ambientUnlockBound) {
      ambientUnlockBound = true
      ambientUnlock = () => {
        if (!ambientAudio) return
        ambientAudio.muted = false
        ambientAudio.play()
          .then(() => {
            fadeTo(ambientAudio, AMBIENCE_VOLUME, 1200)
            detachUnlock()
          })
          .catch(() => {})
      }
      document.addEventListener('pointerdown', ambientUnlock)
      document.addEventListener('keydown', ambientUnlock)
    }
  }
}

// 一回合最多一个短音效；同名 6 秒内不重复，避免连着两回合都在「拔刀」
const playSfx = (sfx, sceneKey = '') => {
  if (!soundOn.value || !sfx?.url) return
  // 同一段剧情（流式结束会和最终结果各触发一次）只响一次
  if (sceneKey && sceneKey === lastSfxKey) return
  if (sceneKey) lastSfxKey = sceneKey
  const now = Date.now()
  if (now - lastSfxAt < 1200) return
  if (sfx.name === lastSfxName && now - lastSfxAt < 6000) return
  lastSfxAt = now
  lastSfxName = sfx.name
  try {
    if (currentSfxAudio) currentSfxAudio.pause()
    // 同一音效连放 3 次：单次太短、一回合只响一下显得单调；
    // 用 ended 事件串起来，比 setTimeout 更贴合真实时长（不同音效长短差很大）。
    const REPEAT = 3
    let played = 0
    const playOnce = () => {
      const audio = new Audio(sfx.url)
      // 后两次略轻，避免像卡带重复
      audio.volume = played === 0 ? 0.5 : 0.42
      currentSfxAudio = audio
      played += 1
      audio.onended = () => {
        if (played < REPEAT) setTimeout(playOnce, 320)
      }
      audio.play().catch(() => { /* 浏览器不给放就静默 */ })
    }
    playOnce()
    // 台词/打斗音效期间把环境音压下去，避免糊在一起（按 3 次的总时长压）
    if (ambientAudio) {
      fadeTo(ambientAudio, AMBIENCE_DUCKED, 200)
      const total = Math.max(1600, ((sfx.duration || 2) * 3 + 0.9) * 1000)
      setTimeout(() => {
        if (ambientAudio) fadeTo(ambientAudio, AMBIENCE_VOLUME, 900)
      }, total)
    }
  } catch {
    /* 播放失败不影响剧情 */
  }
}
const streamStatus = ref('AI正在生成剧情...')
// 专业模式：本回合的公开行动卡（只有公开动作，不含 NPC 私密意图）
const proActivity = ref(null)
const proOpen = ref(true)
const isProMode = computed(() => (gameStore.currentSession?.mode || 'fun') === 'pro')
const showShareEditor = ref(false)

/* ===== 使命条拖拽 ===== */
const MISSION_POS_KEY = 'mission-bar-pos'
const MISSION_BASE_TOP = 52
const missionPos = ref({ x: 0, y: 12 })
const missionDragging = ref(false)
const missionBarEl = ref(null)
const missionDockEl = ref(null)
const missionPanelEl = ref(null)
const missionPanelUp = ref(false)
let missionDrag = null
let missionMoved = false

const clampMissionPos = (x, y) => {
  const vw = window.innerWidth || 360
  const vh = window.innerHeight || 640
  const h = missionBarEl.value?.offsetHeight || 34
  const w = missionBarEl.value?.offsetWidth || 260
  const minX = -vw / 2 + w / 2 + 8
  const maxX = vw / 2 - w / 2 - 8
  const minY = -MISSION_BASE_TOP + 6
  // 底部给行动栏留 120px，别让条子飘到按钮上
  const maxY = vh - MISSION_BASE_TOP - h - 120
  return {
    x: Math.min(maxX, Math.max(minX, x)),
    y: Math.max(minY, Math.min(maxY, y)),
  }
}

const missionStyle = computed(() => ({
  transform: `translate(calc(-50% + ${missionPos.value.x}px), ${missionPos.value.y}px)`,
}))

const refreshPanelSide = async () => {
  if (!missionOpen.value) return
  await nextTick()
  const dock = missionDockEl.value?.getBoundingClientRect()
  const panelH = missionPanelEl.value?.offsetHeight || 200
  if (!dock) return
  const bottomLimit = (window.innerHeight || 640) - 110 // 给行动栏留位置
  missionPanelUp.value = dock.bottom + panelH + 12 > bottomLimit
}

const toggleMission = () => {
  if (missionMoved) { missionMoved = false; return }
  missionOpen.value = !missionOpen.value
  if (missionOpen.value) refreshPanelSide()
}

const onMissionPointerMove = (e) => {
  if (!missionDrag) return
  const dx = e.clientX - missionDrag.sx
  const dy = e.clientY - missionDrag.sy
  if (Math.abs(dx) + Math.abs(dy) > 6) missionMoved = true
  if (missionMoved && e.cancelable) e.preventDefault()
  missionPos.value = clampMissionPos(missionDrag.ox + dx, missionDrag.oy + dy)
  if (missionOpen.value) refreshPanelSide()
}

const onMissionPointerUp = () => {
  window.removeEventListener('pointermove', onMissionPointerMove)
  window.removeEventListener('pointerup', onMissionPointerUp)
  window.removeEventListener('pointercancel', onMissionPointerUp)
  missionDragging.value = false
  missionDrag = null
  try { localStorage.setItem(MISSION_POS_KEY, JSON.stringify(missionPos.value)) } catch (err) { /* 忽略 */ }
  // 只吞掉这次拖拽自己带出来的 click，不影响下一次真正的点按
  if (missionMoved) setTimeout(() => { missionMoved = false }, 0)
}

const onMissionPointerDown = (e) => {
  if (typeof e.button === 'number' && e.button !== 0) return
  missionDrag = { sx: e.clientX, sy: e.clientY, ox: missionPos.value.x, oy: missionPos.value.y }
  missionMoved = false
  missionDragging.value = true
  window.addEventListener('pointermove', onMissionPointerMove, { passive: false })
  window.addEventListener('pointerup', onMissionPointerUp)
  window.addEventListener('pointercancel', onMissionPointerUp)
}

onMounted(() => {
  try {
    const saved = JSON.parse(localStorage.getItem(MISSION_POS_KEY) || 'null')
    if (saved && Number.isFinite(saved.x) && Number.isFinite(saved.y)) {
      missionPos.value = clampMissionPos(saved.x, saved.y)
    }
  } catch (err) { /* 无痕模式忽略 */ }
})
// 战报只在稀有且明确的事件上主动提示：使命阶段达成、角色死亡（终局面板）
const shareHint = ref(null)
const promptedStages = ref(new Set())
const lastStageIdx = ref(-1)

const openShare = () => {
  if (!gameStore.currentSession?.id) return
  showShareEditor.value = true
}

watch(
  () => [gameStore.currentSession?.id, mission.value?.stage_index, mission.value?.ended],
  ([sid, stageIdx, ended], prev) => {
    if (!sid) return
    const prevSid = prev?.[0]
    if (sid !== prevSid) {
      // 换存档：只记录基线，不提示
      promptedStages.value = new Set()
      lastStageIdx.value = Number.isInteger(stageIdx) ? stageIdx : -1
      shareHint.value = null
      return
    }
    if (ended || !Number.isInteger(stageIdx)) return
    const prevIdx = Number.isInteger(lastStageIdx.value) ? lastStageIdx.value : stageIdx
    if (stageIdx > prevIdx && !promptedStages.value.has(stageIdx)) {
      const stages = mission.value?.stages || []
      const name = stages[stageIdx]?.name || stages[stageIdx] || `第 ${stageIdx + 1} 阶段`
      promptedStages.value.add(stageIdx)
      shareHint.value = { stage: name }
    }
    lastStageIdx.value = stageIdx
  },
  { immediate: true }
)
const showWaitingQuote = ref(false)
const waitingQuoteIndex = ref(-1)
const currentWaitingQuote = computed(() => WAITING_QUOTES[waitingQuoteIndex.value] || null)
// 随机但不重复：一轮内 32 条名句轮流出现，跨轮也不会连着两回合同一句。
const waitingQuoteShuffler = createQuoteShuffler(WAITING_QUOTES.length)
let waitingQuoteShowTimer = null
let waitingQuoteRotateTimer = null
const stopWaitingQuote = () => {
  if (waitingQuoteShowTimer !== null) {
    clearTimeout(waitingQuoteShowTimer)
    waitingQuoteShowTimer = null
  }
  if (waitingQuoteRotateTimer !== null) {
    clearInterval(waitingQuoteRotateTimer)
    waitingQuoteRotateTimer = null
  }
  showWaitingQuote.value = false
}
const startWaitingQuote = () => {
  stopWaitingQuote()
  if (!WAITING_QUOTES.length) return

  waitingQuoteIndex.value = waitingQuoteShuffler.next()
  // 快速完成的回合不闪卡片；只有等待一会儿才显示。
  waitingQuoteShowTimer = setTimeout(() => {
    waitingQuoteShowTimer = null
    showWaitingQuote.value = true
    waitingQuoteRotateTimer = setInterval(() => {
      waitingQuoteIndex.value = waitingQuoteShuffler.next()
    }, 9000)
  }, isProMode.value ? 800 : 2200)
}
const showSidebar = ref(false)

// ── 回合回溯 ──────────────────────────────────────────────
const showTurnsPanel = ref(false)
const turns = ref([])
const rewindTarget = ref(null)
const rewinding = ref(false)
const currentTurn = computed(() => (turns.value.length ? turns.value[turns.value.length - 1].turn_index : null))

const openTurns = async () => {
  const sid = gameStore.currentSession?.id
  if (!sid) return
  rewindTarget.value = null
  turns.value = []
  showTurnsPanel.value = true
  try {
    const list = await gameAPI.getTurns(sid)
    turns.value = Array.isArray(list) ? list : []
  } catch (e) {
    error.value = '读取回合记录失败，请稍后再试'
    showTurnsPanel.value = false
  }
}

const closeTurns = () => {
  showTurnsPanel.value = false
  rewindTarget.value = null
}

const doRewind = async () => {
  const sid = gameStore.currentSession?.id
  if (!sid || rewindTarget.value === null || rewinding.value) return
  rewinding.value = true
  try {
    const res = await gameAPI.rewind(sid, rewindTarget.value)
    if (gameStore.currentSession) {
      gameStore.currentSession.current_scene = res.current_scene
      gameStore.currentSession.points = res.points
      gameStore.currentSession.achievements = res.achievements
    }
    displayedScene.value = res.current_scene?.scene_description || ''
    currentSceneImage.value = res.current_scene?.scene_image || null
    showTurnsPanel.value = false
    showSidebar.value = false
    const label = res.turn_index === 0 ? '开局' : `第 ${res.turn_index} 回合`
    achievementToast.value = { text: `已回到${label}，之后的 ${res.removed_turns} 回合已丢弃` }
    setTimeout(() => { achievementToast.value = null }, 3000)
  } catch (e) {
    error.value = e?.response?.data?.detail || '回溯失败，请稍后再试'
  } finally {
    rewinding.value = false
  }
}

// ── 沉浸模式：一键收起剧情浮层与行动栏，露出完整的背景图 ──
const immersive = ref(false)
const toggleImmersive = () => {
  immersive.value = !immersive.value
}

// ── 移动端布局：底部行动栏高度写进 CSS 变量，剧情框不再被遮住 ──
const bottomBarEl = ref(null)
let barObserver = null
const measureBars = () => {
  const bottom = bottomBarEl.value?.offsetHeight || 0
  const top = document.querySelector('.top-bar')?.offsetHeight || 0
  const root = document.documentElement
  if (bottom) root.style.setProperty('--bottom-bar-h', bottom + 'px')
  if (top) root.style.setProperty('--top-bar-h', top + 'px')
}
watch(
  () => gameStore.currentSession?.novel,
  (novel) => {
    if (novel) startAmbience(novel)
  },
  { immediate: true }
)

watch(() => gameStore.currentSession?.current_scene, async () => {
  await nextTick()
  measureBars()
  if (barObserver) barObserver.disconnect()
  if (bottomBarEl.value && typeof ResizeObserver !== 'undefined') {
    barObserver = new ResizeObserver(measureBars)
    barObserver.observe(bottomBarEl.value)
  }
}, { immediate: true })

onBeforeUnmount(() => {
  if (barObserver) barObserver.disconnect()
})

// 今日剩余对话次数（右上角显示）
const quota = ref(null)
const quotaTitle = computed(() => {
  const q = quota.value
  if (!q) return ''
  if (q.plan && q.plan !== 'none' && !q.is_unlimited) {
    return `今日额度已用满（${q.unlimited_used}/${q.unlimited_cap}），明天 0 点恢复；Plus 会员每天 120 次`
  }
  if (q.is_unlimited) {
    const cap = q.unlimited_cap || 60
    return q.is_plus
      ? `Plus 会员：今日已用 ${q.unlimited_used || 0}/${cap} 次，不限局数`
      : `会员：今日已用 ${q.unlimited_used || 0}/${cap} 次，不限局数`
  }
  if (q.daily_limit == null) return '次数信息暂不可用'
  let t = `今日已用 ${q.used_today}/${q.daily_limit}`
  if (q.extra_quota > 0) t += `，额外配额 ${q.extra_quota} 次`
  if (q.bonus_actions > 0) t += `，本局积分兑换 ${q.bonus_actions} 次`
  if (q.is_guest) t += `（未登录每日 ${q.daily_limit} 次，登录后 ${q.login_limit ?? q.daily_limit} 次）`
  return t
})

const loadQuota = async () => {
  try {
    quota.value = await gameAPI.getQuota(gameStore.currentSession?.id)
  } catch (e) {
    // 次数展示失败不影响游戏本身
  }
}

// ---- 积分兑换行动次数 ----
const exchangeInfo = ref(null)
const exchangeSubmitting = ref(false)
const showExchangeConfirm = ref(false)
const exchangeError = ref('')
const exchangeSuccess = ref(false)

const loadExchangeInfo = async () => {
  exchangeError.value = ''
  exchangeSuccess.value = false
  showExchangeConfirm.value = false
  const sid = gameStore.currentSession?.id
  if (!authStore.isAuthenticated || !sid) {
    exchangeInfo.value = null
    return
  }
  try {
    exchangeInfo.value = await gameAPI.exchangeInfo(sid)
  } catch (e) {
    exchangeInfo.value = null
  }
}

const exchangeReason = computed(() => {
  const info = exchangeInfo.value
  if (!info) return ''
  switch (info.reason) {
    case 'not_enough_points':
      return `积分不足 ${info.price}（当前 ${info.points} 积分），先用选项行动攒积分。`
    case 'daily_limit':
      return `今天已兑换 ${info.daily_limit} 次，明天 0 点再来。`
    case 'pro_not_allowed':
      return '专业模式不支持积分兑换行动次数。'
    case 'campaign_not_allowed':
      return '战役模式不支持积分兑换行动次数。'
    case 'login_required':
      return '登录后才能用积分兑换行动次数。'
    default:
      return '当前存档暂不支持积分兑换行动次数。'
  }
})

const doExchange = async () => {
  const sid = gameStore.currentSession?.id
  if (!sid || exchangeSubmitting.value) return
  exchangeSubmitting.value = true
  exchangeError.value = ''
  try {
    const res = await gameAPI.exchangeAction(sid)
    exchangeInfo.value = {
      ...(exchangeInfo.value || {}),
      eligible: false,
      reason: null,
      points: res.points,
      bonus_actions: res.bonus_actions,
      exchanged_today: res.exchanged_today,
      price: res.price,
      daily_limit: res.daily_limit
    }
    exchangeSuccess.value = true
    showExchangeConfirm.value = false
    if (gameStore.currentSession) {
      gameStore.currentSession.points = res.points
    }
    await loadQuota()
  } catch (err) {
    const detail = err.response?.data?.detail
    exchangeError.value = detail?.message || (typeof detail === 'string' ? detail : '兑换失败，请稍后重试')
  } finally {
    exchangeSubmitting.value = false
  }
}

const autoResize = () => {
  const el = actionTextarea.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = el.scrollHeight + 'px'
}

const currentScene = computed(() => gameStore.currentSession?.current_scene)

const missionOpen = ref(false)

// 使命视图：优先用本回合返回的 public 视图，刷新页面时从 session.mission_state 还原
const deriveMission = (ms) => {
  if (!ms || !ms.mission) return null
  const m = ms.mission
  const stages = (m.stages || []).map((st) => st.name || '')
  const idx = ms.stage_index || 0
  return {
    title: m.title || '',
    goal: m.goal || '',
    stakes: m.stakes || '',
    stages,
    stage_index: idx,
    stage_count: stages.length,
    stage_name: stages[idx] || '',
    days_left: ms.days_left ?? ms.deadline_turns ?? 0,
    deadline_turns: ms.deadline_turns || 0,
    status: ms.status || 'active',
    act: ms.act || 1,
    ended: ms.status === 'dead',
    last_label: ms.last_label || '',
    last_note: ms.last_note || '',
  }
}

const actLabel = computed(() => {
  const cn = ['零', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十']
  const n = Number(mission.value?.act || 1)
  return `第${cn[n] || n}幕`
})

const campaign = computed(() => currentScene.value?.campaign || null)

const mission = computed(() => {
  const ms = gameStore.currentSession?.mission_state
  // 死亡是终局状态：以会话状态为准，别被上一回合的 scene 快照盖回去
  if (ms && ms.status === 'dead') return deriveMission(ms)
  return currentScene.value?.mission || deriveMission(ms)
})

const worldImageMap = Object.fromEntries(
  Object.keys(WORLD_ART).map((novel) => [
    novel,
    { src: heroOf(novel), thumb: thumbOf(novel), caption: captionOf(novel) }
  ])
)
const currentWorldImage = computed(() => worldImageMap[gameStore.currentSession?.novel])

// 背景图：优先用场景匹配图，无匹配时用世界图
const bgImageStyle = computed(() => {
  // 有匹配的场景图就用场景图；否则用世界 hero，hero 缺失时退回缩略图
  if (currentSceneImage.value) return `url("${currentSceneImage.value}")`
  const novel = gameStore.currentSession?.novel
  if (novel) return bgLayers(novel)
  return ''
})

// 模拟打字机效果
let typewriterTimer = null
const typewriterEffect = (text) => {
  if (typewriterTimer) {
    clearInterval(typewriterTimer)
    typewriterTimer = null
  }
  displayedScene.value = ''
  if (!text) return

  let index = 0
  typewriterTimer = setInterval(() => {
    if (index < text.length) {
      displayedScene.value += text[index]
      index++
    } else {
      clearInterval(typewriterTimer)
      typewriterTimer = null
    }
  }, 20)
}

onBeforeUnmount(() => {
  stopWaitingQuote()
  stopAmbience(150)
  detachUnlock()
})

onMounted(async () => {
  loadQuota()
  loadWorldIntros()
  const sessionId = route.params.id

  if (sessionId) {
    try {
      await gameStore.loadExistingSession(Number(sessionId))
    } catch (err) {
      // 会话不存在或已被别人认领：给出口，不要卡在空白页
      error.value = '这个存档加载不了，可能已被删除或不属于当前账号'
      loadFailed.value = true
      return
    }
  } else if (gameStore.currentSession?.id) {
    // 路由里没有 id（旧链接 / 登录回跳）：补进 URL，刷新才能继续
    router.replace(`/game/${gameStore.currentSession.id}`)
  }

  if (!gameStore.currentSession) {
    router.push('/character-create')
    return
  }

  // 存档加载后再查一次次数：带上 session_id 才能拿到本局积分兑换次数
  await loadQuota()

  if (currentScene.value?.scene_description) {
    typewriterEffect(currentScene.value.scene_description)
  }
  if (currentScene.value?.scene_image) {
    currentSceneImage.value = currentScene.value.scene_image
  }
  loadPlayerAvatar()
  startAmbience(gameStore.currentSession?.novel)
})

const performAction = async (action) => {
  if (gameStore.isGenerating) return

  error.value = ''
  needsLogin.value = false
  isAwaitingOptions.value = true
  streamStatus.value = 'AI正在生成剧情...'
  proActivity.value = null
  startWaitingQuote()

  try {
    // 保留上一段剧情直到新内容到达：中途失败也不会变成空白页
    let firstChunk = false

    const scene = await gameStore.performActionStream(action, {
      onStatus: (status) => {
        streamStatus.value = status.message || streamStatus.value
        if (status.phase === 'metadata') {
          isAwaitingOptions.value = true
        }
      },
      onStoryChunk: (delta) => {
        if (delta) stopWaitingQuote()
        if (!firstChunk) {
          firstChunk = true
          displayedScene.value = ''
        }
        displayedScene.value += delta
      },
      onAgentActivity: (payload) => {
        proActivity.value = payload
      },
      onScene: (scenePayload) => {
        // 流式文本已通过 onStoryChunk 逐字累积，这里只补图片和状态；
        // 仅在没有任何流式文本时回退为完整 scene_description，避免打字机结束后整段刷新
        if (!displayedScene.value) {
          displayedScene.value = scenePayload.scene_description
        }
        currentSceneImage.value = scenePayload.scene_image || null
        playSfx(
          scenePayload.scene_sfx,
          scenePayload.turn_index ?? (scenePayload.scene_description || '').slice(0, 40)
        )
        for (const ach of scenePayload.mission_achievements || []) {
          const list = gameStore.currentSession.achievements || []
          if (!list.includes(ach)) gameStore.currentSession.achievements = [...list, ach]
        }
        isAwaitingOptions.value = false
      }
    })

    if (!scene) {
      throw new Error('执行行动失败')
    }

    if (scene.game_update.new_achievement) {
      const achievements = gameStore.currentSession.achievements || []
      if (!achievements.includes(scene.game_update.new_achievement)) {
        achievements.push(scene.game_update.new_achievement)
        gameStore.currentSession.achievements = achievements
        achievementToast.value = { name: scene.game_update.new_achievement, visible: true }
        setTimeout(() => {
          if (achievementToast.value?.name === scene.game_update.new_achievement) {
            achievementToast.value = null
          }
        }, 3000)
      }
    }
  } catch (err) {
    const detailCode = err.response?.data?.detail?.code
    if (detailCode === 'account_banned') {
      error.value = ''
      bannedNotice.value = true
      authStore.logout?.()
    } else if (detailCode === 'action_rejected') {
      // 审核未通过：只拦这一条行动，把原话放回输入框方便改写成别的说法
      error.value = err.response.data.detail.message || '这段行动没通过内容审核，换个说法再试试。'
      if (action) {
        customAction.value = action
        await nextTick()
        if (actionTextarea.value) {
          actionTextarea.value.style.height = 'auto'
          actionTextarea.value.style.height = `${actionTextarea.value.scrollHeight}px`
          actionTextarea.value.focus()
        }
      }
    } else if (detailCode === 'not_enough_points') {
      error.value = err.response.data.detail.message || '积分不足，先点选项攒积分'
    } else if (err.response?.status === 429) {
      const detail = err.response.data.detail || {}
      if (detail.needs_login) {
        // 游客：提示登录
        error.value = detail.message || '今日免费次数已用完，请登录继续'
        needsLogin.value = true
      } else {
        // 已登录：弹窗引导充值，不再用 toast
        error.value = ''
        needsLogin.value = false
        capReached.value = !!detail.cap_reached
        capIsPlus.value = !!detail.is_plus
        capValue.value = Number(detail.cap) || (detail.is_plus ? 120 : 60)
        selectedPlan.value = detail.cap_reached ? (modalPlans.value[0]?.id || 'plus') : 'month'
        showQuotaModal.value = true
        loadExchangeInfo()
      }
    } else if (err.response?.status === 409 && err.response?.data?.detail?.ended) {
      // 主角已死：不弹错误，直接把终局面板显示出来
      if (gameStore.currentSession?.mission_state) {
        gameStore.currentSession.mission_state = {
          ...gameStore.currentSession.mission_state,
          status: 'dead',
        }
      }
      error.value = ''
    } else {
      const detail = err.response?.data?.detail
      error.value = typeof detail === 'string' ? detail : detail?.message || err.message || '执行行动失败'
    }
  } finally {
    stopWaitingQuote()
    isAwaitingOptions.value = false
    loadQuota()
  }
}

const performCustomAction = () => {
  if (customAction.value.trim()) {
    performAction(customAction.value)
    customAction.value = ''
    if (actionTextarea.value) {
      actionTextarea.value.style.height = 'auto'
    }
  }
}

// 回到主界面：进度本来就已存库，这里只离开对局，不弹确认、不清会话
const endingLine = computed(() => {
  const note = mission.value?.last_note
  return note && note.length > 4 ? note : '你倒在了这条路上。故事到这里为止。'
})

const restartSameCharacter = () => {
  const s = gameStore.currentSession
  if (!s) {
    router.push('/character-create')
    return
  }
  router.push({
    path: '/character-create',
    query: { novel: s.novel, name: s.character_name, timeline: s.timeline },
  })
}

const goMyGames = () => {
  router.push(authStore.isAuthenticated ? '/my-games' : { path: '/login', query: { redirect: route.fullPath } })
}

const backToHome = () => {
  showSidebar.value = false
  router.push('/character-create')
}
</script>

<style scoped>
/* ===== 全局重置 ===== */
.game-immersive {
  position: fixed;
  inset: 0;
  width: 100vw;
  height: 100vh;
  overflow: hidden;
  font-family: "Noto Serif SC", "华文楷体", "SimSun", serif;
}

/* ===== 全屏背景 ===== */
.game-bg {
  position: fixed;
  top: 0;
  left: 0;
  width: 100vw;
  height: 100vh;
  z-index: 0;
  background-size: cover;
  background-position: center center;
  background-color: #1a1a2e;
  transition: background-image 0.8s ease-in-out;
}

.game-bg::after {
  content: '';
  position: absolute;
  inset: 0;
  background: rgba(0, 0, 0, 0.25);
  z-index: 1;
}

/* ===== 顶部信息栏 ===== */
.top-bar {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 10;
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 24px;
  background: linear-gradient(180deg, rgba(0,0,0,0.6) 0%, rgba(0,0,0,0) 100%);
  color: #f0e6d3;
  font-size: 0.9rem;
  text-shadow: 0 1px 4px rgba(0,0,0,0.8);
}

.top-bar-left {
  display: flex;
  align-items: center;
  gap: 6px;
}

.top-char-name {
  font-weight: 700;
  font-size: 1.05rem;
  color: #ffd796;
}

.top-divider {
  opacity: 0.4;
}

.top-bar-right {
  display: flex;
  align-items: center;
  gap: 16px;
}

.top-stat {
  font-size: 0.85rem;
}

/* 今日剩余次数 */
.quota-stat {
  padding: 2px 8px;
  border-radius: 10px;
  background: rgba(255,255,255,0.12);
  white-space: nowrap;
}
.quota-stat.quota-empty {
  background: rgba(220,80,80,0.28);
  color: #ffd7d7;
}

.top-menu-btn {
  background: rgba(255,255,255,0.12);
  border: 1px solid rgba(255,255,255,0.2);
  color: #f0e6d3;
  font-size: 1.2rem;
  padding: 4px 12px;
  border-radius: 6px;
  cursor: pointer;
  transition: background 0.2s;
}

.top-menu-btn:hover {
  background: rgba(255,255,255,0.25);
}

/* 战报入口：小屏也要一眼看到 */
.share-top-btn {
  background: rgba(255, 214, 140, 0.22);
  border-color: rgba(255, 214, 140, 0.45);
}

/* 使命阶段达成的提示条：不打断阅读，浮在行动栏上方 */
.share-hint {
  display: flex;
  margin: 0 0 8px 0;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  border-radius: 12px;
  background: rgba(28, 24, 20, 0.92);
  border: 1px solid rgba(255, 214, 140, 0.35);
  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
  color: #f3e7d2;
  font-size: 0.85rem;
  backdrop-filter: blur(6px);
}

.sh-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #ffd68c;
  flex: none;
  box-shadow: 0 0 0 3px rgba(255, 214, 140, 0.18);
}

.sh-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sh-btn {
  flex: none;
  padding: 5px 12px;
  border-radius: 8px;
  border: none;
  background: linear-gradient(135deg, #f0c078, #e0a04a);
  color: #2a1c0c;
  font-weight: 600;
  font-size: 0.82rem;
  cursor: pointer;
}

.sh-x {
  flex: none;
  background: transparent;
  border: none;
  color: rgba(243, 231, 210, 0.55);
  font-size: 1.1rem;
  line-height: 1;
  cursor: pointer;
  padding: 0 2px;
}

/* ===== 顶部流式指示点 ===== */
.top-streaming-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #4ade80;
  margin-left: 8px;
  animation: stream-pulse 0.8s ease-in-out infinite;
  vertical-align: middle;
}

@keyframes stream-pulse {
  0%, 100% { opacity: 0.3; transform: scale(1); }
  50% { opacity: 1; transform: scale(1.4); }
}

/* ===== 剧情文字浮层（居中固定尺寸，带滑动） ===== */
.story-overlay {
  position: fixed;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  z-index: 5;
  display: flex;
  flex-direction: column;
  width: 70vw;
  max-width: 900px;
  height: 55vh;
  max-height: 520px;
  background: linear-gradient(180deg, rgba(8, 8, 18, 0.22), rgba(8, 8, 18, 0.36));
  backdrop-filter: blur(4px) saturate(110%);
  -webkit-backdrop-filter: blur(4px) saturate(110%);
  border: 1px solid rgba(255, 215, 150, 0.15);
  border-radius: 14px;
  box-shadow: 0 8px 40px rgba(0, 0, 0, 0.5);
  padding: 24px 28px;
  color: #f0e6d3;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.9), 0 2px 10px rgba(0, 0, 0, 0.8);
}

.story-text {
  /* 用 flex 占满浮层：浮层高度被 max-height 夹住时文字区自动收缩并可滚动，
     不再把整段文字顶出屏幕（移动端曾整块无法滑动） */
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  -webkit-overflow-scrolling: touch;
  overscroll-behavior: contain;
  font-size: 1.1rem;
  line-height: 1.85;
  letter-spacing: 1.5px;
  white-space: pre-wrap;
  word-break: break-word;
  /* 右上角有「隐藏剧情」按钮，正文右侧留出让位，第一行不会被按钮压住 */
  padding-right: 30px;
}

.story-text p {
  margin: 0;
}

/* 专业模式生成较慢时，用国学名句补充等待反馈 */
.waiting-quote {
  flex: 0 0 auto;
  margin-top: 12px;
  padding: 11px 16px 9px;
  border-top: 1px solid rgba(255, 215, 150, 0.22);
  background: linear-gradient(180deg, rgba(255, 215, 150, 0.045), rgba(255, 215, 150, 0.015));
  text-align: center;
}

.waiting-quote-status {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  color: rgba(240, 230, 211, 0.68);
  font-size: 0.72rem;
  letter-spacing: 0.5px;
}

.waiting-quote-spinner {
  width: 10px;
  height: 10px;
  flex: 0 0 auto;
  border: 1px solid rgba(255, 215, 150, 0.28);
  border-top-color: #ffd796;
  border-radius: 50%;
  animation: waiting-quote-spin 0.9s linear infinite;
}

@keyframes waiting-quote-spin {
  to { transform: rotate(360deg); }
}

.waiting-quote-original {
  margin: 7px 0 4px;
  color: #ffe7b5;
  font-family: "Songti SC", "SimSun", "Noto Serif CJK SC", serif;
  font-size: 1.12rem;
  line-height: 1.55;
  letter-spacing: 1px;
}

.waiting-quote-translation {
  margin: 0;
  color: rgba(240, 230, 211, 0.8);
  font-family: "KaiTi", "STKaiti", "楷体", serif;
  font-size: 0.78rem;
  line-height: 1.6;
}

.waiting-quote-source {
  margin: 4px 0 0;
  color: rgba(240, 230, 211, 0.52);
  font-size: 0.68rem;
}

.waiting-quote-enter-active,
.waiting-quote-leave-active {
  transition: opacity 0.22s ease, transform 0.22s ease;
}

.waiting-quote-enter-from,
.waiting-quote-leave-to {
  opacity: 0;
  transform: translateY(5px);
}

/* ===== 沉浸模式：藏起剧情与行动栏，让背景图完整露出来 ===== */
.story-overlay,
.bottom-bar {
  transition: opacity 0.3s ease;
}

.story-overlay.is-hidden,
.bottom-bar.is-hidden {
  opacity: 0;
  pointer-events: none;
}

.story-hide-btn {
  position: absolute;
  top: 10px;
  right: 12px;
  width: 30px;
  height: 30px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  line-height: 1;
  color: rgba(255, 232, 190, 0.72);
  background: rgba(10, 10, 20, 0.35);
  border: 1px solid rgba(255, 215, 150, 0.22);
  border-radius: 50%;
  cursor: pointer;
  opacity: 0.7;
  transition: opacity 0.2s ease, background 0.2s ease, color 0.2s ease;
}

.story-hide-btn:hover {
  opacity: 1;
  color: #ffe9a8;
  background: rgba(10, 10, 20, 0.6);
}

.story-restore-btn {
  position: fixed;
  right: 18px;
  bottom: 22px;
  z-index: 7;
  padding: 8px 16px;
  font-size: 13px;
  letter-spacing: 1px;
  color: rgba(255, 232, 190, 0.9);
  background: rgba(10, 10, 20, 0.55);
  border: 1px solid rgba(255, 215, 150, 0.28);
  border-radius: 999px;
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
  cursor: pointer;
  box-shadow: 0 4px 18px rgba(0, 0, 0, 0.45);
  transition: color 0.2s ease, border-color 0.2s ease, transform 0.2s ease;
}

.story-restore-btn:hover {
  color: #ffe9a8;
  border-color: rgba(255, 215, 150, 0.55);
  transform: translateY(-1px);
}

@media (max-width: 640px) {
  .story-hide-btn {
    top: 8px;
    right: 10px;
    width: 28px;
    height: 28px;
  }

  .story-restore-btn {
    right: 12px;
    bottom: 14px;
    padding: 7px 14px;
  }
}

/* 滚动条美化 */
.story-text::-webkit-scrollbar {
  width: 5px;
}
.story-text::-webkit-scrollbar-track {
  background: transparent;
}
.story-text::-webkit-scrollbar-thumb {
  background: rgba(255, 215, 150, 0.2);
  border-radius: 3px;
}

/* ===== 底部行动栏 ===== */
.bottom-bar {
  position: fixed;
  bottom: 0;
  left: 0;
  right: 0;
  z-index: 5;
  background: rgba(10, 10, 25, 0.38);
  backdrop-filter: blur(7px) saturate(115%);
  -webkit-backdrop-filter: blur(7px) saturate(115%);
  border-top: 1px solid rgba(255, 215, 150, 0.18);
  box-shadow: 0 -4px 24px rgba(0, 0, 0, 0.5);
  padding: 12px 28px 18px 28px;
  color: #f0e6d3;
}

/* ===== 行动区域 ===== */
.action-buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-bottom: 8px;
}

.action-btn {
  background: rgba(255, 215, 150, 0.12);
  border: 1px solid rgba(255, 215, 150, 0.3);
  color: #f0e6d3;
  padding: 7px 20px;
  border-radius: 20px;
  font-size: 0.92rem;
  font-family: inherit;
  cursor: pointer;
  transition: all 0.2s ease;
  letter-spacing: 1px;
  white-space: nowrap;
}

.action-btn:hover:not(:disabled) {
  background: rgba(255, 215, 150, 0.3);
  border-color: #ffd796;
  transform: translateY(-1px);
  box-shadow: 0 4px 16px rgba(255, 215, 150, 0.15);
}

.action-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

/* 自由行动行 */
.free-action-row {
  display: flex;
  gap: 8px;
  align-items: center;
}

.free-action-input {
  flex: 1;
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 215, 150, 0.2);
  color: #f0e6d3;
  padding: 7px 14px;
  border-radius: 20px;
  font-size: 0.9rem;
  font-family: inherit;
  resize: none;
  overflow: hidden;
  min-height: 36px;
  line-height: 1.5;
  outline: none;
  transition: border-color 0.2s;
}

.free-action-input::placeholder {
  color: rgba(255, 255, 255, 0.35);
}

.free-action-input:focus {
  border-color: rgba(255, 215, 150, 0.5);
}

.free-action-submit {
  background: rgba(255, 215, 150, 0.2);
  border: 1px solid rgba(255, 215, 150, 0.4);
  color: #ffd796;
  padding: 7px 18px;
  border-radius: 20px;
  font-size: 0.9rem;
  font-family: inherit;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.2s;
  flex-shrink: 0;
}

.free-action-submit:hover:not(:disabled) {
  background: rgba(255, 215, 150, 0.4);
  box-shadow: 0 4px 16px rgba(255, 215, 150, 0.2);
}

.free-action-submit:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

/* ===== 初始提示 ===== */
.initial-hint {
  position: fixed;
  inset: 0;
  z-index: 15;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #f0e6d3;
  font-size: 1.2rem;
  text-shadow: 0 2px 8px rgba(0,0,0,0.6);
}

/* ===== 错误提示 ===== */
/* 次数用完弹窗 */
.quota-modal-mask {
  position: fixed;
  inset: 0;
  z-index: 200;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(0, 0, 0, 0.62);
  backdrop-filter: blur(2px);
}
.quota-modal {
  width: 100%;
  max-width: 340px;
  max-height: 86vh;
  overflow-y: auto;
  padding: 24px 20px 18px;
  text-align: center;
  border-radius: 16px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: linear-gradient(160deg, #2b2f3a, #1d2029);
  box-shadow: 0 18px 50px rgba(0, 0, 0, 0.55);
  color: #e8e6e3;
}
.quota-modal-icon { font-size: 2rem; margin-bottom: 6px; }
.quota-modal h3 {
  margin: 0 0 10px;
  font-size: 1.15rem;
  font-weight: 600;
  color: #f5f2ec;
}
.quota-modal-desc {
  margin: 0 0 16px;
  font-size: 0.9rem;
  line-height: 1.85;
  color: #cdc9c3;
  text-wrap: pretty;
}
.quota-modal-qq {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  margin-bottom: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px dashed rgba(255, 255, 255, 0.18);
  background: rgba(255, 255, 255, 0.06);
}
.qq-label { font-size: 0.82rem; color: #a8a49e; }
.qq-number {
  font-family: ui-monospace, Menlo, Consolas, monospace;
  font-size: 1.15rem;
  font-weight: 600;
  letter-spacing: 1px;
  color: #ffd479;
  user-select: all;
}
.quota-modal-tip { margin: 0 0 16px; font-size: 0.81rem; line-height: 1.6; color: #a6a29a; }

/* 积分兑换行动次数 */
.exchange-box {
  margin: 0 0 14px;
  padding: 11px 12px;
  text-align: left;
  border-radius: 11px;
  border: 1px solid rgba(255, 215, 150, 0.26);
  background: rgba(255, 215, 150, 0.06);
}
.exchange-title {
  margin-bottom: 6px;
  font-size: 0.86rem;
  font-weight: 600;
  color: #ffe0b0;
}
.exchange-desc {
  margin: 0 0 8px;
  font-size: 0.8rem;
  line-height: 1.65;
  color: #d6d0c4;
}
.exchange-meta {
  margin: 0 0 9px;
  font-size: 0.77rem;
  line-height: 1.6;
  color: #b9b2a4;
}
.exchange-meta strong { color: #ffe0b0; }
.exchange-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.btn-exchange {
  flex: 1;
  min-width: 140px;
  padding: 9px 10px;
  border: none;
  border-radius: 9px;
  background: #e8d9a8;
  color: #1d2029;
  font-size: 0.85rem;
  font-weight: 700;
  cursor: pointer;
}
.btn-exchange:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-exchange-cancel {
  flex: 0 0 auto;
  padding: 9px 14px;
  border-radius: 9px;
  border: 1px solid rgba(255, 255, 255, 0.2);
  background: rgba(255, 255, 255, 0.08);
  color: #d5d3cf;
  font-size: 0.83rem;
  cursor: pointer;
}
.exchange-confirm p {
  margin: 0 0 8px;
  font-size: 0.8rem;
  line-height: 1.65;
  color: #e2dccf;
}
.exchange-confirm .exchange-err { color: #ff9b9b; }
.exchange-ok {
  font-size: 0.82rem;
  line-height: 1.65;
  color: #bfe3b5;
}
.exchange-ok p { margin: 0 0 9px; }
.exchange-na { margin: 0; color: #a6a29a; }
.plan-list { display: flex; flex-direction: column; gap: 8px; margin: 4px 0 12px; }
.plan-row {
  display: grid;
  grid-template-columns: 1fr auto;
  grid-template-areas: "name price" "tag tag";
  gap: 2px 10px;
  text-align: left;
  padding: 10px 14px;
  border-radius: 10px;
  border: 1px solid rgba(255, 215, 150, 0.22);
  background: rgba(255, 255, 255, 0.03);
  color: #f0e6d3;
  cursor: pointer;
  transition: border-color 0.2s ease, background 0.2s ease;
}
.plan-row .plan-name { grid-area: name; font-weight: 600; letter-spacing: 1px; }
.plan-row .plan-price { grid-area: price; color: #ffe9a8; font-weight: 700; }
.plan-row .plan-tag { grid-area: tag; font-size: 12px; color: rgba(240, 230, 211, 0.6); }
.plan-row.picked {
  border-color: rgba(255, 215, 150, 0.7);
  background: rgba(255, 215, 150, 0.1);
}
.account-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  font-size: 13px;
  color: rgba(240, 230, 211, 0.75);
}
.account-input {
  flex: 1;
  min-width: 0;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid rgba(255, 215, 150, 0.22);
  background: rgba(0, 0, 0, 0.35);
  color: #f0e6d3;
  font-size: 13px;
}
.account-input:focus { outline: none; border-color: rgba(255, 215, 150, 0.6); }

.quota-modal-actions { display: flex; flex-wrap: wrap; gap: 10px; }
.quota-modal-actions button {
  flex: 1;
  padding: 11px 0;
  border: none;
  border-radius: 10px;
  font-size: 0.9rem;
  cursor: pointer;
  transition: opacity 0.2s, background 0.2s;
}
.btn-pricing { flex: 1 0 100% !important; background: #e8d9a8; color: #1d2029; font-weight: 700; }
.btn-pricing:hover { opacity: 0.92; }
.btn-copy-qq { background: #c9a227; color: #1d2029; font-weight: 600; }
.btn-copy-qq:hover { opacity: 0.9; }
.btn-later { background: rgba(255, 255, 255, 0.1); color: #d5d3cf; }
.btn-later:hover { background: rgba(255, 255, 255, 0.16); }

.error-toast {
  position: fixed;
  top: 60px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 30;
  background: rgba(180, 60, 60, 0.9);
  color: white;
  padding: 12px 24px;
  border-radius: 10px;
  text-align: center;
  max-width: 500px;
  display: flex;
  align-items: center;
  gap: 12px;
  box-shadow: 0 4px 20px rgba(180, 60, 60, 0.4);
}

.error-toast p {
  margin: 0;
}

.error-login-link {
  color: #ffd796;
  font-weight: 600;
}

.error-close {
  background: none;
  border: none;
  color: white;
  font-size: 1.1rem;
  cursor: pointer;
  opacity: 0.7;
}

/* ===== 侧边栏面板 ===== */
.sidebar-panel {
  position: fixed;
  inset: 0;
  z-index: 50;
  background: rgba(0, 0, 0, 0.5);
  display: flex;
  justify-content: flex-end;
}

.sidebar-inner {
  width: 340px;
  max-width: 85vw;
  height: 100vh;
  background: rgba(15, 15, 30, 0.95);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border-left: 1px solid rgba(255, 215, 150, 0.15);
  padding: 24px 20px;
  overflow-y: auto;
  color: #f0e6d3;
  box-shadow: -4px 0 32px rgba(0, 0, 0, 0.6);
}

.sidebar-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}

.sidebar-header h2 {
  margin: 0;
  font-size: 1.2rem;
  color: #ffd796;
}

.sidebar-close {
  background: none;
  border: 1px solid rgba(255,255,255,0.2);
  color: #f0e6d3;
  font-size: 1rem;
  width: 30px;
  height: 30px;
  border-radius: 6px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
}

.sidebar-section {
  margin-bottom: 20px;
  padding-bottom: 16px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.sidebar-section h3 {
  font-size: 0.95rem;
  color: #ffd796;
  margin-bottom: 10px;
}

.stat-item {
  display: flex;
  justify-content: space-between;
  padding: 5px 0;
  font-size: 0.88rem;
}

.stat-value {
  color: #ccc;
}

.achievement-list {
  list-style: none;
  padding: 0;
  margin: 0;
  max-height: 200px;
  overflow-y: auto;
}

.achievement-item {
  padding: 4px 0;
  font-size: 0.85rem;
  color: #a0d8a0;
}

.achievement-item::before {
  content: '🏅 ';
}

.text-muted {
  color: rgba(255, 255, 255, 0.4);
  font-size: 0.85rem;
}

.sidebar-actions {
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-bottom: none;
}

.sidebar-link {
  display: block;
  width: 100%;
  padding: 10px 16px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 8px;
  color: #f0e6d3;
  text-align: center;
  text-decoration: none;
  font-size: 0.9rem;
  font-family: inherit;
  cursor: pointer;
  transition: background 0.2s;
}

.sidebar-link:hover {
  background: rgba(255, 255, 255, 0.12);
}

.sidebar-link-danger {
  color: #f87171;
  border-color: rgba(248, 113, 113, 0.2);
}

.sidebar-link-danger:hover {
  background: rgba(248, 113, 113, 0.15);
}

/* ===== 成就 Toast ===== */
.achievement-toast {
  position: fixed;
  top: 8%;
  left: 50%;
  transform: translateX(-50%);
  z-index: 60;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white;
  padding: 12px 28px;
  border-radius: 12px;
  box-shadow: 0 8px 32px rgba(102, 126, 234, 0.5);
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 1.05rem;
  font-weight: 600;
}

.toast-icon {
  font-size: 1.4rem;
  animation: bounce 0.6s ease infinite alternate;
}

@keyframes bounce {
  from { transform: translateY(0); }
  to { transform: translateY(-4px); }
}

/* ===== Transitions ===== */
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.3s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}

.panel-slide-enter-active,
.panel-slide-leave-active {
  transition: all 0.3s ease;
}
.panel-slide-enter-active .sidebar-inner,
.panel-slide-leave-active .sidebar-inner {
  transition: transform 0.3s ease;
}
.panel-slide-enter-from,
.panel-slide-leave-to {
  background: transparent;
}
.panel-slide-enter-from .sidebar-inner,
.panel-slide-leave-to .sidebar-inner {
  transform: translateX(100%);
}

.toast-enter-active {
  transition: all 0.4s cubic-bezier(0.175, 0.885, 0.32, 1.275);
}
.toast-leave-active {
  transition: all 0.3s ease-in;
}
.toast-enter-from {
  opacity: 0;
  transform: translateX(-50%) translateY(20px) scale(0.8);
}
.toast-leave-to {
  opacity: 0;
  transform: translateX(-50%) translateY(-10px) scale(0.9);
}

/* ===== 回合回溯面板 ===== */
.turns-modal {
  width: min(92vw, 560px);
  max-height: 84vh;
  display: flex;
  flex-direction: column;
}
.turns-list {
  flex: 1;
  overflow-y: auto;
  margin: 4px 0 14px;
  padding-right: 4px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.turn-item {
  text-align: left;
  background: rgba(255, 215, 150, 0.05);
  border: 1px solid rgba(255, 215, 150, 0.18);
  border-radius: 10px;
  padding: 10px 12px;
  color: #e8e2d6;
  cursor: pointer;
  font-family: inherit;
  transition: all 0.15s ease;
}
.turn-item:hover {
  border-color: rgba(255, 215, 150, 0.42);
  background: rgba(255, 215, 150, 0.1);
}
.turn-selected {
  border-color: #e0b872;
  background: rgba(224, 184, 114, 0.16);
}
.turn-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.82rem;
  color: #c9a86a;
  margin-bottom: 4px;
}
.turn-points { color: #7fd18b; }
.turn-now {
  margin-left: auto;
  font-size: 0.72rem;
  border: 1px solid rgba(224, 184, 114, 0.5);
  border-radius: 999px;
  padding: 0 8px;
  color: #e0b872;
}
.turn-preview {
  font-size: 0.85rem;
  line-height: 1.55;
  color: #e8e2d6;
}
.turn-choice {
  margin-top: 4px;
  font-size: 0.78rem;
  color: #9a9284;
}
.turns-empty {
  text-align: center;
  color: #8d8678;
  font-size: 0.85rem;
  padding: 18px 0;
}
.turns-note { color: #8d8678; font-size: 0.78rem; }
.quota-modal-actions button:disabled { opacity: 0.45; cursor: not-allowed; }

/* ===== 响应式 ===== */
@media (max-aspect-ratio: 4/3) {
  .story-overlay {
    width: 85vw;
    height: 46vh;
    padding: 16px 18px;
  }
  .has-mission .story-overlay {
    top: auto; /* 交给 bottom 定位，别盖住底部行动区 */
    height: auto;
    max-height: calc(100vh - var(--top-bar-h, 96px) - var(--bottom-bar-h, 170px) - 24px);
  }
  .story-text {
    font-size: 0.95rem;
  }
  .action-btn {
    font-size: 0.82rem;
    padding: 5px 14px;
  }
}

@media (max-width: 560px) {
  /* 小屏优先保证：剩余次数 + 战报入口可见 */
  .hide-sm {
    display: none;
  }
  .top-bar-right {
    gap: 8px;
  }
  .top-menu-btn {
    padding: 4px 8px;
    font-size: 1.05rem;
  }
  .share-hint {
    padding: 7px 10px;
    margin-bottom: 6px;
    font-size: 0.78rem;
  }
}

@media (max-width: 480px) {
  .top-bar {
    padding: 8px 14px;
    font-size: 0.78rem;
  }
  .story-overlay {
    width: 92vw;
    height: 45vh;
    padding: 14px 14px;
  }
  .story-text {
    font-size: 0.88rem;
  }
  .bottom-bar {
    padding: 10px 12px 14px 12px;
  }
  .action-buttons {
    gap: 5px 8px;
  }
  .action-btn {
    font-size: 0.78rem;
    padding: 5px 12px;
  }
}

/* ===== 移动端：剧情框夹在顶栏与行动栏之间，最后一行不会被遮住 ===== */
@media (max-width: 820px) {
  /* .has-mission 那条规则特异性更高，必须一起写上，否则 top:auto 会盖掉这里的
     top/bottom 定位，浮层高度变回内容高度，文字区就滚不动了 */
  .story-overlay,
  .has-mission .story-overlay {
    top: calc(var(--top-bar-h, 52px) + 8px);
    bottom: calc(var(--bottom-bar-h, 170px) + 8px);
    left: 3vw;
    right: 3vw;
    transform: none;
    width: auto;
    max-width: none;
    height: auto;
    max-height: none;
    padding: 14px 14px;
  }
  .story-text {
    font-size: 0.92rem;
    line-height: 1.8;
    letter-spacing: 1px;
  }
  .bottom-bar {
    padding-bottom: calc(12px + env(safe-area-inset-bottom));
  }
  /* 选项按钮：手机上一律整行、允许折行。原来是 nowrap 药丸，长选项把按钮
     撑到屏幕外，文字在最右边被硬切（截图里“也要清…”“顺藤摸瓜…”就是这样） */
  .action-buttons {
    flex-direction: column;
    flex-wrap: nowrap;
  }
  .action-btn {
    width: 100%;
    white-space: normal;
    text-align: left;
    line-height: 1.5;
    letter-spacing: 0.5px;
    padding: 8px 14px;
  }
  .turns-modal { width: 94vw; max-height: 86vh; }
}
/* 有使命条时把剧情面板整体下移，避免压住第一行文字（仅桌面；
   手机端由下面的 bottom 定位规则接管，不能设 top，否则会压到底部行动区） */
@media (min-width: 601px) {
  .has-mission .story-overlay {
    top: calc(50% + 20px);
  }
}

/* ===== 终局面板 ===== */
.ending-mask {
  position: fixed;
  inset: 0;
  z-index: 60;
  display: flex;
  align-items: center;
  justify-content: center;
  background: radial-gradient(circle at 50% 40%, rgba(20, 12, 10, 0.72), rgba(6, 5, 5, 0.94));
  backdrop-filter: blur(3px);
}
.ending-card {
  width: min(440px, 88vw);
  padding: 34px 30px 26px;
  border-radius: 18px;
  border: 1px solid rgba(214, 178, 108, 0.26);
  background: rgba(16, 13, 12, 0.9);
  color: #e8dfcc;
  text-align: center;
  box-shadow: 0 30px 80px rgba(0, 0, 0, 0.6);
}
.ending-kicker { margin: 0 0 10px; font-size: 12px; letter-spacing: 6px; color: #8d7f6c; }
.ending-title { margin: 0 0 14px; font-size: 21px; font-weight: 600; color: #f1e3c8; }
.ending-line { margin: 0 0 20px; font-size: 13.5px; line-height: 1.8; color: #b8ac97; }
.ending-stats { display: flex; justify-content: center; gap: 40px; margin-bottom: 22px; }
.ending-stats div { display: flex; flex-direction: column; gap: 4px; }
.es-num { font-size: 22px; color: #d6b26c; }
.es-label { font-size: 11px; color: #857a68; letter-spacing: 1px; }
.ending-actions { display: flex; gap: 10px; justify-content: center; flex-wrap: wrap; }
.ending-btn {
  padding: 9px 18px; border-radius: 999px; cursor: pointer;
  border: 1px solid rgba(255, 255, 255, 0.2); background: transparent; color: #d8cebd; font-size: 13px;
}
.ending-btn.primary { background: rgba(214, 178, 108, 0.18); border-color: rgba(214, 178, 108, 0.6); color: #f3e5c6; }
.ending-hint { margin: 16px 0 0; font-size: 11.5px; color: #6f6657; }

/* ===== 加载失败 ===== */
.load-failed-text {
  max-width: 78vw;
  margin-bottom: 14px;
  color: #e8dcc6;
  line-height: 1.7;
}
.load-failed-actions { display: flex; gap: 10px; justify-content: center; }
.load-failed-btn {
  padding: 8px 18px;
  border-radius: 999px;
  border: 1px solid rgba(214, 178, 108, 0.5);
  background: rgba(214, 178, 108, 0.16);
  color: #f0e2c4;
  font-size: 13px;
  cursor: pointer;
}
.load-failed-btn.ghost {
  background: transparent;
  border-color: rgba(255, 255, 255, 0.24);
  color: #cfc6b6;
}
.sidebar-hint {
  margin: 6px 0 0;
  padding: 0 12px;
  font-size: 11.5px;
  color: rgba(240, 230, 211, 0.45);
  line-height: 1.5;
}

/* ===== 使命条 ===== */
.mission-dock {
  position: absolute;
  left: 50%;
  top: 52px;
  z-index: 30;
  transform: translateX(-50%);
}

.mission-bar {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  max-width: min(680px, 92vw);
  padding: 6px 14px 6px 10px;
  border-radius: 999px;
  background: rgba(18, 16, 14, 0.62);
  border: 1px solid rgba(214, 178, 108, 0.28);
  backdrop-filter: blur(10px);
  color: #e8dfcc;
  font-size: 12.5px;
  line-height: 1;
  cursor: pointer;
  user-select: none;
  transition: background 0.2s, border-color 0.2s;
}
.mission-bar:hover { background: rgba(28, 24, 20, 0.78); border-color: rgba(214, 178, 108, 0.5); }
.mission-bar { cursor: grab; touch-action: none; user-select: none; -webkit-user-select: none; }
.mission-panel.panel-up { top: auto; bottom: calc(100% + 8px); }
.mb-camp { background: rgba(201, 169, 106, 0.18); border-color: rgba(201, 169, 106, 0.5); color: #e9d3a3; }
.mp-camp { margin: 0 0 8px; font-size: 12.5px; color: #d8c19a; line-height: 1.6; }
.mp-camp-goal { display: block; margin-top: 3px; color: #a99b86; font-size: 12px; }
.mp-camp-src { display: block; margin-top: 4px; color: #7f7466; font-size: 11px; }
.mp-camp-done { margin-left: 6px; color: #8fd18f; font-size: 11.5px; }
.mission-bar.mb-dragging { cursor: grabbing; box-shadow: 0 12px 28px rgba(0, 0, 0, 0.42); }
.player-chip { padding: 0; border: none; background: transparent; cursor: pointer; }
.player-chip:active .player-avatar { transform: scale(0.95); }
.player-avatar { transition: transform 0.15s ease; }
.mb-mark { color: #d6b26c; font-size: 13px; }
.mb-title { font-weight: 600; letter-spacing: 0.3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 34vw; }
.mb-chip {
  padding: 3px 8px;
  border-radius: 999px;
  background: rgba(214, 178, 108, 0.12);
  color: #cbb98f;
  font-size: 11.5px;
  white-space: nowrap;
}
.mb-days { color: #c9d6b0; }
.mb-urgent { color: #f0a884; background: rgba(224, 118, 74, 0.16); }
.mb-chip-done { color: #9ed39a; background: rgba(120, 190, 120, 0.16); }
.mb-chip-failed { color: #e59a8a; background: rgba(200, 90, 80, 0.18); }
.mb-last { font-size: 11px; opacity: 0.72; white-space: nowrap; }
.mb-last-推进 { color: #9ed39a; opacity: 1; }
.mb-last-恶化 { color: #e59a8a; opacity: 1; }
.mb-open { border-color: rgba(214, 178, 108, 0.6); }

.mission-panel {
  position: absolute;
  left: 50%;
  transform: translateX(-50%);
  top: calc(100% + 8px);
  z-index: 29;
  width: min(520px, 90vw);
  padding: 14px 18px 12px;
  border-radius: 14px;
  background: rgba(16, 14, 12, 0.9);
  border: 1px solid rgba(214, 178, 108, 0.24);
  backdrop-filter: blur(14px);
  color: #ddd3bf;
  font-size: 13px;
  line-height: 1.6;
  box-shadow: 0 18px 40px rgba(0, 0, 0, 0.45);
}
.mp-goal { margin: 0 0 10px; color: #efe6d2; }
.mp-stages { margin: 0 0 10px; padding: 0; list-style: none; }
.mp-stages li { display: flex; align-items: flex-start; gap: 8px; padding: 3px 0; color: #9d9382; }
.mp-dot {
  flex: 0 0 18px; height: 18px; margin-top: 1px;
  display: inline-flex; align-items: center; justify-content: center;
  border-radius: 50%; border: 1px solid rgba(214, 178, 108, 0.3);
  font-size: 10.5px; color: #b8a67e;
}
.mp-current { color: #efe6d2; }
.mp-current .mp-dot { border-color: #d6b26c; color: #d6b26c; background: rgba(214, 178, 108, 0.14); }
.mp-done { color: #7d8a70; text-decoration: line-through; text-decoration-color: rgba(120, 150, 110, 0.5); }
.mp-done .mp-dot { border-color: rgba(120, 190, 120, 0.5); color: #9ed39a; }
.mp-stakes { margin: 0 0 4px; font-size: 12px; color: #b8a68a; }
.mp-note { margin: 0; font-size: 12px; color: #8e8578; }

@media (max-width: 600px) {
  .mission-bar { top: 46px; font-size: 11.5px; gap: 6px; padding: 5px 10px 5px 8px; max-width: 94vw; }
  .mb-title { max-width: 30vw; }
  .mb-chip { padding: 2px 6px; font-size: 10.5px; }
  .mb-last { display: none; }
  .mission-panel { top: 84px; width: 92vw; padding: 12px 14px 10px; font-size: 12.5px; }
}

/* ===== 玩家头像与角色卡 ===== */
.player-chip {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  margin-right: 10px;
  padding: 0;
  border: 1px solid rgba(255, 215, 150, 0.55);
  border-radius: 50%;
  background: rgba(10, 10, 25, 0.35);
  cursor: pointer;
  /* 头像要露出一圈动画边框，所以不能把溢出裁掉（头像自己再圆角） */
  overflow: visible;
  transition: transform 0.18s, border-color 0.18s;
}

/* 可点击提示：外圈一条缓慢旋转的金色弧光 */
.player-chip::before {
  content: '';
  position: absolute;
  inset: -4px;
  border-radius: 50%;
  background: conic-gradient(
    from 0deg,
    rgba(240, 192, 64, 0) 0deg,
    rgba(240, 192, 64, 0.18) 50deg,
    rgba(255, 226, 150, 0.95) 140deg,
    rgba(240, 192, 64, 0.3) 210deg,
    rgba(240, 192, 64, 0) 300deg,
    rgba(240, 192, 64, 0) 360deg
  );
  animation: avatar-ring-spin 3.6s linear infinite;
  pointer-events: none;
  z-index: 0;
}

/* 轻微的呼吸光晕，隔几秒提示一次「这里能点」 */
.player-chip::after {
  content: '';
  position: absolute;
  inset: -1px;
  border-radius: 50%;
  box-shadow: 0 0 0 0 rgba(240, 192, 64, 0.42);
  animation: avatar-halo-pulse 2.8s ease-out infinite;
  pointer-events: none;
  z-index: 0;
}

.player-chip > * {
  position: relative;
  z-index: 1;
}

.player-chip:hover {
  transform: translateY(-1px);
  border-color: #e8cf9a;
}

.player-chip:hover::before {
  animation-duration: 1.5s;
}

.player-chip:hover::after {
  animation-duration: 1.2s;
}

.player-avatar {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  border-radius: 50%;
}

.player-avatar-fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  border-radius: 50%;
  font-size: 0.95rem;
  color: #f0e6d3;
  background: linear-gradient(135deg, rgba(201, 162, 39, 0.55), rgba(80, 62, 30, 0.65));
}

@keyframes avatar-ring-spin {
  to { transform: rotate(360deg); }
}

@keyframes avatar-halo-pulse {
  0% { box-shadow: 0 0 0 0 rgba(240, 192, 64, 0.42); }
  70% { box-shadow: 0 0 0 6px rgba(240, 192, 64, 0); }
  100% { box-shadow: 0 0 0 0 rgba(240, 192, 64, 0); }
}

@media (prefers-reduced-motion: reduce) {
  .player-chip::before,
  .player-chip::after { animation: none; }
}

.profile-modal {
  width: min(460px, 92vw);
  max-height: 84vh;
  overflow-y: auto;
  padding: 22px 22px 18px;
  border: 1px solid rgba(255, 215, 150, 0.35);
  border-radius: 16px;
  background: rgba(14, 14, 26, 0.94);
  box-shadow: 0 18px 60px rgba(0, 0, 0, 0.6);
  color: #efe6d6;
}

.profile-head {
  display: flex;
  gap: 14px;
  align-items: center;
}

.profile-avatar {
  width: 76px;
  height: 76px;
  border-radius: 12px;
  object-fit: cover;
  border: 1px solid rgba(255, 215, 150, 0.4);
  flex-shrink: 0;
}

.profile-avatar-fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1.8rem;
  color: #f6ecd8;
  background: linear-gradient(135deg, rgba(201, 162, 39, 0.6), rgba(70, 54, 26, 0.8));
}

.profile-title h3 {
  margin: 0 0 4px;
  font-size: 1.2rem;
  letter-spacing: 0.06em;
}

.profile-title p {
  margin: 0;
  font-size: 0.82rem;
  color: #c9bfa8;
}

.profile-timeline {
  margin-top: 2px !important;
  color: #a89f8b !important;
}

.profile-stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  margin: 18px 0 14px;
}

.profile-stats > div {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 8px 4px;
  border-radius: 10px;
  background: rgba(255, 215, 150, 0.09);
}

.ps-num {
  font-size: 1.02rem;
  color: #f3e6c6;
}

.ps-label {
  font-size: 0.72rem;
  color: #9c937f;
}

.profile-mission {
  padding: 12px 14px;
  border-left: 3px solid #c9a227;
  border-radius: 8px;
  background: rgba(201, 162, 39, 0.1);
}

.pm-label {
  display: block;
  margin-bottom: 4px;
  font-size: 0.72rem;
  letter-spacing: 0.12em;
  color: #c9a227;
}

.profile-mission strong {
  font-size: 0.98rem;
}

.profile-mission p {
  margin: 6px 0 0;
  font-size: 0.84rem;
  line-height: 1.65;
  color: #d6ccb6;
}

.pm-meta {
  color: #9c937f !important;
  font-size: 0.76rem !important;
}

.profile-bg {
  margin-top: 14px;
}

.profile-bg h4 {
  margin: 0 0 6px;
  font-size: 0.82rem;
  color: #c9bfa8;
  font-weight: 500;
}

.profile-bg p {
  margin: 0;
  font-size: 0.85rem;
  line-height: 1.75;
  color: #d6ccb6;
}

.profile-actions {
  display: flex;
  gap: 10px;
  margin-top: 18px;
}

.profile-actions button {
  flex: 1;
  padding: 10px 0;
  border: none;
  border-radius: 10px;
  font-size: 0.88rem;
  cursor: pointer;
}

.btn-relations {
  background: rgba(201, 162, 39, 0.9);
  color: #1d1a12;
  font-weight: 600;
}
.pro-badge {
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  background: rgba(120, 180, 255, 0.18);
  color: #a9d3ff;
  letter-spacing: 1px;
}
.pro-panel {
  margin-top: 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.12);
  padding-top: 10px;
}
.pro-toggle {
  background: none;
  border: none;
  color: rgba(255, 255, 255, 0.72);
  font-size: 13px;
  cursor: pointer;
  padding: 0;
}
.pro-body { margin-top: 8px; display: flex; flex-direction: column; gap: 6px; }
.pro-brief { font-size: 13px; opacity: 0.9; }
.pro-pressure { font-size: 12px; opacity: 0.62; }
.pro-charge { font-size: 12px; color: #ffcf87; }
.pro-card {
  font-size: 13px;
  line-height: 1.6;
  padding-left: 10px;
  border-left: 2px solid rgba(140, 190, 255, 0.5);
}
.pro-card strong { margin-right: 2px; color: #bcd9ff; }

.free-action-hint { margin: 6px 2px 0; font-size: 12px; color: var(--text-secondary); }
.ban-mask { position: fixed; inset: 0; background: rgba(0,0,0,.72); display: flex; align-items: center; justify-content: center; z-index: 3000; padding: 20px; }
.ban-card { background: var(--bg-color); border: 1px solid var(--border-color); border-radius: 14px; padding: 22px 20px; max-width: 420px; width: 100%; text-align: center; }
.ban-card h3 { margin: 0 0 12px; color: #e5484d; }
.ban-card p { margin: 6px 0; font-size: 14px; line-height: 1.6; }
.ban-qq { font-size: 18px; font-weight: 700; color: var(--accent-color); }
.ban-actions { margin-top: 16px; display: flex; justify-content: center; }
.turn-points.negative { color: #e5484d; }

/* 弹窗内扫码付款 */
.pay-inline { margin: 6px 0 12px; }
.pay-method-tabs {
  display: flex;
  gap: 8px;
  justify-content: center;
  margin-bottom: 10px;
}
.pay-method-tab {
  padding: 6px 16px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: rgba(255, 255, 255, 0.04);
  color: #cdc9c3;
  font-size: 0.84rem;
  cursor: pointer;
}
.pay-method-tab.active {
  border-color: rgba(255, 212, 121, 0.6);
  background: rgba(255, 212, 121, 0.14);
  color: #ffd479;
}
.pay-qr-box {
  display: flex;
  justify-content: center;
  margin-bottom: 8px;
}
.pay-qr-box img {
  width: 168px;
  height: 168px;
  object-fit: contain;
  border-radius: 10px;
  background: #fff;
  padding: 6px;
}
.pay-qr-missing {
  margin: 0;
  padding: 22px 12px;
  width: 168px;
  border-radius: 10px;
  border: 1px dashed rgba(255, 255, 255, 0.2);
  font-size: 0.8rem;
  line-height: 1.6;
  color: #a6a29a;
}
.pay-amount {
  margin: 0 0 10px;
  font-size: 0.85rem;
  line-height: 1.6;
  color: #cdc9c3;
}
.pay-amount strong { color: #ffd479; font-size: 1rem; }
.pay-file-row {
  display: flex;
  align-items: center;
  gap: 8px;
  justify-content: center;
  flex-wrap: wrap;
  margin-bottom: 8px;
  cursor: pointer;
}
.pay-file-row input[type="file"] { display: none; }
.pay-file-btn {
  padding: 7px 14px;
  border-radius: 8px;
  border: 1px dashed rgba(255, 255, 255, 0.28);
  font-size: 0.84rem;
  color: #e8e6e3;
}
.pay-file-name {
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 0.75rem;
  font-style: normal;
  color: #a6a29a;
}
.pay-error { margin: 6px 0 0; font-size: 0.8rem; color: #ff8a80; }
.pay-ok { margin: 6px 0 0; font-size: 0.8rem; color: #8bd17c; }
.sidebar-intro {
  margin: 0;
  font-size: 0.82rem;
  line-height: 1.85;
  color: rgba(255, 255, 255, 0.72);
  white-space: pre-wrap;
}
</style>

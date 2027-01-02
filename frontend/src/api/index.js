import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 160000  // LLM 生成剧情可能较慢
})

// 请求拦截器 - 添加token
api.interceptors.request.use(
  config => {
    const token = localStorage.getItem('token')
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
    return config
  },
  error => Promise.reject(error)
)

// 响应拦截器 - 处理错误
api.interceptors.response.use(
  response => response.data,
  error => {
    if (error.response?.status === 401) {
      localStorage.removeItem('token')
      localStorage.removeItem('user')
      // 带上当前地址，登录后能回到刚才那一局，而不是丢回首页
      const here = window.location.pathname + window.location.search
      const target = here.startsWith('/login') ? '/login' : `/login?redirect=${encodeURIComponent(here)}`
      window.location.href = target
    }
    return Promise.reject(error)
  }
)

// 认证API
export const authAPI = {
  register: (data) => api.post('/auth/register', data),
  login: (data) => api.post('/auth/login', data),
  me: () => api.get('/auth/me'),
  updateNickname: (nickname) => api.put('/auth/me/nickname', { nickname })
}

// 游戏API
export const gameAPI = {
  createSession: (data) => api.post('/game/session', data),
  getQuota: (sessionId) => api.get('/game/quota', { params: sessionId ? { session_id: sessionId } : {} }),
  performAction: (data) => api.post('/game/action', data, { headers: { 'X-Game-Session-Id': String(data?.game_session_id ?? '') } }),
  getSession: (id) => api.get(`/game/session/${id}`),
  getGameState: (id) => api.get(`/game/session/${id}/state`),
  getSessions: () => api.get('/game/sessions'),
  getTurns: (id) => api.get(`/game/session/${id}/turns`),
  rewind: (id, turnIndex) => api.post(`/game/session/${id}/rewind`, { turn_index: turnIndex }),
  deleteSession: (id) => api.delete(`/game/session/${id}`),
  shareSession: (id, shared) => api.post(`/game/session/${id}/share`, { shared }),
  exchangeInfo: (id) => api.get(`/game/session/${id}/exchange-info`),
  exchangeAction: (id) => api.post(`/game/session/${id}/exchange`),
  getCharacters: (params) => api.get('/game/characters', { params }),
  getCharacterDetail: (novel, name, timeline) => api.get(`/game/character/${encodeURIComponent(novel)}/${encodeURIComponent(name)}`, { params: { timeline } }),
  getNovels: () => api.get('/game/novels'),
  campaigns: () => api.get('/game/campaigns'),
  campaign: (id) => api.get(`/game/campaigns/${id}`),
}

// 自定义角色（私有，只有自己能看见）
export const customCharacterAPI = {
  list: (novel) => api.get('/custom-characters', { params: novel ? { novel } : {} }),
  create: (data) => api.post('/custom-characters', data),
  update: (id, data) => api.put(`/custom-characters/${id}`, data),
  remove: (id) => api.delete(`/custom-characters/${id}`),
}

// 自定义时间节点（私有，只有自己能看见，只能配自定义角色）
export const customTimelineAPI = {
  list: (novel) => api.get('/custom-timelines', { params: novel ? { novel } : {} }),
  create: (data) => api.post('/custom-timelines', data),
  update: (id, data) => api.put(`/custom-timelines/${id}`, data),
  recheck: (id) => api.post(`/custom-timelines/${id}/recheck`),
  remove: (id) => api.delete(`/custom-timelines/${id}`),
}

// 社区 API：世界角色、点击埋点、投票、天梯
export const communityAPI = {
  getWorldCharacters: (novel) => api.get(`/community/world/${encodeURIComponent(novel)}/characters`),
  trackWorldClick: (novel) => api.post('/community/world-click', { novel }),
  getWorldVotes: () => api.get('/community/world-votes'),
  voteWorld: (worldName) => api.post('/community/world-vote', { world_name: worldName }),
  getSuggestions: (params) => api.get('/community/suggestions', { params }),
  createSuggestion: (data) => api.post('/community/suggestions', data),
  voteSuggestion: (id) => api.post(`/community/suggestions/${id}/vote`),
  getLadder: (params) => api.get('/community/ladder', { params }),
  getSharedDialog: (sessionId) => api.get(`/community/shared/${sessionId}/dialog`),
  // 社区分享世界（公开浏览，不需要登录）
  worlds: (params) => api.get('/community/worlds', { params }),
  worldDetail: (id) => api.get(`/community/worlds/${id}`),
}

// 付款 API（扫码转账 + 上传截图 + 人工审核）
export const paymentAPI = {
  plans: () => api.get('/payments/plans'),
  createOrder: (formData) =>
    api.post('/payments/orders', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  myOrders: () => api.get('/payments/orders')
}

// 自建世界（只有本人可见）
export const customWorldAPI = {
  list: () => api.get('/custom-worlds'),
  create: (data) => api.post('/custom-worlds', data),
  update: (id, data) => api.put(`/custom-worlds/${id}`, data),
  recheck: (id) => api.post(`/custom-worlds/${id}/recheck`),
  remove: (id) => api.delete(`/custom-worlds/${id}`),
  share: (id) => api.post(`/custom-worlds/${id}/share`),
  unshare: (id) => api.post(`/custom-worlds/${id}/unshare`)
}

// 世界评价（短评 + 1–10 分评分）
export const reviewAPI = {
  summary: (worldType, refs) =>
    api.get('/worlds/reviews/summary', { params: refs ? { world_type: worldType, refs } : { world_type: worldType } }),
  list: (worldType, worldRef) =>
    api.get('/worlds/reviews', { params: { world_type: worldType, world_ref: worldRef } }),
  submit: (data) => api.post('/worlds/reviews', data),
  remove: (worldType, worldRef) =>
    api.delete('/worlds/reviews', { params: { world_type: worldType, world_ref: worldRef } })
}

// 管理后台 API（需要 X-Admin-Key 请求头）
export const adminAPI = {
  lookupUser: (q, adminKey) =>
    api.get('/admin/lookup', { params: { q }, headers: { 'X-Admin-Key': adminKey } }),

  listUsers: (params, adminKey) =>
    api.get('/admin/users', { params, headers: { 'X-Admin-Key': adminKey } }),

  addQuota: (userId, amount, adminKey) =>
    api.post('/admin/add-quota', null, { params: { user_id: userId, amount }, headers: { 'X-Admin-Key': adminKey } }),

  setUnlimited: (userId, adminKey, days = 30) =>
    api.post('/admin/monthly-unlimited', null, { params: { user_id: userId, days }, headers: { 'X-Admin-Key': adminKey } }),

  cancelUnlimited: (userId, adminKey) =>
    api.delete('/admin/monthly-unlimited', { params: { user_id: userId }, headers: { 'X-Admin-Key': adminKey } }),

  // 会员档位：standard / plus / pro / max
  setTier: (userId, tier, days, adminKey) =>
    api.post('/admin/set-tier', null, { params: { user_id: userId, tier, days }, headers: { 'X-Admin-Key': adminKey } }),
  cancelTier: (userId, adminKey) =>
    api.delete('/admin/set-tier', { params: { user_id: userId }, headers: { 'X-Admin-Key': adminKey } }),

  // 封禁 / 解封
  banUser: (userId, reason, adminKey) =>
    api.post('/admin/ban', null, { params: { user_id: userId, reason }, headers: { 'X-Admin-Key': adminKey } }),
  unbanUser: (userId, adminKey) =>
    api.post('/admin/unban', null, { params: { user_id: userId }, headers: { 'X-Admin-Key': adminKey } }),

  // 可观测性
  trace: (sessionId, adminKey, limit = 120) =>
    api.get(`/admin/trace/${sessionId}`, { params: { limit }, headers: { 'X-Admin-Key': adminKey } }),
  metrics: (adminKey) =>
    api.get('/admin/metrics', { headers: { 'X-Admin-Key': adminKey } }),

  // 活跃用户趋势（今日 / 7日 / 30日，含游客）

  // 世界评价管理
  listReviews: (params, adminKey) =>
    api.get('/admin/reviews', { params, headers: { 'X-Admin-Key': adminKey } }),
  deleteReview: (id, adminKey) =>
    api.delete(`/admin/reviews/${id}`, { headers: { 'X-Admin-Key': adminKey } }),

  // 自建世界管理
  customWorldStats: (adminKey) =>
    api.get('/admin/custom-worlds/stats', { headers: { 'X-Admin-Key': adminKey } }),
  listCustomWorlds: (params, adminKey) =>
    api.get('/admin/custom-worlds', { params, headers: { 'X-Admin-Key': adminKey } }),
  approveCustomWorld: (id, adminKey) =>
    api.post(`/admin/custom-worlds/${id}/approve`, null, { headers: { 'X-Admin-Key': adminKey } }),
  rejectCustomWorld: (id, adminKey, reason) =>
    api.post(`/admin/custom-worlds/${id}/reject`, null, { params: { reason }, headers: { 'X-Admin-Key': adminKey } }),
  takedownCustomWorld: (id, adminKey, reason) =>
    api.post(`/admin/custom-worlds/${id}/takedown`, null, { params: { reason }, headers: { 'X-Admin-Key': adminKey } }),
  deleteCustomWorld: (id, adminKey) =>
    api.delete(`/admin/custom-worlds/${id}`, { headers: { 'X-Admin-Key': adminKey } }),
  activeUsers: (range, adminKey) =>
    api.get('/admin/active-users', { params: { range }, headers: { 'X-Admin-Key': adminKey } }),

  // 付款订单审核
  paymentStats: (adminKey) =>
    api.get('/admin/payments/stats', { headers: { 'X-Admin-Key': adminKey } }),
  listPayments: (params, adminKey) =>
    api.get('/admin/payments', { params, headers: { 'X-Admin-Key': adminKey } }),
  paymentScreenshot: (orderId, adminKey) =>
    api.get(`/admin/payments/${orderId}/screenshot`, {
      headers: { 'X-Admin-Key': adminKey },
      responseType: 'blob'
    }),
  approvePayment: (orderId, adminKey, days) =>
    api.post(`/admin/payments/${orderId}/approve`, null, {
      params: days ? { days } : {}, headers: { 'X-Admin-Key': adminKey }
    }),
  rejectPayment: (orderId, adminKey, reason) =>
    api.post(`/admin/payments/${orderId}/reject`, null, {
      params: { reason }, headers: { 'X-Admin-Key': adminKey }
    }),

  // 后台：用户存档与逐回合输入输出
  userSessions: (userId, adminKey) =>
    api.get(`/admin/user/${userId}/sessions`, { headers: { 'X-Admin-Key': adminKey } }),
  sessionTurns: (sessionId, adminKey) =>
    api.get(`/admin/session/${sessionId}/turns`, { headers: { 'X-Admin-Key': adminKey } }),

  // Novel CRUD
  listNovels: (adminKey) =>
    api.get('/admin/novels', { headers: { 'X-Admin-Key': adminKey } }),
  createNovel: (data, adminKey) =>
    api.post('/admin/novels', data, { headers: { 'X-Admin-Key': adminKey } }),
  updateNovel: (id, data, adminKey) =>
    api.put(`/admin/novels/${id}`, data, { headers: { 'X-Admin-Key': adminKey } }),
  deleteNovel: (id, adminKey) =>
    api.delete(`/admin/novels/${id}`, { headers: { 'X-Admin-Key': adminKey } }),

  // Timeline CRUD
  listTimelines: (novelId, adminKey) =>
    api.get('/admin/timelines', { params: { novel_id: novelId }, headers: { 'X-Admin-Key': adminKey } }),
  createTimeline: (data, adminKey) =>
    api.post('/admin/timelines', data, { headers: { 'X-Admin-Key': adminKey } }),
  updateTimeline: (id, data, adminKey) =>
    api.put(`/admin/timelines/${id}`, data, { headers: { 'X-Admin-Key': adminKey } }),
  deleteTimeline: (id, adminKey) =>
    api.delete(`/admin/timelines/${id}`, { headers: { 'X-Admin-Key': adminKey } }),

  // Character CRUD
  listCharacters: (params, adminKey) =>
    api.get('/admin/characters', { params, headers: { 'X-Admin-Key': adminKey } }),
  createCharacter: (data, adminKey) =>
    api.post('/admin/characters', data, { headers: { 'X-Admin-Key': adminKey } }),
  getCharacter: (id, adminKey) =>
    api.get(`/admin/characters/${id}`, { headers: { 'X-Admin-Key': adminKey } }),
  updateCharacter: (id, data, adminKey) =>
    api.put(`/admin/characters/${id}`, data, { headers: { 'X-Admin-Key': adminKey } }),
  deleteCharacter: (id, adminKey) =>
    api.delete(`/admin/characters/${id}`, { headers: { 'X-Admin-Key': adminKey } }),
}

export default api

// 分享战报（公开页只走匿名 token 接口，不碰私有 session 接口）
export const shareAPI = {
  create: (sessionId, data) => api.post(`/game/session/${sessionId}/share`, data),
  get: (token) => api.get(`/share/${token}`),
  revoke: (sessionId, shareId) => api.delete(`/game/session/${sessionId}/share/${shareId}`),
}

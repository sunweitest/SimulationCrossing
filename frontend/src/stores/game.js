import { defineStore } from 'pinia'
import { ref } from 'vue'
import { gameAPI } from '@/api'

export const useGameStore = defineStore('game', () => {
  const currentSession = ref(null)
  const gameState = ref(null)
  const isGenerating = ref(false)
  const mySessions = ref([])
  const isSessionsLoading = ref(false)

  const createGameSession = async (characterData, mode = 'fun', extra = {}) => {
    const response = await gameAPI.createSession({ character: characterData, mode, ...(extra || {}) })
    currentSession.value = response
    return response
  }

  const performAction = async (action) => {
    if (!currentSession.value) return

    isGenerating.value = true
    try {
      const response = await gameAPI.performAction({
        action,
        game_session_id: currentSession.value.id
      })
      isGenerating.value = false
      return response
    } catch (error) {
      isGenerating.value = false
      throw error
    }
  }

  const performActionStream = async (action, callbacks = {}) => {
    if (!currentSession.value) return

    isGenerating.value = true
    let finalScene = null

    try {
      const headers = { 'Content-Type': 'application/json' }
      const token = localStorage.getItem('token')
      if (token) {
        headers.Authorization = `Bearer ${token}`
      }
      // 限流中间件据此判断本次是否使用「本局积分兑换次数」
      if (currentSession.value?.id) {
        headers['X-Game-Session-Id'] = String(currentSession.value.id)
      }

      const response = await fetch('/api/game/action/stream', {
        method: 'POST',
        headers,
        body: JSON.stringify({
          action,
          game_session_id: currentSession.value.id,
          // 专业模式：同一次行动的重试复用同一个 id，服务端不重复结算
          turn_request_id: callbacks.turnRequestId || (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`)
        })
      })

      if (!response.ok) {
        let detail = '执行行动失败'
        // body 只能读一次：先 json() 再 text() 会抛
        // "Failed to execute 'text' on 'Response': body stream already read"
        let raw = ''
        try {
          raw = await response.text()
        } catch {
          raw = ''
        }
        if (raw) {
          try {
            const parsed = JSON.parse(raw)
            detail = parsed.detail || parsed.message || raw
          } catch {
            detail = raw
          }
        }
        const error = new Error(typeof detail === 'string' ? detail : detail.message || '执行行动失败')
        error.response = { status: response.status, data: { detail } }
        throw error
      }

      const reader = response.body.getReader()
      const decoder = new TextDecoder('utf-8')
      let buffer = ''

      const handleEvent = (rawEvent) => {
        const lines = rawEvent.split('\n')
        let eventName = 'message'
        const dataLines = []

        for (const line of lines) {
          if (line.startsWith('event:')) {
            eventName = line.slice(6).trim()
          } else if (line.startsWith('data:')) {
            dataLines.push(line.slice(5).trimStart())
          }
        }

        if (!dataLines.length) return

        const dataText = dataLines.join('\n')
        const payload = JSON.parse(dataText)

        if (eventName === 'status') callbacks.onStatus?.(payload)
        if (eventName === 'agent_activity') callbacks.onAgentActivity?.(payload)
        if (eventName === 'story_chunk') callbacks.onStoryChunk?.(payload.delta || '')
        if (eventName === 'scene') {
          finalScene = payload
          currentSession.value.current_scene = payload
          currentSession.value.points = Math.max(0, currentSession.value.points + (payload.game_update.points_awarded || 0))
          callbacks.onScene?.(payload)
        }
        if (eventName === 'done') callbacks.onDone?.(payload)
      }

      while (true) {
        const { value, done } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const events = buffer.split('\n\n')
        buffer = events.pop() || ''
        for (const event of events) {
          if (event.trim()) handleEvent(event)
        }
      }

      buffer += decoder.decode()
      if (buffer.trim()) handleEvent(buffer)

      return finalScene
    } finally {
      isGenerating.value = false
    }
  }

  const loadGameState = async (sessionId) => {
    const state = await gameAPI.getGameState(sessionId)
    gameState.value = state
    return state
  }

  const loadExistingSession = async (sessionId) => {
    const session = await gameAPI.getSession(sessionId)
    currentSession.value = session
    return session
  }

  const listSessions = async () => {
    isSessionsLoading.value = true
    try {
      const data = await gameAPI.getSessions()
      mySessions.value = data
      return data
    } finally {
      isSessionsLoading.value = false
    }
  }

  const deleteSession = async (sessionId) => {
    await gameAPI.deleteSession(sessionId)
    mySessions.value = mySessions.value.filter(s => s.id !== sessionId)
    // 如果删除的是当前正在玩的会话，一并清除
    if (currentSession.value?.id === sessionId) {
      currentSession.value = null
      gameState.value = null
    }
  }

  const setSessionShared = async (sessionId, shared) => {
    const data = await gameAPI.shareSession(sessionId, shared)
    const item = mySessions.value.find(s => s.id === sessionId)
    if (item) item.is_shared = !!data.is_shared
    return data
  }

  const resetGame = () => {
    currentSession.value = null
    gameState.value = null
    isGenerating.value = false
    mySessions.value = []
  }

  return {
    currentSession,
    gameState,
    isGenerating,
    mySessions,
    isSessionsLoading,
    createGameSession,
    performAction,
    performActionStream,
    loadGameState,
    loadExistingSession,
    listSessions,
    deleteSession,
    setSessionShared,
    resetGame
  }
})

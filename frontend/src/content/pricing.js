/**
 * 定价
 *
 * 价格与权益只在这里维护；定价页与次数弹窗都读这份数据。
 * 成本核算不对外展示（对外只讲「一回合 = 一次」）。
 */
export const PRICING_META = {
  updated: '2026-12-08',
  /** 各档单日硬上限，与后端 config 保持一致（standard/year 都是标准档） */
  monthlyDailyCap: 60,
  plusDailyCap: 120,
  proDailyCap: 200,
  maxDailyCap: 420,
}

export const PLANS = [
  {
    id: 'free',
    name: '免费',
    price: '0',
    unit: '元',
    tier: 'none',
    dailyCap: 0,
    tag: '先玩再说',
    quota: ['未登录 4 次 / 天', '登录后共 6 次 / 天', '回溯、看剧情不消耗'],
    note: '每天 0 点恢复额度',
    cta: '直接开玩',
    highlight: false,
  },
  {
    id: 'month',
    name: '月卡',
    price: '19.9',
    unit: '元',
    tier: 'standard',
    dailyCap: 60,
    tag: '一个月内不限次',
    quota: ['30 天不限次', '单日上限 60 次（防脚本）', '娱乐、专业、战役全模式'],
    note: '适合一天玩十来回合的人',
    cta: '开通月卡',
    highlight: true,
  },
  {
    id: 'plus',
    name: 'Plus 月卡',
    price: '39.9',
    unit: '元',
    tier: 'plus',
    dailyCap: 120,
    tag: '标准档的 2 倍',
    quota: ['30 天不限次', '单日上限 120 次', '战役约 20–30 局 / 天'],
    note: '适合天天打战役、专业模式的人',
    cta: '开通 Plus',
    highlight: false,
  },
  {
    id: 'pro',
    name: 'Pro 月卡',
    price: '69',
    unit: '元',
    tier: 'pro',
    dailyCap: 200,
    tag: '重度玩家',
    quota: ['30 天不限次', '单日上限 200 次', '战役约 35–50 局 / 天'],
    note: '一天能玩三四个小时以上',
    cta: '开通 Pro',
    highlight: false,
  },
  {
    id: 'max',
    name: 'Max 月卡',
    price: '139',
    unit: '元',
    tier: 'max',
    dailyCap: 420,
    tag: '事实上不限次',
    quota: ['30 天不限次', '单日上限 420 次（公平使用）', '战役约 70–100 局 / 天'],
    note: '正常手速碰不到上限；脚本照样会被挡',
    cta: '开通 Max',
    highlight: false,
  },
  {
    id: 'year',
    name: '年卡',
    price: '249',
    unit: '元',
    tier: 'standard',
    dailyCap: 60,
    tag: '折合 20.8 元 / 月',
    quota: ['365 天不限次', '单日上限 60 次', '一年内所有新内容'],
    note: '一次付清一年，不用每月续费',
    cta: '开通年卡',
    highlight: false,
  },
]

export const PRICING_FAQ = [
  {
    q: '怎么算一次？',
    a: '你每点一次行动选项、或自己写一句行动，算一次。创建角色、看剧情、回溯到之前的回合都不算。',
  },
  {
    q: '为什么有单日上限？',
    a: '不限次的东西最容易被脚本刷。标准 60 次、Plus 120 次、Pro 200 次、Max 420 次，都按行动次数计；战役/专业一回合 3–6 次，正常手速很难碰到，真需要更多加作者 QQ 说明用途即可。',
  },
  {
    q: '现在怎么付钱？',
    a: '在定价页点「开通」那一档，用支付宝或微信扫码付款（金额与所选套餐一致），付完把「付款成功」页面截图上传，我核对金额后开通，通常当天生效、最晚次日。截图只用于核对这一笔，不会公开。',
  },
  {
    q: '会涨价吗？我的卡会受影响吗？',
    a: '可能随模型成本调整，但已购买的时长按购买时的价格履约，不会中途缩短。',
  },
  {
    q: '能退吗？',
    a: '月卡/Plus/Pro/Max/年卡开通后 24 小时内且未超 10 次行动可全额退。细则见「退款政策」。',
  },
  {
    q: '专业模式 / 战役模式要另外收费吗？',
    a: '不单独收费。专业模式与战役模式都包含在现有会员里，按每回合实际发生的行动次数扣次（通常 3–6 次）。',
  },
  {
    q: '为什么没有按次买的包了？',
    a: '按次包玩战役很亏（一回合 3–6 次），容易被误以为「买一次能玩很久」。现在只卖时长卡，额度按天重置，玩多玩少都不心疼。',
  },
]

// 世界配图统一入口：只用 webp，路径写死成 public 下的 URL。
// 之前是 `import xImage from '../../../images/x.png'` 静态导入，而 images/*.png 被 .gitignore
// 的 `*.png` 排除（仓库太大），导致 clone 下来 npm run build 直接报「找不到文件」。
// 改成 URL 字符串后，构建不再依赖本地大图；hero 缺失时用 400×225 缩略图兜底。
export const WORLD_ART = {
  '三国演义': { slug: 'sanguo', caption: '赤壁风起，天下三分' },
  '水浒传': { slug: 'shuihu', caption: '梁山泊上，聚义听潮' },
  '明代': { slug: 'mingdai', caption: '宫阙深处，风云暗涌' },
  '清代': { slug: 'qingdai', caption: '旧梦将醒，破晓在即' },
  '西游记': { slug: 'xiyou', caption: '西行路上，妖雾重重' },
  '金瓶梅': { slug: 'jinpingmei', caption: '清河县里，浮世众生' },
  '废土末世': { slug: 'wasteland', caption: '废土荒原，文明余烬' },
  '红楼梦': { slug: 'hongloumeng', caption: '大观园里，一梦浮生' },
  '封神演义': { slug: 'fengshen', caption: '三界押注，商亡周兴' },
  '武侠江湖': { slug: 'wuxia', caption: '一柄刀，一个理由' },
  '仙侠修真': { slug: 'xianxia', caption: '从杂役到雷劫之下' },
  '都市修真': { slug: 'urban', caption: '写字楼里，灵气初醒' },
  '日常生活': { slug: 'daily', caption: '周一早高峰，日子照旧' },
  '都市霸总': { slug: 'bazong', caption: '三十亿的价码，和一纸婚约' },
  '魔戒远征': { slug: 'mojie', caption: '把戒指带回它出生的山' },
  '春秋战国': { slug: 'chunqiu', caption: '五百年乱世，礼崩乐坏' },
  '楚汉争霸': { slug: 'chuhan', caption: '楚河汉界，四年定天下' },
  '西汉': { slug: 'xihan', caption: '大风起兮，四百年汉家' },
  '东汉': { slug: 'donghan', caption: '光武中兴，明章之治' },
  '西晋': { slug: 'xijin', caption: '三分归晋，一梦金墉' },
  '东晋': { slug: 'dongjin', caption: '衣冠南渡，江左百年' },
  '南北朝': { slug: 'nanbeichao', caption: '隔江对峙，佛光照血' },
  '隋': { slug: 'sui', caption: '开河凿渠，二世而亡' },
  '唐': { slug: 'datang', caption: '贞观开元，万国来朝' },
  '五代十国': { slug: 'wudai', caption: '五十三年，八姓十四君' },
  '北宋': { slug: 'bianjing', caption: '汴河千帆，文治之盛' },
  '南宋': { slug: 'nansong', caption: '西湖歌舞，崖山落日' },
  '辛亥革命': { slug: 'xinhai', caption: '武昌枪响，共和初立' },
}

export const FALLBACK_SLUG = 'sanguo'

export const slugOf = (novel) => (WORLD_ART[novel] || WORLD_ART['三国演义']).slug
export const heroOf = (novel) => `/images/hero/${slugOf(novel)}.webp`
export const thumbOf = (novel) => `/images/covers/${slugOf(novel)}.webp`
export const captionOf = (novel) => (WORLD_ART[novel] || WORLD_ART['三国演义']).caption

/** 两层背景：hero 在上、缩略图在下；hero 缺失（404）时浏览器自然露出缩略图 */
export const bgLayers = (novel) => `url("${heroOf(novel)}"), url("${thumbOf(novel)}")`

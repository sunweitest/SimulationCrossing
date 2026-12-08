// 等待名句的取序逻辑：洗牌袋（shuffle bag）。
// 每轮把全部条目打乱逐条发出，一轮内不重复；下一轮重新洗，
// 若新一轮第一条与上一轮最后一条相同则换位，避免跨轮连续重复。
// 这样既是随机展示，又保证 32 条名句都会轮到，不会因为运气只看到少数几条。
export function createQuoteShuffler(total, random = Math.random) {
  let bag = []
  let last = -1

  const refill = () => {
    bag = Array.from({ length: total }, (_, i) => i)
    for (let i = bag.length - 1; i > 0; i -= 1) {
      const j = Math.floor(random() * (i + 1))
      const tmp = bag[i]
      bag[i] = bag[j]
      bag[j] = tmp
    }
    if (bag.length > 1 && bag[0] === last) {
      const tmp = bag[0]
      bag[0] = bag[bag.length - 1]
      bag[bag.length - 1] = tmp
    }
  }

  return {
    next() {
      if (!total) return -1
      if (!bag.length) refill()
      last = bag.shift()
      return last
    },
  }
}

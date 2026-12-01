#!/usr/bin/env python3
"""为每个开局节点批量生成 3 条贴合场景的初始行动选项。

为什么离线跑：开场白是静态的（角色 + 时间线 + 场景都写在 JSON 里），开局那一刻用户最没耐心，
不该在首屏等一次 LLM。生成结果写回 content/worlds/*.json 的 `initial_choices`，
导入后随节点一起进库；只有场景/使命变了才重生成（按哈希判断）。

用法（仓库根）：
    python3 scripts/gen_choices.py --sample 20          # 跨世界抽样，只打印不写
    python3 scripts/gen_choices.py --worlds 废土末世 魔戒远征
    python3 scripts/gen_choices.py --all --concurrency 4  # 全量
    python3 scripts/gen_choices.py --all --force          # 忽略缓存重跑
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
WORLDS = REPO / "content" / "worlds"
ENV = REPO / "backend" / ".env"

SYSTEM = "你是一个中文互动小说的开场设计师。你只输出 JSON，不解释。"

TEMPLATE = """下面是某互动小说的一局开局。请写 3 条玩家此刻可以立刻执行的具体行动。

世界：{novel}
时间线：{timeline}（{timeline_desc}）
人物：{name}，{gender}{age}岁，身份是{rank}
人物底色：{background}
此刻处境：{dynamic_background}
开场白：{scene}
本局使命：{mission_title} —— {mission_goal}

要求：
1. 三条各走一个方向：①先处理眼前最紧的那件事 ②冒险、对抗或赌一把 ③从人嘴里或现场摸清情况（要具体到动作和对象，不许写"观察环境"这种空话）。
2. 每条 8~16 个汉字，动词开头，写"做什么"，不写心理活动，不加标点结尾。
3. 必须能从开场白直接接上，用到场景里已经出现的人、物、地点。
4. 不要用"开始/尝试/继续"这类空动词，不写序号、引号。
4b. 三条里最多一条用"问"；不要连用揪、拽、拉、扯这类抓人的动词（全局最多一次），其余换成更冷的动作：递、放、挡、听、数、烧、藏、笑、不出声、把某样东西推过去。
5. 只输出 JSON 数组，例如 ["伸手按住桌上的匕首", "把信塞进火里烧了", "问船夫昨晚谁来过"]"""


def load_env() -> tuple[str, str, str]:
    key = os.environ.get("DEEPSEEK_API_KEY", "")
    base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    model = os.environ.get("DEEPSEEK_MODEL", "deepseek-v4-flash")
    if not key and ENV.exists():
        for line in ENV.read_text(encoding="utf-8").splitlines():
            if "=" not in line or line.strip().startswith("#"):
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"')
            if k.strip() == "DEEPSEEK_API_KEY" and not key:
                key = v
            elif k.strip() == "DEEPSEEK_BASE_URL" and "DEEPSEEK_BASE_URL" not in os.environ:
                base = v or base
            elif k.strip() == "DEEPSEEK_MODEL" and "DEEPSEEK_MODEL" not in os.environ:
                model = v or model
    if not key:
        sys.exit("没有 DEEPSEEK_API_KEY（环境变量或 backend/.env）")
    return key, base.rstrip("/"), model


def scene_hash(block: dict, ch: dict, tl: dict) -> str:
    raw = "|".join([
        ch.get("name", ""), str(ch.get("age", "")), ch.get("rank", ""),
        tl.get("name", ""), block.get("initial_scene", ""),
        block.get("background", ""), block.get("mission", {}).get("title", ""),
        block.get("mission", {}).get("goal", ""),
    ])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def call_llm(key: str, base: str, model: str, prompt: str) -> list[str]:
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.9,
        "max_tokens": 400,
        # 推理模型会把 reasoning_content 算进 max_tokens，不关思考就会返回空 content
        "thinking": {"type": "disabled"},
    }
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.load(resp)
    text = data["choices"][0]["message"].get("content") or ""
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        raise ValueError(f"模型没返回数组：{text[:120]}")
    arr = json.loads(m.group(0))
    out = []
    for item in arr:
        s = str(item).strip().strip("。.!！?？\"'“”")
        if s and 4 <= len(s) <= 24:
            out.append(s)
    if len(out) < 3:
        raise ValueError(f"有效选项不足 3 条：{arr}")
    return out[:3]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worlds", nargs="*", help="只处理这些世界")
    ap.add_argument("--all", action="store_true", help="全量生成")
    ap.add_argument("--sample", type=int, default=0, help="跨世界抽样 N 条，只打印不写")
    ap.add_argument("--only", nargs="*", help="只处理这些角色名")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--force", action="store_true", help="忽略哈希缓存")
    ap.add_argument("--dry-run", action="store_true", help="不请求模型，只列出待处理节点")
    args = ap.parse_args()

    key, base, model = load_env()

    files = sorted(WORLDS.glob("*.json"))
    worlds = []
    for f in files:
        d = json.loads(f.read_text(encoding="utf-8"))
        if args.worlds and d.get("novel") not in args.worlds:
            continue
        worlds.append((f, d))
    worlds.sort(key=lambda x: x[1].get("sort_order", 999))

    # 收集任务
    tasks = []  # (file, data, ch, tl_name, block)
    for f, d in worlds:
        tls = {t["name"]: t for t in d.get("timelines", [])}
        for ch in d.get("characters", []):
            if args.only and ch.get("name") not in args.only:
                continue
            for tl_name, block in (ch.get("timelines") or {}).items():
                tl = tls.get(tl_name, {"name": tl_name, "description": ""})
                if not args.force and block.get("initial_choices_hash") == scene_hash(block, ch, tl):
                    continue
                tasks.append((f, d, ch, tl, block))

    if args.sample:
        # 跨世界轮转抽样
        by_world: dict[str, list] = {}
        for t in tasks:
            by_world.setdefault(t[1]["novel"], []).append(t)
        picked, i = [], 0
        while len(picked) < args.sample and any(by_world.values()):
            for name in list(by_world):
                if by_world[name]:
                    picked.append(by_world[name].pop(0))
                    i += 1
                    if len(picked) >= args.sample:
                        break
        tasks = picked

    print(f"待处理 {len(tasks)} 个开局节点（模型 {model}）")
    if args.dry_run:
        for _, d, ch, tl, _ in tasks[:30]:
            print(f"  {d['novel']} / {ch['name']} / {tl['name']}")
        return

    results: dict[int, list[str]] = {}
    started = time.time()
    ok = fail = 0
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = {}
        for idx, (_, d, ch, tl, block) in enumerate(tasks):
            prompt = TEMPLATE.format(
                novel=d["novel"], timeline=tl["name"], timeline_desc=tl.get("description", ""),
                name=ch["name"], gender=ch.get("gender", ""), age=ch.get("age", ""),
                rank=ch.get("rank", ""), background=(ch.get("background") or "")[:110],
                dynamic_background=(block.get("background") or "")[:120],
                scene=(block.get("initial_scene") or "")[:260],
                mission_title=block.get("mission", {}).get("title", ""),
                mission_goal=block.get("mission", {}).get("goal", ""),
            )
            futures[pool.submit(call_llm, key, base, model, prompt)] = idx

        for fut in as_completed(futures):
            idx = futures[fut]
            _, d, ch, tl, block = tasks[idx]
            try:
                choices = fut.result()
                results[idx] = choices
                ok += 1
                print(f"  ✓ {d['novel']}/{ch['name']}/{tl['name']}：{'｜'.join(choices)}")
            except Exception as exc:  # noqa: BLE001
                fail += 1
                print(f"  ✗ {d['novel']}/{ch['name']}/{tl['name']}：{exc}")

    if args.sample:
        print(f"\n抽样 {len(results)} 条（未写文件）：成功 {ok} / 失败 {fail}")
        return

    # 写回 JSON
    touched: dict[pathlib.Path, dict] = {}
    for idx, (f, d, ch, tl, block) in enumerate(tasks):
        if idx not in results:
            continue
        block["initial_choices"] = results[idx]
        block["initial_choices_hash"] = scene_hash(block, ch, tl)
        touched[f] = d
    for f, d in touched.items():
        f.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"\n成功 {ok} / 失败 {fail}，用时 {time.time() - started:.0f}s，写入 {len(touched)} 个文件")


if __name__ == "__main__":
    main()

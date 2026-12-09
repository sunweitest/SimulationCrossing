#!/usr/bin/env python3
"""剧情连续性探针：验证「摘要不被截断」「人物状态跟得上」「战役离场账本生效」。

背景（2026-12-09）：测试号 test@qq.com 的项羽存档里，刘邦已经离营回霸上，
后续回合又把他写回场面。定位到三处：
  1. 摘要 max_tokens=1024，模型写超后被截断，最新转折（离营）没进概要；
  2. 压缩只保留 1 回合原文，人物状态从截断的概要里提取，停在几回合前；
  3. 战役 roster 用节拍静态名单，已离场角色仍会被导演点名出手。

用法：python3 continuity_probe.py [--campaign]
输出：JSON，断言失败时 exit 1。
"""
import json
import os
import random
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("NOVEL_BASE", "http://127.0.0.1:8000")
PSQL = ["sudo", "-u", "postgres", "psql", "-d", "simulation_crossing", "-t", "-A", "-c"]
TERMINAL = "。！？…”」』.!?"


def call(path, body=None, token=None, method="POST", timeout=300):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json",
                 **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw or "{}")
        except Exception:
            return e.code, {"raw": raw[:300]}


def sql(q):
    return subprocess.run(PSQL + [q], capture_output=True, text=True).stdout.strip()


def register(prefix):
    phone = f"137{random.randint(10000000, 99999999)}"
    st, reg = call("/api/auth/register", {"phone": phone, "password": "Test123456",
                                          "nickname": f"{prefix}{random.randint(100,999)}",
                                          "agree_terms": True})
    assert st == 200, (st, reg)
    uid = reg["user"]["id"]
    subprocess.run(["sudo", "redis-cli", "set", f"rate_limit:user:{uid}:unlimited", "1", "EX", "86400"],
                   check=True, capture_output=True)
    return uid, reg["access_token"]


def wait_summary(sid, want, timeout=25):
    for _ in range(timeout * 2):
        try:
            row = sql(f"select summary_turn_count from game_sessions where id={sid}")
            if row and int(row) >= want:
                return int(row)
        except Exception:
            pass
        time.sleep(0.5)
    return int(sql(f"select summary_turn_count from game_sessions where id={sid}") or 0)


def fun_probe(results):
    """娱乐模式：连续 6 回合，检查摘要是否截断、人物状态是否掉队。"""
    uid, tok = register("cont")
    st, sess = call("/api/game/session", {
        "mode": "fun",
        "character": {"novel": "三国演义", "timeline": "赤壁之战", "name": "曹操",
                      "gender": "男性", "age": 54, "character_type": "preset"}}, tok)
    assert st == 200, (st, sess)
    sid = sess["id"]
    actions = [
        "我让许褚带亲兵退出帐外，只留谋士在侧",
        "我问荀彧：蒋干昨夜去了哪里，为何至今未归",
        "我命人沿江搜寻蒋干的船，活要见人",
        "我暂不发兵，先叫蔡瑁来问水寨布防",
        "我让蔡瑁回去整军，三日后再议",
        "我独坐帐中，把蒋干那封旧信烧了",
    ]
    for i, act in enumerate(actions, 1):
        st, resp = call("/api/game/action", {"game_session_id": sid, "action": act,
                                            "turn_request_id": f"cont-fun-{i}"}, tok)
        assert st == 200, (i, st, resp)
        wait_summary(sid, max(0, i - 3))

    summary = sql(f"select running_summary from game_sessions where id={sid}") or ""
    turns = int(sql(f"select count(*) - 1 from scene_history where game_session_id={sid}") or 0)
    turn_cnt = int(sql(f"select summary_turn_count from game_sessions where id={sid}") or 0)
    state = sql(f"select characters_state::text from game_sessions where id={sid}") or "{}"
    try:
        state_turn = json.loads(state).get("last_updated_turn")
    except Exception:
        state_turn = None

    results.append({"name": "fun.summary_not_truncated",
                    "pass": bool(summary) and summary.rstrip()[-1] in TERMINAL,
                    "detail": f"ends={summary.rstrip()[-20:] if summary else None}"})
    results.append({"name": "fun.summary_caught_up",
                    "pass": turn_cnt >= max(0, turns - 3),
                    "detail": f"summary_turn={turn_cnt} turns={turns}"})
    results.append({"name": "fun.summary_length_sane",
                    "pass": 300 <= len(summary) <= 1600,
                    "detail": f"chars={len(summary)}"})
    results.append({"name": "fun.characters_state_fresh",
                    "pass": state_turn == turn_cnt,
                    "detail": f"state_turn={state_turn} summary_turn={turn_cnt}"})
    try:
        chars = json.loads(state).get("characters") or []
    except Exception:
        chars = []
    results.append({"name": "fun.characters_state_has_roster",
                    "pass": len(chars) >= 3 and all(c.get("name") for c in chars),
                    "detail": f"characters={len(chars)}"})
    print(json.dumps({"session": sid, "uid": uid}, ensure_ascii=False))
    return sid, uid


def campaign_probe(results):
    """战役模式：让刘邦离营，检查离场账本是否建立并在后续回合保持。"""
    uid, tok = register("camp")
    st, sess = call("/api/game/session", {
        "campaign_id": "hongmen_banquet", "player_role_id": "zhang_liang",
        "character": {"novel": "x", "name": "x", "timeline": "x", "gender": "男",
                      "age": 40, "character_type": "custom"}}, tok)
    assert st == 200, (st, sess)
    sid = sess["id"]
    actions = [
        "我附耳劝沛公借如厕离席，我留下周旋",
        "我捧白璧入帐，代沛公向项王谢罪",
        "我请项伯代为缓颊，说沛公已回霸上整军",
        "我向范增敬酒，把话头引向关中封赏",
    ]
    for i, act in enumerate(actions, 1):
        st, resp = call("/api/game/action", {"game_session_id": sid, "action": act,
                                            "turn_request_id": f"cont-camp-{i}"}, tok)
        assert st == 200, (i, st, resp)

    state_raw = sql(f"select campaign_state::text from game_sessions where id={sid}") or "{}"
    try:
        absent = json.loads(state_raw).get("absent") or []
    except Exception:
        absent = []
    results.append({"name": "campaign.absent_ledger_started",
                    "pass": bool(absent),
                    "detail": f"absent={absent}"})
    print(json.dumps({"session": sid, "uid": uid}, ensure_ascii=False))
    return sid, uid


def cleanup(sids, uids):
    if not sids:
        return
    cond = ",".join(str(s) for s in sids)
    uids_sql = ",".join(str(u) for u in uids)
    subprocess.run(["sudo", "-u", "postgres", "psql", "-d", "simulation_crossing", "-c", f"""
delete from share_cards where game_session_id in ({cond});
delete from pro_facts where session_id in ({cond});
delete from pro_turn_runs where session_id in ({cond});
delete from scene_history where game_session_id in ({cond});
delete from choice_history where game_session_id in ({cond});
delete from game_sessions where id in ({cond});
delete from users where id in ({uids_sql});
"""], capture_output=True)


if __name__ == "__main__":
    results, sids, uids = [], [], []
    sid, uid = fun_probe(results)
    sids.append(sid); uids.append(uid)
    if "--campaign" in sys.argv:
        sid, uid = campaign_probe(results)
        sids.append(sid); uids.append(uid)
    cleanup(sids, uids)

    failed = [r for r in results if not r["pass"]]
    print(json.dumps({"results": results, "passed": len(results) - len(failed),
                      "failed": len(failed)}, ensure_ascii=False, indent=1))
    sys.exit(1 if failed else 0)

#!/usr/bin/env python3
"""SRS 间隔复习排程器（二刷专用）。

机制（刷题方案二刷轮 · 2026-11-30 立）：
- 每题入列后按会话天数排三站复习：入列日 +2、+7、+14（会话序号，跳天自动顺延）
- 每站 60 秒口述「套路+骨架+复杂度」：pass 进下一站；fail 当场动手+记★+重置回第 0 站
- 三站全过 = 结业出队

用法：
  python3 srs_review.py init                     # 初始化（清空状态）
  python3 srs_review.py add 1,3,50               # 本会话入列一批题号
  python3 srs_review.py today                    # 本会话复习队列（未指定天数则自动+1）
  python3 srs_review.py today --day 5            # 指定查看第 5 会话
  python3 srs_review.py pass 50                  # 50 号本会话站口述通过
  python3 srs_review.py fail 50                  # 50 号卡壳：重置 + 回炉登记
  python3 srs_review.py status                   # 全量台账

状态文件：content/个人记录/srs_state.json（与 wiki 同库，随 git 提交）
"""
import argparse
import json
import os
import sys

INTERVALS = [2, 7, 14]          # 三站间隔（会话天数）
STAGE_NAMES = ["①入列", "②第2站(+2)", "③第7站(+7)", "④第14站(+14)"]

DEFAULT_STATE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..", "..", "..", "..", "..",
    "interview-wiki", "content", "个人记录", "srs_state.json")

STATE = os.environ.get("SRS_STATE", os.path.normpath(DEFAULT_STATE))


def load():
    if not os.path.exists(STATE):
        return {"next_day": 0, "days": {}, "items": {}}
    with open(STATE, encoding="utf-8") as f:
        return json.load(f)


def save(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


def parse_nums(arg):
    out = []
    for tok in arg.replace("，", ",").split(","):
        tok = tok.strip()
        if tok:
            out.append(int(tok))
    return out


def cmd_add(nums):
    s = load()
    s["next_day"] += 1
    day = s["next_day"]
    for n in nums:
        if n in s["items"] and s["items"][n]["stage"] > 0:
            print(f"[跳过] {n} 已在队列中（第 {s['items'][n]['day']} 会话入列）")
            continue
        s["items"][n] = {"day": day, "stage": 0, "fail_count": 0}
        s["days"].setdefault(str(day), []).append(n)
    save(s)
    print(f"[入列] 第 {day} 会话 += {nums}（队列共 {len(s['items'])} 题）")


def review_due(s, day):
    """某会话到期应复习的题号列表（按当前 stage 计算下站）。"""
    due = []
    for n, it in sorted(s["items"].items()):
        due_at = it["day"] + INTERVALS[it["stage"]]
        if due_at == day:
            due.append((int(n), it, due_at))
    return due


def cmd_today(args_day):
    s = load()
    day = args_day
    if day is None:
        day = s["next_day"] + 1     # 默认看下一会话
    due = review_due(s, day)
    print(f"══ 第 {day} 会话复习队列（队列共 {len(s['items'])} 题，已结业 {sum(1 for i in s['items'].values() if i['stage'] >= len(INTERVALS))} 题）══")
    if not due:
        print("  （无到期复习——当天只有新入列批次）")
    for n, it, _ in sorted(due):
        print(f"  [口述60s] LC {n}  {STAGE_NAMES[it['stage']]}  入列于第{it['day']}会话"
              + (f"  ★fail×{it['fail_count']}" if it["fail_count"] else ""))
    print(f"合计复习 {len(due)} 道（pass→下一站 / fail→重置+回炉动手）")


def cmd_mark(n, passed):
    s = load()
    key = str(n)
    if key not in s["items"]:
        print(f"[错误] {n} 不在队列中（先 add）")
        return
    it = s["items"][key]
    if passed:
        it["stage"] += 1
        if it["stage"] >= len(INTERVALS):
            print(f"[结业] LC {n} 三站全过，出队 🎉")
        else:
            print(f"[过] LC {n} → 下一站：第 {it['day'] + INTERVALS[it['stage']]} 会话")
    else:
        it["stage"] = 0
        it["day"] = load()["next_day"] + 1  # 重置：从下一会话重新起算
        it["fail_count"] += 1
        print(f"[卡壳] LC {n} → 重置！下一会话重新入列（fail×{it['fail_count']}，记★进错题本）")
    save(s)


def cmd_status():
    s = load()
    print(f"══ SRS 台账（会话进度 {s['next_day']}，队列 {len(s['items'])} 题）══")
    for n, it in sorted(s["items"].items(), key=lambda kv: int(kv[0])):
        stage = it["stage"]
        mark = "✅结业" if stage >= len(INTERVALS) else f"站{stage}→第{it['day']+INTERVALS[stage]}会话复习"
        print(f"  LC {n:<4} {STAGE_NAMES[min(stage, len(INTERVALS)-1)]:<14} 入列第{it['day']:>2}会话  {mark}"
              + (f"  ★fail×{it['fail_count']}" if it["fail_count"] else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "add", "today", "pass", "fail", "status"])
    ap.add_argument("nums", nargs="?", default="")
    ap.add_argument("--day", type=int, default=None)
    a = ap.parse_args()

    if a.cmd == "init":
        save({"next_day": 0, "days": {}, "items": {}})
        print("[初始化] SRS 状态已清空")
    elif a.cmd == "add":
        if not a.nums:
            sys.exit("用法: srs_review.py add 1,3,50")
        cmd_add(parse_nums(a.nums))
    elif a.cmd == "today":
        cmd_today(a.day)
    elif a.cmd in ("pass", "fail"):
        if not a.nums:
            sys.exit(f"用法: srs_review.py {a.cmd} <题号>")
        for n in parse_nums(a.nums):
            cmd_mark(n, a.cmd == "pass")
    elif a.cmd == "status":
        cmd_status()


if __name__ == "__main__":
    main()

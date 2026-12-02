#!/usr/bin/env python3
"""content-write 内容校验脚本。

对 Markdown 文件做机械检查，拦截已知模式的表述残留。

规则分级：
- 硬违规（word）：禁词扫描，超过 --baseline 时退出码 1
- 建议类（struct/punct/synonym）：代码块语言标注、中文句内半角标点、
  同义轮换；只报告，永不导致失败

用法:
    python content_lint.py <file.md> [file2.md ...]
    python content_lint.py --baseline 3 <file.md>       # 存量文档容忍 3 处硬违规
    python content_lint.py --disable word,synonym f.md  # 关闭指定规则
    python content_lint.py --json f.md                  # 结构化输出
    python content_lint.py --selftest                   # 自检

退出码: 0 通过；1 硬违规超 baseline；2 用法错误

边界：
- 情态词（可能/也许/大概/倾向于）永不标记——置信度是内容，不是风格。
- 同义轮换词组自定且极小（见 SYNONYM_GROUPS），宁可漏报不可误报。
- 脚本只拦截已知模式，不判断内容级问题（重复表述、术语与系统行为
  一致性、信息层级）；这些仍需按 SKILL.md 第九节通读复验。
"""

import argparse
import json
import re
import sys
from pathlib import Path

WORDS_FILE = Path(__file__).parent.parent / "assets" / "lint-words.txt"

# 中文句内半角标点：相邻字符是中文（含全角标点）时判定为句子标点
CN_CONTEXT = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")

# 同义轮换词组：同一文档内两个以上成员均出现时报建议类。
# 词组自定、初版极小；误报语境（如 Go 的 error 与 Java 的 Exception
# 是两个概念）不入组。后缀排除避免「客户端」误算「客户」。
SYNONYM_GROUPS = (
    ("崩溃", "异常退出"),
)
SYNONYM_BLOCKED_SUFFIX = {
    "崩溃": ("时",),
}

RULES = ("word", "struct", "punct", "synonym")


def load_words():
    words = []
    for line in WORDS_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            words.append(line)
    return words


def strip_inline_code(text):
    """去掉行内代码 `...`，避免代码内标点被误判。"""
    return re.sub(r"`[^`]*`", "", text)


def check_file(path, disabled=frozenset()):
    findings = []
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    # 建议类记录 (行号, 规则, 消息)；硬违规记录 (行号, "word", 消息)
    prose_lines = []  # (行号, 净文本) 供同义轮换跨行统计

    in_code = False
    for i, line in enumerate(lines, 1):
        # 代码块围栏：进出切换，围栏行本身不做内容检查
        if line.lstrip().startswith("```"):
            if not in_code:
                # 开栅栏必须标记语言
                fence = line.strip()
                if fence == "```" or fence == "``` ":
                    if "struct" not in disabled:
                        findings.append((i, "struct", "代码块未标注语言", line.strip()))
            in_code = not in_code
            continue
        if in_code:
            continue

        # 净文本：行内代码已剥离
        stripped = strip_inline_code(line)
        prose_lines.append((i, stripped))

        # 禁词（硬违规）
        if "word" not in disabled:
            for w in load_words():
                if w in stripped:
                    findings.append((i, "word", f"禁词「{w}」", line.strip()))

        # 中文句内半角逗号/分号
        if "punct" not in disabled:
            for j, ch in enumerate(stripped):
                if ch in ",;":
                    prev = stripped[j - 1] if j > 0 else ""
                    nxt = stripped[j + 1] if j + 1 < len(stripped) else ""
                    if CN_CONTEXT.match(prev) or (nxt and CN_CONTEXT.match(nxt)):
                        findings.append((i, "punct", f"中文句内半角标点「{ch}」", line.strip()))

    # 同义轮换：文档级跨行统计
    if "synonym" not in disabled:
        joined = [(no, t) for no, t in prose_lines]
        for group in SYNONYM_GROUPS:
            counts = {}
            first_line = {}
            for member in group:
                blocked = SYNONYM_BLOCKED_SUFFIX.get(member, ())
                for no, t in joined:
                    start = 0
                    hit = False
                    while True:
                        idx = t.find(member, start)
                        if idx < 0:
                            break
                        tail = t[idx + len(member):]
                        if not any(tail.startswith(sfx) for sfx in blocked):
                            hit = True
                            break
                        start = idx + 1
                    if hit:
                        counts[member] = counts.get(member, 0) + 1
                        first_line.setdefault(member, no)
            if sum(1 for c in counts.values() if c > 0) >= 2:
                detail = "、".join(
                    f"{m}×{c}" for m, c in counts.items() if c > 0
                )
                no = min(first_line[m] for m in counts if counts[m] > 0)
                suggest = group[0]
                findings.append(
                    (no, "synonym", f"同义轮换：{detail} 混用，建议统一用「{suggest}」", "")
                )

    return findings


def run_quiet(text, **kw):
    """自检用：对文本直接跑，返回 (硬违规数, 发现列表)。"""
    import tempfile

    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write(text)
        tmp = Path(f.name)
    try:
        findings = check_file(tmp, disabled=kw.get("disabled", frozenset()))
        hard = sum(1 for x in findings if x[1] == "word")
        return hard, findings
    finally:
        tmp.unlink()


def selftest():
    ok = []

    def check(name, cond):
        ok.append((name, cond))
        return cond

    hard, _ = run_quiet("正常段落，recover 捕获 panic。\n")
    check("正常文本零硬违规", hard == 0)

    hard, f = run_quiet("引擎杀死整个进程。\n")
    check("禁词硬违规", hard >= 1)

    hard, _ = run_quiet("引擎杀死整个进程。\n", disabled=frozenset({"word"}))
    check("--disable word 后零硬违规", hard == 0)

    hard, _ = run_quiet("请求可能已失败。原因可能是数据格式不一致。\n")
    check("情态词不标记", hard == 0)

    hard, f = run_quiet("进程崩溃，随后异常退出。\n")
    check("同义轮换报告为建议类", any(x[1] == "synonym" for x in f))
    check("同义轮换不计硬违规", hard == 0)

    hard, f = run_quiet("客户端报错，客户信息缺失。\n")
    check("无词组命中不报", not any(x[1] == "synonym" for x in f))

    struct_hit = any(
        x[1] == "struct"
        for x in check_file(Path("nonexist"), disabled=frozenset())
    ) if False else None
    # 裸围栏用临时文件验证
    import tempfile

    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write("```\nbare\n```\n")
        p = Path(f.name)
    try:
        fnd = check_file(p)
        check("裸围栏报 struct", any(x[1] == "struct" for x in fnd))
    finally:
        p.unlink()

    failed = [n for n, c in ok if not c]
    for n, c in ok:
        print(("ok   " if c else "FAIL ") + n)
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description="content-write 内容校验")
    ap.add_argument("files", nargs="*", help="待检查的 Markdown 文件")
    ap.add_argument("--baseline", type=int, default=0,
                    help="容忍的硬违规数（存量文档接入用）")
    ap.add_argument("--disable", default="", help="关闭的规则名，逗号分隔: word,struct,punct,synonym")
    ap.add_argument("--json", action="store_true", help="结构化输出")
    ap.add_argument("--selftest", action="store_true", help="自检")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.files:
        print(__doc__)
        return 2

    disabled = frozenset(x for x in args.disable.split(",") if x)
    unknown = disabled - set(RULES)
    if unknown:
        print(f"[ERR] 未知规则: {','.join(unknown)}，可选: {','.join(RULES)}")
        return 2

    hard_total = 0
    all_out = []
    for arg in args.files:
        p = Path(arg)
        if not p.is_file():
            print(f"[ERR] 文件不存在: {arg}")
            hard_total += 1
            continue
        findings = check_file(p, disabled)
        for lineno, kind, msg, ctx in findings:
            sev = "硬违规" if kind == "word" else "建议"
            all_out.append({
                "file": str(p), "line": lineno, "rule": kind, "severity": sev,
                "message": msg, "context": ctx,
            })
            if not args.json:
                ctx_s = f": {ctx}" if ctx else ""
                print(f"{p}: 行{lineno} [{kind}/{sev}] {msg}{ctx_s}")
        hard_total += sum(1 for x in findings if x[1] == "word")

    if args.json:
        print(json.dumps(all_out, ensure_ascii=False, indent=1))
        return 1 if hard_total > args.baseline else 0

    if hard_total > args.baseline:
        print(f"\n硬违规 {hard_total} 处，超过 baseline {args.baseline}")
        return 1
    print("通过（建议类不计入失败）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

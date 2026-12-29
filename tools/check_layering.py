#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""StructGen 分层检查（AGENTS §3.3）：structures/ 层不许 include mc/ 或 ll/。

用法：
    python tools/check_layering.py            # 只扫 src/structures，越界退出码 1
    python tools/check_layering.py --json

白名单（与 mods/StructGen/README.md「依赖」一节一一对应）：
    structures/*            本层
    internal/*              SG 内部实现头（miniz 等私有包装）
    kernel/*  world/*  features/*    Rupina 的纯数据层头（随 Rupina 编译，只借头）
    Diag.h                  日志设施（生产 = Rupina/src/Diag.h；探针 = 测试替身）
    miniz.h                 解压声明（miniz.c 由链接方编译）
    <...>                   尖括号头一律放行（标准库 / nlohmann / fmt）
其余引号 include（尤其 mc/、ll/、server/、api/）都是跨层越界。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001 - 老终端不支持就按默认编码
        pass

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "structures"

ALLOW_PREFIX = ("structures/", "internal/", "kernel/", "world/", "features/")
ALLOW_EXACT = ("Diag.h", "miniz.h")
BANNED_PREFIX = ("mc/", "ll/")

INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]')


def strip_comments(text: str) -> list[str]:
    """去掉 // 行注释与 /* */ 块注释，保留行号。"""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            while i < n and text[i] != "\n":
                i += 1
        elif c == "/" and nxt == "*":
            while i < n and not (text[i] == "*" and i + 1 < n and text[i + 1] == "/"):
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out).split("\n")


def check() -> list[dict]:
    findings = []
    for path in sorted(SRC.glob("*")):
        if path.suffix not in (".h", ".cpp"):
            continue
        for lineno, line in enumerate(strip_comments(path.read_text(encoding="utf-8")), 1):
            m = INCLUDE_RE.match(line)
            if not m:
                continue
            inc = m.group(1)
            if inc.startswith(ALLOW_PREFIX) or inc in ALLOW_EXACT:
                continue
            if line.lstrip().startswith("#include <"):
                continue  # 标准库 / 第三方包头
            rule = "L301" if inc.startswith(BANNED_PREFIX) else "L302"
            findings.append({"rule": rule, "file": path.name, "line": lineno, "include": inc})
    return findings


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    findings = check()
    files = len([p for p in SRC.glob("*") if p.suffix in (".h", ".cpp")])
    if args.json:
        print(json.dumps({"files": files, "findings": findings}, ensure_ascii=False, indent=2))
        return 1 if findings else 0
    for f in findings:
        print(f"[{f['rule']}] src/structures/{f['file']}:{f['line']} 越界 include \"{f['include']}\"")
    print(f"分层检查 {files} 个文件：越界 {len(findings)} 条"
          f"（允许 structures/ internal/ kernel/ world/ features/ Diag.h miniz.h 与尖括号头）")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())

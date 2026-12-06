#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给 `state_families.json` 的每条族规则写入 `observed` 限制（从实测表生成，不许手填）。

## 为什么要有这个字段

`state_families.json` 的 `schema.domain` 是"Bedrock 可能会用什么值"（Java 抄来的词表）；
`bedrock_states.json` 的 `observed` 才是"BDS 真的写进世界库见过什么值"。2026-11-23 客户端进服
报错（关键词 `Ladder`）的根因就是前者被当成了后者 —— 例如 `ladder` 的 `facing_direction`
domain 是 0..5，实测只有 0。

所以每条族规则现在必须带一个 `observed`：该族在 `bedrock_states.json` 里，**逐键的实测值并集**。
它是**文档 + 校验锚点**，不是运行期规则 —— 真正生效的是 `bedrock_states.json` 逐方块的 `observed`
（比族并集更严：同族里 `oak_stairs` 一个键都没实测，`acacia_stairs` 却有）。`state_validate.py`
会核对本字段与实测表一致，任何人手改这里都会被它抓出来。

## 用法

    python tools/gen_family_observed.py            # 写回 state_families.json（幂等）
    python tools/gen_family_observed.py --dry-run  # 只打印覆盖统计，不写盘
"""
import argparse
import collections
import json
import os
import sys

import paths

ROOT = paths.blockmap_root()
FAMILIES = os.path.join(ROOT or '', 'state_families.json')
TRUTH = os.path.join(ROOT or '', 'bedrock_states.json')


def family_members(truth):
    """族名 → 该族的 Bedrock 方块名（bedrock_states.json 的 family 字段是唯一归属依据）。"""
    members = collections.defaultdict(list)
    for name, block in truth['blocks'].items():
        if block.get('family'):
            members[block['family']].append(name)
    return members


def observed_union(truth, names):
    """族内所有方块 → {键: sorted(实测值并集)}；没有任何实测键的返回 {}。"""
    union = collections.defaultdict(set)
    for name in names:
        for key, spec in (truth['blocks'][name].get('states') or {}).items():
            union[key].update(spec.get('observed') or ())
    return {key: sorted(values) for key, values in sorted(union.items()) if values}


def coverage(truth, names):
    """(该族里至少有一个实测键的方块数, 该族方块数)。"""
    with_observed = sum(1 for name in names if any(
        spec.get('observed') for spec in (truth['blocks'][name].get('states') or {}).values()))
    return with_observed, len(names)


def rewrite(families_doc, truth):
    """原地给每个族插入/替换 `observed`（放在 schema 之后），返回逐族统计。"""
    members = family_members(truth)
    stats = []
    for family_name, family in families_doc['families'].items():
        names = members.get(family_name, [])
        field = observed_union(truth, names)
        hit, total = coverage(truth, names)
        stats.append((family_name, hit, total, sum(len(v) for v in field.values())))
        rebuilt = {}
        for key, value in family.items():
            if key == 'observed':
                continue
            rebuilt[key] = value
            if key == 'schema':
                rebuilt['observed'] = field
        if 'schema' not in family:
            rebuilt['observed'] = field
        families_doc['families'][family_name] = rebuilt
    return stats


def main():
    parser = argparse.ArgumentParser(description='给状态族写入 observed 限制')
    parser.add_argument('--root', default=ROOT, help='映射表数据根（默认 mods/StructGen/data/blockmap）')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if not args.root:
        print('找不到映射表目录；用 --root 指定', file=sys.stderr)
        return 2
    path = os.path.join(args.root, 'state_families.json')
    families_doc = json.load(open(path, encoding='utf-8'))
    truth = json.load(open(os.path.join(args.root, 'bedrock_states.json'), encoding='utf-8'))
    stats = rewrite(families_doc, truth)
    print('%-18s %5s %5s %6s' % ('族', '实测块', '块数', '实测键值'))
    for family_name, hit, total, values in stats:
        print('%-18s %5d %5d %6d%s' % (family_name, hit, total, values, '' if hit else '   ← 全族零实测'))
    if args.dry_run:
        return 0
    text = json.dumps(families_doc, ensure_ascii=False, indent=1)
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    print('已写回 %s' % path)
    return 0


if __name__ == '__main__':
    sys.exit(main())

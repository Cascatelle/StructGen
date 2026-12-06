#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对抗审计：`state_families.json` 里每一条规则的证据等级（不信任任何既有校验）。

审计口径（三个独立证据源，互不替代）：
  ① **world**：BDS 自己写进世界库的 subchunk 调色板（`bedrock_states.json` 的 `observed`）；
  ② **exe**：`bedrock_server_mod.exe` 的 NUL 结尾串表 —— 只证明 token 存在，不证明值域；
  ③ **java**：官方 `.nbt` 模板里真实出现过的 Java 键/值 —— 证明"转换器的输入长什么样"。

对每条规则（族的 `java` 规则、`schema` 键、`add` 常量）判定四档：
  `实测`   —— 目标键在 world 里出现过，且这条规则能输出的**每一个值**都在 world 里出现过；
  `Java抄` —— 目标键 world 见过，但输出值域来自 Java/枚举外推（有值从没被实测见过）；
             或目标键与值域都只存在于 Java 语义里；
  `exe`    —— 目标键只在 exe 串表里出现过（名字存在，值域未知）；
  `猜`     —— 三个源都没有证据。

另记两类"结构性"红旗：
  `伪值域` —— `map` 的**输入**值里有 Java 模板从未出现过的值（例如 Java 的 ladder 只有
              north/south/east/west，映射表里却有 down/up）—— 说明那张表是从别处（Java
              的 BlockFace 枚举）抄来的，不是从该方块实测来的；
  `越界`   —— schema 值域比 world 实测值域宽（多出来的值没有任何实测样本）。

用法：
    python tools/state_audit.py                 # Markdown 表
    python tools/state_audit.py --json          # 机器可读
    python tools/state_audit.py --suspicious    # 只列 Java抄/猜 的规则（嫌疑人名单）
"""
import argparse
import collections
import glob
import json
import os
import re
import struct
import sys

import paths

ROOT = paths.blockmap_root()
FAMILIES = os.path.join(ROOT or '', 'state_families.json')
TRUTH = os.path.join(ROOT or '', 'bedrock_states.json')
EXE = paths.server_exe()
TEMPLATES = paths.template_root()
LEVELS = ('实测', 'Java抄', 'exe', '猜')


def exe_tokens(path):
    """exe 里 NUL 结尾的 token 集合（含命名空间键与裸状态键）。"""
    if not os.path.isfile(path):
        return set()
    data = open(path, 'rb').read()
    return {m.decode() for m in re.findall(rb'\x00([a-z][a-z0-9_:]{2,63})\x00', data)}


def java_inputs(root):
    """官方 .nbt（Java 格式）→ {方块名: {状态键: {值}}}；这是转换器真正吃到的输入。"""
    if not os.path.isdir(root):
        return {}
    # nbt_reader 留在 Rupina/tools（解析器属产物转换器）；这里显式加它的目录。
    sys.path.insert(0, os.path.join(paths.mods_root(), 'Rupina', 'tools'))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from nbt_reader import parse_document, NbtError
    out = collections.defaultdict(lambda: collections.defaultdict(set))
    for path in glob.glob(os.path.join(root, '**', 'structures', '**', '*.nbt'), recursive=True):
        try:
            doc, _enc = parse_document(open(path, 'rb').read())
        except (NbtError, struct.error, ValueError, OSError):
            continue
        palette = doc.get('palettes') or ([doc['palette']] if 'palette' in doc else [])
        for entry in palette[0] if palette else []:
            if not isinstance(entry, dict) or not isinstance(entry.get('Name'), str):
                continue
            props = entry.get('Properties') or {}
            for key, value in props.items():
                out[entry['Name']][key].add(str(value))
    return out


def family_members(truth):
    """族名 → 该族覆盖的 Bedrock 方块名（bedrock_states.json 的 family 字段）。"""
    members = collections.defaultdict(list)
    for name, block in truth['blocks'].items():
        if block.get('family'):
            members[block['family']].append(name)
    return members


def world_observed(truth, names):
    """这些方块在 world 里实测到的 {键: {值}}（族内并集）。"""
    seen = collections.defaultdict(set)
    sampled = []
    for name in names:
        block = truth['blocks'].get(name) or {}
        if not block.get('states'):
            continue
        hit = {key: set(spec.get('observed') or []) for key, spec in block['states'].items()
               if spec.get('observed')}
        if hit:
            sampled.append(name)
            for key, values in hit.items():
                seen[key] |= values
    return seen, sampled


def grade(rule, key, observed, tokens):
    """单条 java 规则 → (等级, 说明)。"""
    if rule.get('drop'):
        absent = key not in observed
        return ('实测' if absent else 'Java抄'), ('world 无此键（丢弃正确）' if absent
                                                else 'world 实测有此键，丢弃会丢信息')
    target = rule.get('to') or key
    if target not in observed:
        return ('exe' if target in tokens else '猜'), '目标键没有 world 样本'
    want = {str(v) for v in rule.get('map', {}).values()} if rule.get('map') else set()
    missing = sorted(want - observed[target])
    if want and missing:
        return 'Java抄', '值域未实测：' + ','.join(missing)
    return '实测', '键与值域都有 world 样本'


def audit(truth, families, java, tokens):
    members = family_members(truth)
    rows = []
    for family_name, family in families.items():
        names = members.get(family_name, [])
        observed, sampled = world_observed(truth, names)
        # Java 侧输入：族内成员（Java 名去掉命名空间后同名）出现过哪些键/值
        jkeys = collections.defaultdict(set)
        for name in names:
            short = name.split(':', 1)[-1]
            for table in java:
                if table.split(':', 1)[-1] == short:
                    for key, values in java[table].items():
                        jkeys[key] |= values
        for key, rule in (family.get('java') or {}).items():
            level, why = grade(rule, key, observed, tokens)
            flags = []
            source_values = jkeys.get(key, set())
            if rule.get('map'):
                ghost = sorted(set(rule['map']) - source_values) if source_values else []
                if ghost:
                    flags.append('伪值域:' + ','.join(ghost))
            if rule.get('drop') and key in jkeys:
                flags.append('Java 输入有该键')
            rows.append({'family': family_name, 'rule': 'java.' + key, 'level': level, 'why': why,
                         'flags': flags, 'source': f'java {key}→{rule.get("to", key)}'
                         if not rule.get('drop') else f'java {key}→丢弃'})
        for key, spec in (family.get('schema') or {}).items():
            domain = {str(v) for v in spec.get('domain') or []}
            if key in observed:
                missing = sorted(domain - observed[key])
                level = '实测' if not missing else 'Java抄'
                why = ('值域全实测' if not missing else '值域未实测：' + ','.join(missing))
                flags = ['越界:' + ','.join(missing)] if missing else []
            else:
                level = 'exe' if key in tokens else '猜'
                why, flags = '目标键没有 world 样本', ['值域无实测样本']
            rows.append({'family': family_name, 'rule': 'schema.' + key, 'level': level, 'why': why,
                         'flags': flags, 'source': f'{key} 值域 {len(domain)} 个'})
    return rows, members


def print_markdown(rows, members, only_suspicious):
    print('| 族 | 规则 | 证据等级 | 依据 | 红旗 | 族内 world 样本 |')
    print('|---|---|---|---|---|---|')
    for row in rows:
        if only_suspicious and row['level'] in ('实测',):
            continue
        print('| %s | `%s` | **%s** | %s | %s | %d |'
              % (row['family'], row['rule'], row['level'], row['why'],
                 '、'.join(row['flags']) or '—', len(members.get(row['family'], []))))


def main():
    parser = argparse.ArgumentParser(description='状态映射表对抗审计')
    parser.add_argument('--suspicious', action='store_true', help='只列非"实测"的规则')
    parser.add_argument('--json', action='store_true', help='输出 JSON')
    args = parser.parse_args()
    families = json.load(open(FAMILIES, encoding='utf-8'))['families']
    truth = json.load(open(TRUTH, encoding='utf-8'))
    tokens = exe_tokens(EXE)
    java = java_inputs(TEMPLATES)
    rows, members = audit(truth, families, java, tokens)
    if args.json:
        print(json.dumps({'rows': rows}, ensure_ascii=False, indent=1))
        return 0
    counts = collections.Counter(row['level'] for row in rows)
    if '实测' not in counts:
        counts['实测'] = 0
    print('规则总数 %d | %s' % (len(rows), ' | '.join('%s %d' % (lvl, counts[lvl]) for lvl in LEVELS)))
    print()
    print_markdown(rows, members, args.suspicious)
    print()
    suspicious = [row for row in rows if row['level'] in ('Java抄', '猜')]
    print('嫌疑人（Java抄/猜）%d 条：' % len(suspicious))
    for row in sorted(suspicious, key=lambda r: (LEVELS.index(r['level']), r['family'])):
        print('  [%s] %s · %s —— %s %s' % (row['level'], row['family'], row['rule'], row['why'],
                                           '；'.join(row['flags'])))
    return 0


if __name__ == '__main__':
    sys.exit(main())

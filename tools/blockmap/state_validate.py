#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线验证器：`packs/structures/*.bin` 里的每个方块状态值，拿去比对 BDS 的**实测**状态值。

不需要起服 —— 这是本任务的核心价值：映射对不对在离线就能证明。判据只有一个来源：
`bedrock_states.json` 的 `blocks[name].states[key].observed`（BDS 自己写进世界库见过的值）。

判定（2026-11-23 起"值 ∈ domain"不再算合格，见 state_families.json 的 observedGate）：
  ① `observed`  —— 方块在表里、键在模型里、键有实测、值在实测值域里 → 允许写；
  ② `noBlock`   —— 方块不在表里（键无从核对 = 未实测）；
  ③ `noStates`  —— 方块在表里但 states 为空（该方块不该带任何状态）；
  ④ `noKey` / `noObserved` / `notObserved` —— 键不在模型里 / 键没有任何实测值 / 值不在实测值域里。

②③④ 就是"按新口径应该被丢弃"的条目：**它们出现在 .bin 里 = 转换器漏了过滤**，退出码 1。
转换器正确时这里必须是全 0（丢弃账目在转换器 `report.txt` 的"状态实测门"一节）。

用法：
    python tools/state_validate.py                  # 全量
    python tools/state_validate.py --verbose        # 打印失败样例
    python tools/state_validate.py --families       # 族级实测覆盖率 + 族内 .bin 键值账
    python tools/state_validate.py --check-families # 核对 state_families.json 的 observed 与实测表一致
"""
import argparse
import collections
import glob
import os
import struct
import sys

import blockmap_rules
import paths

ROOT = paths.blockmap_root()
PACK = paths.pack_root()
STATUSES = ('notObserved', 'noObserved', 'noKey', 'noStates', 'noBlock')
STATUS_TEXT = {'observed': '实测', 'j2b': 'j2b 白名单', 'noBlock': '方块不在实测表',
               'noStates': '方块无状态模型', 'noKey': '键不在模型里', 'noObserved': '键无实测值',
               'notObserved': '值未实测'}
J2B_FILE = 'j2b_states.json'


def load_j2b(root):
    """j2b 白名单（转换期由 nbt2pack.py 生成）→ {方块: {键: {值}}}；缺失 = 空。"""
    import json
    path = os.path.join(root, J2B_FILE)
    if not os.path.isfile(path):
        return {}
    doc = json.load(open(path, encoding='utf-8'))
    return {name: {key: {str(v) for v in values} for key, values in (keys or {}).items()}
            for name, keys in (doc.get('blocks') or {}).items()}


def bin_palettes(root):
    """[(模板名, 状态串)]，按模板名排序，保证输出可复现。"""
    rows = []
    for path in sorted(glob.glob(os.path.join(root, '*.bin'))):
        data = open(path, 'rb').read()
        if data[:4] != b'RUPT':
            continue
        version, _flags = struct.unpack('<HH', data[4:8])
        count = struct.unpack('<I', data[20:24])[0]
        pos = 36 if version >= 2 else 32
        for _ in range(count):
            size = struct.unpack('<H', data[pos:pos + 2])[0]
            pos += 2
            rows.append((os.path.basename(path), data[pos:pos + size].decode('utf-8', 'replace')))
            pos += size
    return rows


def verdict(rules, j2b, name, key, value):
    """(status, detail)：status ∈ observed / j2b / 未通过。"""
    model = rules.observed_map(name)
    if model is None:
        return 'noBlock', '%s 不在 bedrock_states.json' % name
    if not model:
        return 'noStates', '%s 的 states 为空（不该带状态）' % name
    if key not in model:
        return 'noKey', '键 %s 不属于 %s（允许：%s）' % (key, name, ','.join(sorted(model)) or '无')
    if value in j2b.get(name, {}).get(key, ()):
        return 'j2b', ''
    if not model[key]:
        return 'noObserved', '键 %s 没有任何实测值' % key
    if value not in model[key]:
        return 'notObserved', '键 %s 的值 %s 未实测（实测：%s）' % (key, value, ','.join(model[key]))
    return 'observed', ''


def family_report(rules, written):
    """族 → [方块数, 有实测键的方块, 实测键值数, .bin 写出键值数, 其中未实测]。

    `written` 是 {Bedrock 名: (写出键值数, 未实测键值数)}。
    """
    import gen_family_observed

    members = gen_family_observed.family_members(rules.truth)
    rows = {}
    for family_name in rules.families_doc['families']:
        names = members.get(family_name, [])
        hit, total = gen_family_observed.coverage(rules.truth, names)
        values = sum(len(v) for v in gen_family_observed.observed_union(rules.truth, names).values())
        rows[family_name] = [total, hit, values, 0, 0]
    for name, (count, bad) in written.items():
        family = (rules.blocks.get(name) or {}).get('family')
        if family in rows:
            rows[family][3] += count
            rows[family][4] += bad
    return rows


def check_family_fields(rules):
    """state_families.json 的 observed 是否等于实测表并集（生成器产物不许手改漂移）。"""
    import gen_family_observed

    members = gen_family_observed.family_members(rules.truth)
    problems = []
    for family_name, family in rules.families_doc['families'].items():
        declared = family.get('observed')
        if declared is None:
            problems.append((family_name, '缺 observed 字段（跑 tools/gen_family_observed.py）'))
            continue
        want = gen_family_observed.observed_union(rules.truth, members.get(family_name, []))
        if declared != want:
            problems.append((family_name, '与实测表不一致：声明 %s / 实测 %s'
                             % (sorted(declared.items()), sorted(want.items()))))
    return problems


def collect(rules, j2b, pack):
    """扫全部 .bin → (统计 Counter, 违规清单, 按方块的写出账)。"""
    stats = collections.Counter()
    failures = []
    written = collections.defaultdict(lambda: [0, 0])
    keys, names, pairs, entries = set(), set(), set(), 0
    for template, text in bin_palettes(pack):
        entries += 1
        name, states = blockmap_rules.parse_state(text)
        names.add(name)
        for key, value in states.items():
            stats['values'] += 1
            keys.add(key)
            pairs.add((name, key, value))
            written[name][0] += 1
            status, detail = verdict(rules, j2b, name, key, value)
            stats[status] += 1
            if status not in ('observed', 'j2b'):
                written[name][1] += 1
                failures.append((template, text, '%s：%s' % (STATUS_TEXT[status], detail)))
    return {'stats': stats, 'failures': failures, 'written': written,
            'names': names, 'keys': keys, 'pairs': pairs, 'entries': entries}


def print_summary(result):
    stats = result['stats']
    total = max(1, stats['values'])
    unobserved = stats['values'] - stats['observed'] - stats['j2b']
    print('模板状态条目 %d | 方块名 %d | 状态键 %d | 状态值对 %d'
          % (result['entries'], len(result['names']), len(result['keys']), len(result['pairs'])))
    print('状态值 %d 个 | 实测 %d（%.2f%%）| j2b 白名单 %d（%.2f%%）| 未验证 %d（%.2f%%）'
          % (stats['values'], stats['observed'], 100.0 * stats['observed'] / total,
             stats['j2b'], 100.0 * stats['j2b'] / total, unobserved, 100.0 * unobserved / total))
    split = '、'.join('%s %d' % (STATUS_TEXT[status], stats[status])
                      for status in STATUSES if stats[status])
    print('未验证分类：%s' % (split or '无（全部有实测或 j2b 支撑）'))


def print_families(rules, result):
    print('族级实测覆盖率（族 | 方块数 | 有实测键的方块 | 实测键值 | .bin 写出键值 / 其中未实测）：')
    rows = family_report(rules, {name: tuple(v) for name, v in result['written'].items()})
    for family_name, (blocks, hit, values, count, bad) in rows.items():
        flag = '' if hit else '   ← 全族零实测（映射实际等于没有状态）'
        print('  %-18s 块 %3d | 实测块 %3d | 实测键值 %2d | 写出 %5d / 未实测 %5d%s'
              % (family_name, blocks, hit, values, count, bad, flag))


def print_checks(rules, problems):
    families = rules.families_doc['families']
    print('state_families.json 的 observed 字段：%s'
          % ('与实测表一致（%d 条族规则）' % len(families) if not problems else '%d 条不一致' % len(problems)))
    for family_name, why in problems[:20]:
        print('  [不一致] %-18s %s' % (family_name, why))


def main():
    parser = argparse.ArgumentParser(description='离线验证 Java→Bedrock 状态映射（实测口径）')
    parser.add_argument('--root', default=ROOT, help='映射表数据根（默认 mods/StructGen/data/blockmap）')
    parser.add_argument('--pack', default=PACK, help='产物目录（.bin，默认 mods/Rupina/packs/structures）')
    parser.add_argument('--verbose', action='store_true')
    parser.add_argument('--families', action='store_true')
    parser.add_argument('--check-families', action='store_true')
    args = parser.parse_args()
    if not args.root or not args.pack:
        print('找不到映射表目录或产物目录；用 --root / --pack 指定', file=sys.stderr)
        return 2
    rules = blockmap_rules.Rules(args.root)
    j2b = load_j2b(args.root)
    if j2b:
        print('j2b 白名单：%d 个方块 / %d 个键（%s）'
              % (len(j2b), sum(len(keys) for keys in j2b.values()), J2B_FILE))
    result = collect(rules, j2b, args.pack)
    print_summary(result)
    problems = check_family_fields(rules)
    if args.families:
        print_families(rules, result)
    if args.check_families or args.verbose:
        print_checks(rules, problems)
    if args.verbose:
        for template, text, detail in result['failures'][:40]:
            print('  [未实测] %-46s %s | %s' % (template, text, detail))
    if result['failures']:
        print('未实测清单（前 10）：')
        for template, text, detail in result['failures'][:10]:
            print('  %-46s %s | %s' % (template, text, detail))
    print('结论：%s' % ('全部状态值都有实测或 j2b 白名单支撑' if not result['failures']
                        else '有 %d 个状态值既没实测也不在 j2b 白名单（转换器漏过滤）' % len(result['failures'])))
    return 1 if result['failures'] or (args.check_families and problems) else 0


if __name__ == '__main__':
    sys.exit(main())

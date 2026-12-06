#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""完整性矩阵：Java 状态空间里的**每一颗方块、每一个状态键**是否都有归属。

这是 `docs/MAPPING.md` §6 的 I1/I2 验收器：

- **I1 名字完备**：1170 个 Java 方块 → 映射 / filter / connector / drop / 显式未映射（带理由）；
  任何「表里没有、也不是未映射」的方块 = 静默缺口，退出码 1。
- **I2 键完备**：74 个 Java 状态键 → 族规则 / global 映射 / global 丢弃（带 evidence）/ 旧式单方块规则；
  任何没有归属的键 = 静默缺口，退出码 1。

额外输出**风险分层**（不参与通过/失败，但必须可查）：
- `namesWithout126Evidence`：映射目标在 1.26.60 三源（world/exe/brarchive）里都没出现过 ——
  现有 408 条历史条目里可能有这种（例如只靠人工 `known` 的），单列出来供复核；
- `mappedButUnverified`：`nameMap` 的 source 是 `assumed` 的条目（本次补全后应为 0）。

用法：
    python coverage.py            # 打印 + 写 coverage.json
    python coverage.py --check    # 只比对，不写盘（幂等检查）
    python coverage.py --strict   # 把「无 1.26 证据的映射」也当失败（默认只警告）
"""
import argparse
import collections
import json
import os
import re
import sys

import paths

BLOCKMAP = 'blockmap.json'
FAMILIES = 'state_families.json'
TRUTH = 'bedrock_states.json'
BRARCHIVE = 'bedrock_brarchive.json'
SPACE = 'java_space.json'
OUT = 'coverage.json'


def load(root, name):
    path = os.path.join(root, name)
    return json.load(open(path, encoding='utf-8')) if os.path.isfile(path) else None


def exe_names():
    path = paths.server_exe()
    if not os.path.isfile(path):
        return set()
    return {match.group()[:-1].decode()
            for match in re.finditer(rb'minecraft:[a-z0-9_]{2,64}\x00', open(path, 'rb').read())}


def name_of(entry):
    return entry[0] if isinstance(entry, list) else entry


def key_dispositions(families, blockmap):
    """Java 键 → [(来源, 规则项)]。来源 ∈ family:<名> / global / legacy:<方块>。"""
    out = collections.defaultdict(list)
    for family_name, family in families['families'].items():
        for key in family.get('java', {}):
            out[key].append('family:' + family_name)
    for key, rule in (families.get('global') or {}).items():
        out[key].append('global:' + ('drop' if rule.get('drop') else 'map'))
    for block, rule in (blockmap.get('states') or {}).items():
        for key in rule.get('rename', {}):
            out[key].append('legacy:' + block)
        for key in rule.get('drop', []):
            out[key].append('legacy-drop:' + block)
        for when in rule.get('when', []):
            out[key].append('legacy-when:' + block)
    return out


def build(root):
    blockmap = load(root, BLOCKMAP)
    families = load(root, FAMILIES)
    truth = load(root, TRUTH) or {'blocks': {}}
    brarchive = load(root, BRARCHIVE) or {'blocks': {}}
    space = load(root, SPACE)
    if not blockmap or not families or not space:
        raise SystemExit('缺 blockmap.json / state_families.json / java_space.json（先跑 java_space.py）')

    universe = set(space['blocks'])
    name_map = blockmap['nameMap']
    mapped = {name: name_of(entry) for name, entry in name_map.items()}
    unmapped_reasons = blockmap.get('unmapped') or {}
    filtered = set(blockmap.get('filter') or []) | set(blockmap.get('connectors') or [])
    dropped = set(blockmap.get('drop') or [])

    world = set(truth.get('blocks') or {})
    brs = set(brarchive.get('blocks') or {})
    exe = exe_names()

    missing_names, unknown_unmapped = [], []
    by_source = collections.Counter()
    no_evidence = []
    for name in sorted(universe):
        if name in mapped:
            source = name_map[name][1] if isinstance(name_map[name], list) and len(name_map[name]) > 1 else 'legacy'
            by_source[source] += 1
            target = mapped[name]
            if target not in world and target not in brs and target not in exe:
                no_evidence.append(name)
        elif name in filtered or name in dropped:
            by_source['structural'] += 1
        elif name in unmapped_reasons:
            by_source['unmapped'] += 1
        else:
            missing_names.append(name)
    for name in sorted(set(unmapped_reasons) - universe):
        unknown_unmapped.append(name)

    dispositions = key_dispositions(families, blockmap)
    java_keys = set(space['keyBlocks'])
    missing_keys = sorted(java_keys - set(dispositions))
    key_rows = {}
    for key in sorted(java_keys):
        rules = dispositions.get(key, [])
        kinds = set(rule.split(':')[0] for rule in rules)
        key_rows[key] = {
            'values': sorted({value for name in space['keyBlocks'][key]
                              for value in (space['blocks'][name]['keys'].get(key) or [])}),
            'blocks': len(space['keyBlocks'][key]),
            'dispositions': sorted(rules),
            'kind': ('family' if 'family' in kinds else
                     'global-map' if 'global:map' in rules else
                     'global-drop' if 'global:drop' in rules else
                     'legacy' if kinds else 'missing'),
        }

    stats = {
        'javaBlocks': len(universe),
        'mapped': len(universe) - len(missing_names) - len(
            [n for n in universe if n in filtered or n in dropped or n in unmapped_reasons]),
        'bySource': dict(sorted(by_source.items())),
        'unmapped': len([n for n in universe if n in unmapped_reasons]),
        'structural': len([n for n in universe if n in filtered or n in dropped]),
        'missingNames': len(missing_names),
        'javaKeys': len(java_keys),
        'keysByKind': dict(collections.Counter(row['kind'] for row in key_rows.values())),
        'missingKeys': len(missing_keys),
        'namesWithout126Evidence': len(no_evidence),
        'unmappedTargetsInUniverse': len([n for n in universe if n in unmapped_reasons and n in mapped]),
    }
    # I5 单源：产物目录里不许再有映射 JSON（它们已经搬走了，留着就是两份真相）。
    pack = paths.pack_root()
    stray = []
    if pack:
        stray = [name for name in (BLOCKMAP, FAMILIES, TRUTH, 'j2b_states.json')
                 if os.path.isfile(os.path.join(pack, name))]
    return {
        'version': 1,
        'note': 'Java→Bedrock 映射表完整性矩阵（tools/blockmap/coverage.py 生成；判定见 docs/MAPPING.md §6）',
        'sources': {'java': 'java_space.json', 'bedrock': 'bedrock_states.json',
                    'brarchive': 'bedrock_brarchive.json', 'exe': os.path.basename(paths.server_exe())},
        'stats': stats,
        'strayPackFiles': stray,
        'missingNames': missing_names,
        'missingKeys': missing_keys,
        'unknownUnmapped': unknown_unmapped,
        'namesWithout126Evidence': no_evidence,
        'keys': key_rows,
        'pass': not missing_names and not missing_keys and not unknown_unmapped and not stray,
    }


def main():
    parser = argparse.ArgumentParser(description='映射表完整性矩阵')
    parser.add_argument('--root', default=paths.require_blockmap_root())
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--strict', action='store_true', help='无 1.26 证据的映射也算失败')
    args = parser.parse_args()
    doc = build(args.root)
    stats = doc['stats']
    print('Java 方块 %d | 已映射 %d %s | 未映射 %d | 结构性 %d | 缺口 %d'
          % (stats['javaBlocks'], stats['mapped'], stats['bySource'], stats['unmapped'],
             stats['structural'], stats['missingNames']))
    print('Java 状态键 %d | 归属 %s | 缺口 %d'
          % (stats['javaKeys'], stats['keysByKind'], stats['missingKeys']))
    print('风险：映射目标无 1.26.60 证据 %d 个' % stats['namesWithout126Evidence'])
    if doc['strayPackFiles']:
        print('I5 失败：产物目录里还有映射 JSON 副本 %s' % doc['strayPackFiles'])
    for name in doc['namesWithout126Evidence'][:15]:
        print('  [无证据] %s' % name)
    for name in doc['missingNames'][:15]:
        print('  [缺名字] %s' % name)
    for key in doc['missingKeys']:
        print('  [缺键] %s' % key)
    text = json.dumps(doc, ensure_ascii=False, indent=1) + '\n'
    if args.check:
        path = os.path.join(args.root, OUT)
        if not os.path.isfile(path) or open(path, encoding='utf-8').read() != text:
            print('coverage.json 与当前表不一致（重新生成）', file=sys.stderr)
            return 1
        print('coverage.json 一致（幂等）')
    else:
        open(os.path.join(args.root, OUT), 'w', encoding='utf-8', newline='\n').write(text)
        print('已写出 %s' % os.path.join(args.root, OUT))
    failed = not doc['pass'] or (args.strict and doc['namesWithout126Evidence'])
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())

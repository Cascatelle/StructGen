#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 Tessera/Chunker 表里 1.26.60 仍可用的名字与状态补进 StructGen 映射表。

默认只打印候选；`--write` 才改 `blockmap.json` 并写 `chunker_states.json`。
`--check` 核对现有结果是否与当前 Chunker 表一致（幂等检查）。

只新增、不改旧条目：
  - 名字：只在 `nameMap` / filter / drop / connectors / unmapped 都没有时追加，且目标
    必须在 BDS 1.26.60 的 world / brarchive / exe 至少一处出现；
  - 状态：只收“现有族规则也会产出的同一个键值”，并写进 `chunker_states.json`
    白名单；Chunker 表里 1.26.20 的旧状态键不会被强行塞进来。

用法：
    python chunker_import.py --source <GeneratedChunkerMappings.inc> --write
    python chunker_import.py --source <GeneratedChunkerMappings.inc> --check
"""
import argparse
import collections
import json
import os
import re
import sys

import chunker_adapter
import paths

BLOCKMAP = 'blockmap.json'
TRUTH = 'bedrock_states.json'
BRARCHIVE = 'bedrock_brarchive.json'
OUT = 'chunker_states.json'
SOURCE_LINE = ('chunker: third_party/chunker/GeneratedChunkerMappings.inc（取自 Tessera 的 Chunker 表，MIT，'
               '目标 Bedrock 1.26.20；'
               '仅作 1.26.60 名字/状态证据，详见 tools/blockmap/chunker_import.py）')


def load(root, name):
    path = os.path.join(root, name)
    return json.load(open(path, encoding='utf-8')) if os.path.isfile(path) else None


def exe_names():
    path = paths.server_exe()
    if not os.path.isfile(path):
        return set()
    return {match.group()[:-1].decode()
            for match in re.finditer(rb'minecraft:[a-z0-9_]{2,64}\x00', open(path, 'rb').read())}


def choose_target(java_name, targets):
    """Java 名 → 名字表要用的 Bedrock 基本名（半砖不选 double 名）。"""
    short = chunker_adapter.normalize_name(java_name)
    for target in targets:
        if target.endswith('_double_slab'):
            continue
        if chunker_adapter.normalize_name(target) == short:
            return target
    if short.startswith('potted_') and 'minecraft:flower_pot' in targets:
        return 'minecraft:flower_pot'
    candidates = sorted(target for target in targets if not target.endswith('_double_slab'))
    return candidates[0] if candidates else None


def raw_states(rules, name, props):
    """按 Rules 当前规则得到“实测门之前”的状态（与 blockmap_rules 的族/全局规则同源）。"""
    out, dropped = {}, []
    _, family = rules.family_of(name)
    if family is not None:
        rules._map_family(family, props, out, dropped)
    elif name in rules.legacy:
        rules._map_legacy(rules.legacy[name], props, out, dropped)
    else:
        for key, value in props.items():
            rules._apply_global(key, value, out, dropped)
    return out


def name_additions(table, rules, blockmap, evidence):
    skip = set(blockmap.get('filter') or []) | set(blockmap.get('drop') or []) | \
        set(blockmap.get('connectors') or []) | set(blockmap.get('unmapped') or {}) | set(rules.names)
    additions = {}
    for java_name in table.java_names():
        if java_name in skip:
            continue
        target = choose_target(java_name, table.targets(java_name))
        if target and target in evidence:
            additions[java_name] = [target, 'chunker']
    return additions


def imported_names(table, blockmap):
    """已经以 chunker 来源写进 nameMap 的 Java 名（用于幂等检查/重新生成白名单）。"""
    names = set()
    for name in table.java_names():
        entry = blockmap.get('nameMap', {}).get(name)
        if isinstance(entry, list) and len(entry) > 1 and entry[1] == 'chunker':
            names.add(name)
    return names


def evidence_pairs(table, rules, names):
    """(Bedrock 名, 键, 值) → 现有规则也能产出的 Chunker 确认值。"""
    allow = collections.defaultdict(lambda: collections.defaultdict(set))
    rows = table.rows_for(names)
    for (java_name, props), (_version, bedrock_name, bedrock_states) in rows.items():
        target = chunker_adapter.normalize_name(bedrock_name)
        mapped = chunker_adapter.normalize_name(rules.names.get(java_name, ''))
        if target != mapped or target.endswith('_double_slab'):
            continue
        if props:
            state_text = java_name + '[' + props + ']'
        else:
            state_text = java_name
        parsed_name, parsed_states = parse_state(state_text)
        if parsed_states.get('type') == 'double':
            continue
        out = raw_states(rules, parsed_name, parsed_states)
        chunker_states = chunker_adapter.parse_states(bedrock_states)
        model = rules.observed_map(bedrock_name)
        for key, value in out.items():
            if chunker_states.get(key) != chunker_adapter.normalize_value(value):
                continue
            observed = (model or {}).get(key) or ()
            if value in observed:
                continue
            allow[bedrock_name][key].add(value)
    return allow


def parse_state(text):
    if '[' not in text:
        return text, {}
    name, rest = text.split('[', 1)
    if not rest.endswith(']'):
        raise ValueError('状态串不闭合：%s' % text)
    states = {}
    for pair in rest[:-1].split(','):
        key, sep, value = pair.partition('=')
        if sep:
            states[key] = value
    return name, states


def document(table, allow):
    return {
        'version': 1,
        'note': 'Chunker/1.26.20 表对 StructGen 现有族规则产出的键值做的第二证据白名单；'
                '只放行与现有转换结果逐键值相同的项，由 tools/blockmap/chunker_import.py 生成，不要手改。',
        'source': {'table': 'Tessera third_party/chunker/GeneratedChunkerMappings.inc',
                   'commit': table.meta.get('commit', ''), 'bedrock': table.meta.get('bedrock', '')},
        'blocks': {name: {key: sorted(values) for key, values in sorted(keys.items())}
                   for name, keys in sorted(allow.items())},
    }


def write_blockmap(root, blockmap, additions):
    names = blockmap.setdefault('nameMap', {})
    for name in sorted(additions):
        names[name] = additions[name]
    sources = blockmap.setdefault('sources', [])
    if SOURCE_LINE not in sources:
        sources.append(SOURCE_LINE)
    text = json.dumps(blockmap, ensure_ascii=False, indent=2) + '\n'
    open(os.path.join(root, BLOCKMAP), 'w', encoding='utf-8', newline='\n').write(text)


def main():
    parser = argparse.ArgumentParser(description='接入 Tessera/Chunker 映射表（只新增）')
    parser.add_argument('--source', default='',
                        help='GeneratedChunkerMappings.inc 或同格式 TSV（默认 third_party/chunker 或 STRUCTGEN_CHUNKER）')
    parser.add_argument('--root', default=paths.require_blockmap_root())
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if not args.source:
        args.source = chunker_adapter.default_source()
    if not args.source or not os.path.isfile(args.source):
        print('找不到 Chunker 表：用 --source 或环境变量 STRUCTGEN_CHUNKER 指定', file=sys.stderr)
        return 2

    table = chunker_adapter.ChunkerTable(args.source)
    blockmap = load(args.root, BLOCKMAP)
    truth = load(args.root, TRUTH) or {'blocks': {}}
    brarchive = load(args.root, BRARCHIVE) or {'blocks': {}}
    if not blockmap:
        print('缺 blockmap.json', file=sys.stderr)
        return 2
    evidence = set(truth.get('blocks') or {}) | set(brarchive.get('blocks') or {}) | exe_names()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from blockmap_rules import Rules

    rules = Rules(args.root)
    rules.mode = 'observed'
    rules.adapter = None
    additions = name_additions(table, rules, blockmap, evidence)
    rules.names.update({name: target for name, (target, _source) in additions.items()})
    allow_names = set(additions) | imported_names(table, blockmap)
    allow = evidence_pairs(table, rules, allow_names)
    expected = document(table, allow)
    current_text = open(os.path.join(args.root, OUT), encoding='utf-8').read() \
        if os.path.isfile(os.path.join(args.root, OUT)) else ''
    expected_text = json.dumps(expected, ensure_ascii=False, indent=1) + '\n'

    print('新增名字 %d 条；状态白名单 %d 个方块 / %d 个键值'
          % (len(additions), len(allow), sum(len(values) for keys in allow.values()
                                             for values in keys.values())))
    for name, (target, _source) in sorted(additions.items())[:12]:
        print('  + %-42s → %s' % (name, target))
    if len(additions) > 12:
        print('  ... 还有 %d 条' % (len(additions) - 12))

    if args.check:
        bad_names = [name for name, entry in additions.items()
                     if blockmap.get('nameMap', {}).get(name) != entry]
        if additions or bad_names or current_text != expected_text:
            print('Chunker 接入结果与生成结果不一致：缺/异名字 %d 条，白名单文件%s'
                  % (len(additions) + len(bad_names),
                     '一致' if current_text == expected_text else '不一致'),
                  file=sys.stderr)
            return 1
        print('Chunker 接入结果一致（幂等）')
        return 0
    if not args.write:
        print('（--write 才写盘）')
        return 0
    write_blockmap(args.root, blockmap, additions)
    open(os.path.join(args.root, OUT), 'w', encoding='utf-8', newline='\n').write(expected_text)
    print('已写回 %s 与 %s' % (os.path.join(args.root, BLOCKMAP), os.path.join(args.root, OUT)))
    return 0


if __name__ == '__main__':
    sys.exit(main())

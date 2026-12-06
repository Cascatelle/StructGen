#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补齐 `nameMap`：Java 状态空间里的**每一颗方块**都要有名字归属（映射或带理由的未映射）。

## 为什么需要生成器

`blockmap.json` 的 `nameMap` 是人工知识（408 条，覆盖转换器实际遇到的方块）。要让「补全」可验收，
必须回答另外 762 颗 Java 方块叫什么。逐条手写既慢又不可复核，所以用**证据分层**自动填，
生成器只允许「追加缺失项」，绝不改已有条目（已有 408 条是历史验证过的，改它属于另一个决策）。

## 证据分层（优先级从高到低）

1. **world**  —— BDS 自己写进世界库的方块名（`bedrock_states.json`）；
2. **brarchive** —— 官方 1.26.50 `blocks.brarchive` 的 identifier；
3. **exe** —— `bedrock_server_mod.exe` 的 `minecraft:*` 串表（**只证明存在，不能证明不存在**：
   连 `minecraft:stone` / `minecraft:torch` 都不在串表里，所以「不在串表」不构成反证）；
4. **j2b** —— McSTools 表的 1.20 名字（只在目标名另有 1.26.60 证据时才采用，且仅当同名证据没有命中）；
5. **known** —— 人工改名表（本文件 `RENAMES`，每条一句理由）；
6. **assumed** —— 以上都没有：按「Bedrock 1.26 已把方块名扁平化到 Java 名」的默认假设自映射。
   它**不是**证据，`coverage.json` 把它单列一类，不许当成已验证。

## 不改的东西

- 已有 `nameMap` 条目（哪怕它与新证据不一致：那是历史决策，改它要单独拍板）；
- `filter` / `connectors` / `drop`（结构性分类，不是名字）；
- `states`（单方块老规则，属于状态域，不属于名字域）。

用法：
    python complete_names.py --write     # 追加缺失项 + 写回 unmapped 理由
    python complete_names.py             # 只打印统计
    python complete_names.py --check     # 核对现有 blockmap.json 是否已「补全」（幂等检查）
"""
import argparse
import collections
import json
import os
import re
import sys

import paths

JAVA_SPACE = 'java_space.json'
BLOCKMAP = 'blockmap.json'
TRUTH = 'bedrock_states.json'
BRARCHIVE = 'bedrock_brarchive.json'

# 人工改名表：Java 名 → Bedrock 名。每条都写理由；来源是 j2b（1.20 词表）+ 1.26.60 串表/brarchive 的交叉验证。
RENAMES = {
    'minecraft:beetroots': ('minecraft:beetroot', 'Bedrock 作物名无复数（j2b + exe beetroot）'),
    'minecraft:big_dripleaf_stem': ('minecraft:big_dripleaf', 'Bedrock 单方块 + tilt 状态（j2b）'),
    'minecraft:cave_vines_plant': ('minecraft:cave_vines', 'Bedrock 单方块（j2b 两候选都指向 cave_vines 族）'),
    'minecraft:kelp_plant': ('minecraft:kelp', 'Bedrock 单方块 kelp'),
    'minecraft:tall_seagrass': ('minecraft:seagrass', 'Bedrock 单方块 seagrass（高海草是状态）'),
    'minecraft:twisting_vines_plant': ('minecraft:twisting_vines', 'Bedrock 单方块'),
    'minecraft:weeping_vines_plant': ('minecraft:weeping_vines', 'Bedrock 单方块'),
    'minecraft:end_stone_brick_stairs': ('minecraft:end_brick_stairs', 'exe 命中 end_brick_stairs'),
    'minecraft:flowering_azalea_leaves': ('minecraft:azalea_leaves_flowered', 'exe 命中 azalea_leaves_flowered'),
    'minecraft:frogspawn': ('minecraft:frog_spawn', 'exe 命中 frog_spawn'),
    'minecraft:jack_o_lantern': ('minecraft:lit_pumpkin', 'exe 命中 lit_pumpkin；Bedrock 旧名'),
    'minecraft:light': ('minecraft:light_block', 'exe 命中 light_block（光源方块）'),
    'minecraft:moving_piston': ('minecraft:moving_block', 'exe 命中 moving_block（技术方块）'),
    'minecraft:nether_bricks': ('minecraft:nether_brick', 'exe 命中 nether_brick（单数）'),
    'minecraft:nether_portal': ('minecraft:portal', 'exe 命中 portal'),
    'minecraft:nether_quartz_ore': ('minecraft:quartz_ore', 'exe 命中 quartz_ore'),
    'minecraft:powered_rail': ('minecraft:golden_rail', 'exe 命中 golden_rail；Bedrock 旧名'),
    'minecraft:prismarine_brick_stairs': ('minecraft:prismarine_bricks_stairs', 'exe 命中复数形式'),
    'minecraft:red_nether_bricks': ('minecraft:red_nether_brick', 'exe 命中 red_nether_brick'),
    'minecraft:rooted_dirt': ('minecraft:dirt_with_roots', 'exe 命中 dirt_with_roots'),
    'minecraft:slime_block': ('minecraft:slime', 'exe 命中 slime；Bedrock 旧名'),
    'minecraft:small_dripleaf': ('minecraft:small_dripleaf_block', 'exe 命中 small_dripleaf_block'),
    'minecraft:item_frame': ('minecraft:frame', 'exe 命中 frame；Bedrock 旧名'),
    'minecraft:glow_item_frame': ('minecraft:glow_frame', 'exe 命中 glow_frame'),
    'minecraft:copper_wall_torch': ('minecraft:copper_torch', 'exe 命中 copper_torch；墙挂是状态'),
    'minecraft:soul_wall_torch': ('minecraft:soul_torch', 'exe 命中 soul_torch；墙挂是状态'),
    'minecraft:pale_oak_wall_hanging_sign': ('minecraft:pale_oak_hanging_sign',
                                             '1.21.4 方块，按其它木种 wall_hanging_sign 的同一规则'),
    # 以下三条 j2b 自映射候选因「目标不在 1.26.60 三源」被拒，这里按扁平化后的 Java 名自映射：
    'minecraft:tuff': ('minecraft:tuff', '1.21 方块；串表缺失属部分性（连 stone/torch 都不在表里）'),
    'minecraft:sculk': ('minecraft:sculk', '1.19 方块；串表缺失属部分性'),
    'minecraft:cocoa': ('minecraft:cocoa', 'Bedrock 一直是 cocoa；串表缺失属部分性'),
    'minecraft:bush': ('minecraft:bush', '1.21.5 方块；串表缺失属部分性'),
}

# 结构性未映射：Bedrock 1.26.60 没有对应方块，写进 blockmap.json 的 `unmapped`（覆盖报告据此豁免）。
UNMAPPED = {
    'minecraft:test_block': '开发用测试方块（1.21.5+ 实验内容），BDS 1.26.60 三源均无对应',
    'minecraft:test_instance_block': '开发用测试方块实例，BDS 1.26.60 三源均无对应',
}

DROP = {'minecraft:void_air': '技术性空气；与 cave_air 同处理（不写）'}

PATTERN_NOTE = {
    'potted_': '花盆内容物；Bedrock 只有 flower_pot 一个方块（内容不表达）',
    '_wall_hanging_sign': '墙挂式告示牌；Bedrock 用同一挂签方块 + 朝向状态',
    '_wall_banner': '墙旗；Bedrock 只有 wall_banner + 颜色',
    '_banner': '立旗；Bedrock 只有 standing_banner + 颜色',
    '_wall_head': '墙头；Bedrock 扁平化为 <mob>_head',
    '_wall_skull': '墙骷髅；Bedrock 扁平化为 <mob>_skull',
}


def load(directory, name):
    path = os.path.join(directory, name)
    return json.load(open(path, encoding='utf-8')) if os.path.isfile(path) else None


def exe_names():
    path = paths.server_exe()
    if not os.path.isfile(path):
        return set()
    return {match.group()[:-1].decode()
            for match in re.finditer(rb'minecraft:[a-z0-9_]{2,64}\x00', open(path, 'rb').read())}


def j2b_names():
    """Java 名 → 该 Java 名在 1.20 表里出现过的 Bedrock 名集合（只当改名提示）。"""
    table = paths.j2b_table()
    if not table or not os.path.isfile(table):
        return {}
    doc = json.load(open(table, encoding='utf-8'))
    out = collections.defaultdict(set)
    for java_state, bedrock_state in doc.items():
        out[java_state.split('[', 1)[0]].add(bedrock_state.split('[', 1)[0])
    return out


def pattern_target(java_name):
    """名字模式规则（返回 (Bedrock 名, 理由) 或 None）。顺序固定：先长后缀，再前缀。"""
    short = java_name.split(':', 1)[1]
    if short.startswith('potted_'):
        return 'minecraft:flower_pot', PATTERN_NOTE['potted_']
    for suffix, note in (('_wall_hanging_sign', PATTERN_NOTE['_wall_hanging_sign']),
                         ('_wall_banner', PATTERN_NOTE['_wall_banner']),
                         ('_wall_head', PATTERN_NOTE['_wall_head']),
                         ('_wall_skull', PATTERN_NOTE['_wall_skull']),
                         ('_banner', PATTERN_NOTE['_banner'])):
        if short.endswith(suffix):
            stem = short[:-len(suffix)]
            if suffix == '_wall_banner':
                return 'minecraft:wall_banner', note
            if suffix == '_banner':
                return 'minecraft:standing_banner', note
            if suffix == '_wall_hanging_sign':
                return 'minecraft:' + stem + '_hanging_sign', note
            if suffix == '_wall_head':
                return 'minecraft:' + stem + '_head', note
            return 'minecraft:' + stem + '_skull', note
    return None


def decide(name, name_map, world, brarchive, exe, j2b):
    """返回 (kind, bedrock|None, source, why)。kind ∈ keep/existing/rename/self/unmapped/drop/structural。"""
    if name in name_map:
        return 'existing', name_map[name][0] if isinstance(name_map[name], list) else name_map[name], '', ''
    if name in UNMAPPED:
        return 'unmapped', None, '', UNMAPPED[name]
    if name in DROP:
        return 'drop', None, '', DROP[name]
    if name in RENAMES:
        target, why = RENAMES[name]
        return 'rename', target, 'known', why
    pattern = pattern_target(name)
    if pattern:
        target, why = pattern
        source = 'known'
        if target in world:
            source = 'world'
        elif target in brarchive:
            source = 'brarchive'
        elif target in exe:
            source = 'exe'
        return 'rename', target, source, why
    # 同名优先：1.26.60 已把绝大多数方块扁平化成 Java 名，同名命中（world > brarchive > exe）
    # 比 j2b 的 1.20 旧名更可信。j2b 只在「同名三源都没有」时才当改名提示。
    if name in world:
        return 'self', name, 'world', ''
    if name in brarchive:
        return 'self', name, 'brarchive', ''
    if name in exe:
        return 'self', name, 'exe', ''
    # 走到这里说明「同名三源都没有」；此时 j2b 的 1.20 名 + 1.26.60 三源里存在 = 可用改名提示。
    candidates = [candidate for candidate in j2b.get(name, ())
                  if candidate != name and (candidate in world or candidate in brarchive or candidate in exe)]
    if candidates:
        target = sorted(candidates)[0]
        return 'rename', target, 'j2b', 'j2b 表给出的 1.20 名，且目标在 1.26.60 三源里存在'
    return 'self', name, 'assumed', '无 1.26.60 证据，按扁平化默认假设自映射'


def build(directory, name_map, blocks, world, brarchive, exe, j2b):
    additions, unmapped, drops, stats = {}, {}, {}, collections.Counter()
    for name in sorted(blocks):
        kind, target, source, why = decide(name, name_map, world, brarchive, exe, j2b)
        stats[kind] += 1
        if kind in ('existing', 'structural'):
            continue
        if kind == 'unmapped':
            unmapped[name] = why
        elif kind == 'drop':
            drops[name] = why
        else:
            additions[name] = [target, source]
    return additions, unmapped, drops, stats


def main():
    parser = argparse.ArgumentParser(description='补齐 nameMap（证据分层，只追加）')
    parser.add_argument('--root', default=paths.require_blockmap_root())
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()

    blockmap = load(args.root, BLOCKMAP)
    space = load(args.root, JAVA_SPACE)
    truth = load(args.root, TRUTH) or {'blocks': {}}
    brarchive = load(args.root, BRARCHIVE) or {'blocks': {}}
    if not blockmap or not space:
        print('缺 blockmap.json 或 java_space.json（先跑 java_space.py）', file=sys.stderr)
        return 2

    name_map = blockmap['nameMap']
    world = set(truth.get('blocks') or {})
    brs = set(brarchive.get('blocks') or {})
    exe = exe_names()
    j2b = j2b_names()
    additions, unmapped, drops, stats = build(args.root, name_map, space['blocks'], world, brs, exe, j2b)

    print('Java 方块 %d | 已有 %d | 改名 %d | 自映射 %d | 未映射 %d | 丢弃 %d'
          % (len(space['blocks']), stats['existing'], stats['rename'], stats['self'],
             stats['unmapped'], stats['drop']))
    sources = collections.Counter(value[1] for value in additions.values())
    print('新增 %d 条来源分布：%s' % (len(additions), dict(sorted(sources.items()))))
    for name, reason in UNMAPPED.items():
        if name not in unmapped:
            print('  [提示] %s 已在 nameMap 或不在 Java 状态空间' % name)

    if args.check:
        missing = [name for name in additions if name not in name_map]
        if missing or set(blockmap.get('unmapped') or {}) != set(unmapped):
            print('blockmap.json 未补全：缺 %d 条名字 / unmapped 不一致' % len(missing), file=sys.stderr)
            return 1
        print('blockmap.json 已补全（幂等）')
        return 0

    if not args.write:
        for name, (target, source) in list(additions.items())[:15]:
            print('  + %-48s → %-40s [%s]' % (name, target, source))
        print('（--write 才写盘）')
        return 0

    for name in sorted(additions):
        name_map[name] = additions[name]
    blockmap['unmapped'] = dict(sorted(unmapped.items()))
    if drops:
        for name in drops:
            if name not in blockmap['drop']:
                blockmap['drop'].append(name)
        blockmap['drop'] = sorted(set(blockmap['drop']))
    blockmap['nameCoverage'] = {
        'javaBlocks': len(space['blocks']),
        'mapped': len(space['blocks']) - len(unmapped) - len(drops),
        'unmapped': len(unmapped),
        'dropped': len(drops),
        'bySource': dict(sorted(collections.Counter(
            (name_map.get(name)[1] if isinstance(name_map.get(name), list) else 'legacy')
            for name in space['blocks'] if name in name_map).items())),
    }
    text = json.dumps(blockmap, ensure_ascii=False, indent=2) + '\n'
    open(os.path.join(args.root, BLOCKMAP), 'w', encoding='utf-8', newline='\n').write(text)
    print('已写回 %s（新增 %d 条）' % (os.path.join(args.root, BLOCKMAP), len(additions)))
    return 0


if __name__ == '__main__':
    sys.exit(main())

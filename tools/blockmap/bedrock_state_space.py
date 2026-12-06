#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Bedrock 1.26.60 的"真实状态空间"（`packs/structures/bedrock_states.json`）。

三方证据合成，谁都不可单独冒充真相：
  ① **world**：BDS 自己写进世界库的 subchunk 调色板（`tools/world_palette.py` 产出）—— 规范状态的地面真值；
  ② **exe**：`bedrock_server_mod.exe` 的 NUL 结尾字符串表 —— 名字与枚举 token 的存在性；
  ③ **family**：`packs/structures/state_families.json` —— 按方块族复用 ① 实测到的键集合（同族多成员逐一核对）。

模板库（`.testserver/behavior_packs/vanilla*/structures`）是 **Java 状态词表**，只用于名字存在性，不能当 Bedrock 状态。

用法：
    python tools/world_palette.py --db ../../worlds/RupinaTec/db --out .tmp/world-states.json
    python tools/bedrock_state_space.py --world .tmp/world-states.json
"""
import argparse
import glob
import json
import os
import re
import struct
import sys

import paths

EXE_DEFAULT = paths.server_exe()
ROOT = paths.blockmap_root() or ''
FAMILIES = os.path.join(ROOT, 'state_families.json')
OUT = os.path.join(ROOT, 'bedrock_states.json')
TEMPLATE_ROOT = paths.template_root()
PACK_ROOT = paths.pack_root() or ''
NAME_RE = re.compile(rb'minecraft:[a-z0-9_]{2,64}\x00')


def exe_names(path):
    """NUL 结尾的 `minecraft:*` 串表 → 名字集合（只证明"存在这个串"）。"""
    if not os.path.isfile(path):
        print('警告：找不到 %s，名字证据只剩 world/template' % path)
        return set()
    data = open(path, 'rb').read()
    return {m.group()[:-1].decode() for m in NAME_RE.finditer(data)}


def template_names(root):
    """官方模板调色板里的 Java 方块名（名字证据；状态词表不作数）。"""
    if not os.path.isdir(root):
        return set()
    # nbt_reader 留在 Rupina/tools（解析器属产物转换器）；这里显式加它的目录。
    sys.path.insert(0, os.path.join(paths.mods_root(), 'Rupina', 'tools'))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from nbt_reader import parse_document, NbtError
    names = set()
    for path in glob.glob(os.path.join(root, '**', 'structures', '**', '*.nbt'), recursive=True):
        try:
            doc, _enc = parse_document(open(path, 'rb').read())
        except (NbtError, struct.error, ValueError):
            continue
        palette = doc.get('palettes') or ([doc['palette']] if 'palette' in doc else [])
        for entry in palette[0] if palette else []:
            if isinstance(entry, dict) and isinstance(entry.get('Name'), str):
                names.add(entry['Name'])
    return names


def bin_names(root=None):
    """转换产物的调色板方块名 —— 状态空间至少要覆盖这些（映射目标）。"""
    names = set()
    for path in glob.glob(os.path.join(root or PACK_ROOT, '*.bin')):
        data = open(path, 'rb').read()
        if data[:4] != b'RUPT':
            continue
        version, _flags = struct.unpack('<HH', data[4:8])
        count = struct.unpack('<I', data[20:24])[0]
        pos = 36 if version >= 2 else 32
        for _ in range(count):
            size = struct.unpack('<H', data[pos:pos + 2])[0]
            pos += 2
            names.add(data[pos:pos + size].decode('utf-8', 'replace').split('[')[0])
            pos += size
    return names


def match_family(families, name):
    """按名字后缀/精确名匹配族；返回 (族名, 定义)。"""
    short = name.split(':', 1)[-1]
    for family_name, family in families.items():
        for pattern in family.get('match', []):
            if pattern.startswith('*') and short.endswith(pattern[1:]):
                return family_name, family
            if pattern.endswith('*') and short.startswith(pattern[:-1]):
                return family_name, family
            if short == pattern:
                return family_name, family
    return None, None


def family_schema(family):
    schema = {}
    for key, spec in family.get('schema', {}).items():
        item = {'type': spec.get('type', 'string'), 'domain': list(spec.get('domain', [])),
                'closed': True}
        item['source'] = 'family:' + family['evidence'].split('：')[0]
        schema[key] = item
    return schema


def merge_world_schema(world_states, family):
    """world 实测 + 族 schema：world 优先；族里多出来的键保留（同族证据）。"""
    out = {}
    for key, spec in family_schema(family).items():
        out[key] = spec
    for key, values in world_states.items():
        item = out.get(key)
        if item is None:
            item = out.setdefault(key, {'type': 'bool' if set(values) <= {'0', '1'} else 'string',
                                        'domain': [], 'closed': False})
        merged = sorted(set(item.get('domain', [])) | set(values))
        item['domain'] = merged
        item['source'] = 'world'
        item['observed'] = sorted(values)
    return out


def main():
    parser = argparse.ArgumentParser(description='Bedrock 真实状态空间')
    parser.add_argument('--world', default=os.path.join(paths.workspace_root(), 'worlds', 'RupinaTec', 'bds_states.json'),
                        help='tools/world_palette.py 的产出（BDS 写库实测）')
    parser.add_argument('--exe', default=EXE_DEFAULT)
    parser.add_argument('--templates', default=TEMPLATE_ROOT)
    parser.add_argument('--out', default=OUT)
    parser.add_argument('--quiet', action='store_true')
    args = parser.parse_args()

    families_doc = json.load(open(FAMILIES, encoding='utf-8'))
    families = families_doc['families']
    world = {}
    if os.path.isfile(args.world):
        world = json.load(open(args.world, encoding='utf-8'))
    names_exe = exe_names(args.exe)
    names_tpl = template_names(args.templates)
    names_bin = bin_names()

    blocks = {}
    for name, states in world.items():
        _fam_name, family = match_family(families, name)
        schema = merge_world_schema(states, family) if family else {
            key: {'type': 'bool' if set(vals) <= {'0', '1'} else 'string',
                  'domain': sorted(vals), 'source': 'world', 'observed': sorted(vals)}
            for key, vals in states.items()}
        blocks[name] = {'states': schema, 'nameSource': 'world', 'family': _fam_name}

    # 族扩展：把 world 实测到的同族键集合推广到同族所有名字（exe/template/bin 中出现过的）
    universe = names_bin | (names_exe & (names_tpl | names_bin)) | set(world)
    for name in sorted(universe):
        if name in blocks:
            continue
        family_name, family = match_family(families, name)
        if family:
            blocks[name] = {'states': family_schema(family), 'nameSource':
                            'world' if name in world else ('exe' if name in names_exe else 'template'),
                            'family': family_name}
        elif name in names_exe or name in world or name in names_bin:
            blocks[name] = {'states': {}, 'nameSource': 'exe' if name in names_exe else 'bin',
                            'family': None}

    keys = {key for block in blocks.values() for key in block['states']}
    with_schema = sum(1 for block in blocks.values() if block['states'])
    covered_bin = sum(1 for name in names_bin if name in blocks)
    schema_bin = sum(1 for name in names_bin if name in blocks and blocks[name]['states'])
    doc = {
        'version': 1,
        'note': families_doc['note'],
        'sources': dict(families_doc['sources'], exe=args.exe.replace('\\', '/')),
        'stats': {
            'blockNames': len(blocks), 'withStates': with_schema, 'stateKeys': len(keys),
            'worldObserved': len(world), 'exeNames': len(names_exe), 'templateNames': len(names_tpl),
            'binNames': len(names_bin), 'binCovered': covered_bin, 'binWithSchema': schema_bin,
        },
        'families': {name: {'match': fam.get('match', []), 'schema': family_schema(fam),
                            'evidence': fam.get('evidence', ''), 'java': fam.get('java', {})}
                     for name, fam in families.items()},
        'blocks': dict(sorted(blocks.items())),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1, sort_keys=False)
        fh.write('\n')
    if not args.quiet:
        print('方块名 %d（有状态 %d）| 状态键 %d | world 实测 %d | exe 名字 %d | 模板名字 %d'
              % (len(blocks), with_schema, len(keys), len(world), len(names_exe), len(names_tpl)))
        print('.bin 名字 %d：状态空间覆盖 %d，其中有状态模型 %d（%.1f%%）'
              % (len(names_bin), covered_bin, schema_bin, 100.0 * schema_bin / max(1, len(names_bin))))
        print('写出', args.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())

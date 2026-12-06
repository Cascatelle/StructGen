#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""解 Bedrock 行为包的 `__brarchive/blocks.brarchive`（官方方块定义归档）。

## 格式（逆向所得，只读）

```
[0..4)    magic  7d 27 25 b1
[4..8)    未知（0x267052a0 等，与文件长度无关）
[8..12)   u32 条目数 count
[12..16)  u32 版本（1）
[16 .. 16+count*256)  固定 256 字节名字表：u8 nameLen | name | 填充 … | 末尾 u32 正文长度
[16+count*256 .. EOF) 依次为各条目正文（UTF-8 JSON），长度来自名字表末尾的 u32
```

判据：`sum(正文长度) == 文件长度 - 名字表长度`，且每个正文都能 `json.loads`（否则视为格式漂移，直接报错）。

## 能证明什么、不能证明什么

- **能**：方块 identifier 存在、`block_id`、`block_archetype`（半砖 ↔ 双半砖配对、楼梯的 base_block）。
- **不能**：状态键与值域 —— 1.26.50 的 brarchive 不列 traits/states，只有 archetype 关系。
  所以它只进「名字证据 + 双半砖配对证据」，**不**能当 `observed`。

产物：`data/blockmap/bedrock_brarchive.json`（默认取工作区里最新的 `vanilla_*/__brarchive/blocks.brarchive`）。

用法：
    python brarchive.py                       # 自动找工作区里的 brarchive
    python brarchive.py --path <blocks.brarchive>
    python brarchive.py --check               # 只核对现有产物是否与归档一致
"""
import argparse
import glob
import json
import os
import struct
import sys

import paths

OUT_NAME = 'bedrock_brarchive.json'
MAGIC = b'\x7d\x27\x25\xb1'
HEADER = 16
STRIDE = 256
NAME_LEN_OFFSET = 0
SIZE_OFFSET = STRIDE - 4


def find_archive(root):
    """工作区里最新的 `**/__brarchive/blocks.brarchive`（按 mtime）。"""
    hits = glob.glob(os.path.join(root, '**', '__brarchive', 'blocks.brarchive'), recursive=True)
    hits = [path for path in hits if os.path.isfile(path)]
    if not hits:
        return None
    return max(hits, key=os.path.getmtime)


def parse(path):
    """→ (元素列表, 版本)。任何结构不符都抛 ValueError（不猜）。"""
    data = open(path, 'rb').read()
    if data[:4] != MAGIC:
        raise ValueError('magic 不符：%s' % data[:4].hex())
    count, version = struct.unpack('<II', data[8:16])
    table_end = HEADER + count * STRIDE
    if table_end > len(data):
        raise ValueError('名字表越界：count=%d / size=%d' % (count, len(data)))
    entries, offset = [], table_end
    for index in range(count):
        base = HEADER + index * STRIDE
        name_len = data[base + NAME_LEN_OFFSET]
        name = data[base + NAME_LEN_OFFSET + 1:base + NAME_LEN_OFFSET + 1 + name_len].decode('ascii')
        size = struct.unpack('<I', data[base + SIZE_OFFSET:base + STRIDE])[0]
        body = data[offset:offset + size]
        offset += size
        try:
            doc = json.loads(body)
        except json.JSONDecodeError as error:
            raise ValueError('条目 %s 的正文不是 JSON：%s' % (name, error)) from error
        entries.append(doc)
    if offset != len(data):
        raise ValueError('正文总长 %d ≠ 文件剩余 %d' % (offset - table_end, len(data) - table_end))
    return entries, version


def summarize(entries, path, version):
    blocks, pairs = {}, []
    for doc in entries:
        block = (doc.get('minecraft:block') or {}).get('description') or {}
        identifier = block.get('identifier')
        if not identifier:
            continue
        vanilla = block.get('internal_vanilla_data') or {}
        archetype = vanilla.get('block_archetype') or {}
        blocks[identifier] = {
            'blockId': vanilla.get('block_id'),
            'archetype': archetype,
            'formatVersion': doc.get('format_version'),
        }
        slab = archetype.get('slab_block')
        if slab and slab.get('double_slab_block'):
            pairs.append({'slab': identifier, 'double': slab['double_slab_block']})
    return {
        'version': 1,
        'note': 'Bedrock 1.26.50 官方 blocks.brarchive 解码摘要（只有名字/block_id/archetype，没有状态值域）',
        'sources': {'archive': path, 'formatVersion': version, 'entries': len(entries)},
        'stats': {'blocks': len(blocks), 'slabPairs': len(pairs)},
        'blocks': {name: blocks[name] for name in sorted(blocks)},
        'slabPairs': sorted(pairs, key=lambda pair: pair['slab']),
    }


def main():
    parser = argparse.ArgumentParser(description='解 Bedrock blocks.brarchive')
    parser.add_argument('--path', default='')
    parser.add_argument('--out', default=os.path.join(paths.require_blockmap_root(), OUT_NAME))
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    path = args.path or find_archive(paths.workspace_root())
    if not path or not os.path.isfile(path):
        print('找不到 blocks.brarchive（用 --path 指定）', file=sys.stderr)
        return 2
    entries, version = parse(path)
    doc = summarize(entries, os.path.relpath(path, paths.workspace_root()).replace('\\', '/'), version)
    text = json.dumps(doc, ensure_ascii=False, indent=1) + '\n'
    print('brarchive：%d 条 | 方块 %d 个 | 半砖配对 %d | format %s'
          % (len(entries), doc['stats']['blocks'], doc['stats']['slabPairs'], version))
    if args.check:
        if not os.path.isfile(args.out):
            print('没有现有产物可比对：%s' % args.out, file=sys.stderr)
            return 1
        if open(args.out, encoding='utf-8').read() != text:
            print('现有 bedrock_brarchive.json 与归档不一致（需要重新生成）', file=sys.stderr)
            return 1
        print('现有 bedrock_brarchive.json 与归档一致（幂等）')
        return 0
    open(args.out, 'w', encoding='utf-8', newline='\n').write(text)
    print('已写出 %s' % args.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())

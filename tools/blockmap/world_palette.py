#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读 Bedrock 世界库（LevelDB）里的 subchunk 调色板，导出 BDS **自己写出的**方块名+状态。

为什么需要它：BDS 的 `Block::tryGetFromRegistry(name, states)` 对**无法识别的状态键是宽容的**
（实测：我们塞 Java 键 `facing/half/shape` 的楼梯，落进世界库后变成 Bedrock 的
`weirdo_direction/upside_down_bit/minecraft:corner` 默认值；状态键没被拒，方块也没退化成石头）。
所以"状态对不对"不能靠运行期失败日志判断，只能拿 BDS 写库时的规范状态做地面真值。

本工具只读：`--db <世界目录>/db`，不改世界、不依赖第三方库。
Bedrock 的 table block 用 raw deflate（不是 snappy），WAL 用 LevelDB record 框架 —— 两者都在这里实现。
"""
import argparse
import glob
import json
import os
import struct
import sys
import zlib

BLOCK_SIZE = 32768           # LevelDB 固定 32 KiB 块（kBlockSize）
RECORD_HEADER = 7            # crc32(4) + len(2) + type(1)
TABLE_MAGIC = b'\x57\xfb\x80\x8b\x24\x75\x47\xdb'
MAX_PALETTE = 64             # 一个 subchunk 的调色板条目上限（正常 < 32）
TAG_COMPOUND, TAG_END = 10, 0


def varint(buf, pos):
    value = shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError('varint 越界')
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
        shift += 7


def parse_block(raw):
    """LevelDB table block → [(internal_key, value)]；失败返回 None。"""
    for cut in (RECORD_HEADER - 2, 0, 4):
        body = raw[:len(raw) - cut] if cut else raw
        candidates = [body]
        for wbits in (-15, 15):
            try:
                candidates.append(zlib.decompress(body, wbits))
            except zlib.error:
                pass
        for block in candidates:
            entries = parse_block_entries(block)
            if entries:
                return entries
    return None


def parse_block_entries(block):
    if len(block) < 8:
        return None
    restarts = struct.unpack('<I', block[-4:])[0]
    if restarts == 0 or restarts > 4096 or 4 + 4 * restarts > len(block):
        return None
    end = len(block) - 4 - 4 * restarts
    out, pos, key = [], 0, b''
    while pos < end:
        try:
            shared, pos = varint(block, pos)
            non_shared, pos = varint(block, pos)
            value_len, pos = varint(block, pos)
        except ValueError:
            return None
        if shared > len(key) or pos + non_shared + value_len > end:
            return None
        key = key[:shared] + block[pos:pos + non_shared]
        pos += non_shared
        out.append((key, block[pos:pos + value_len]))
        pos += value_len
    return out or None


def read_sstable(path):
    data = open(path, 'rb').read()
    if len(data) < 48 or data[-8:] != TABLE_MAGIC:
        return []
    footer = data[-48:]
    pos = 0
    _, pos = varint(footer, pos)          # metaindex offset
    _, pos = varint(footer, pos)          # metaindex size
    index_off, pos = varint(footer, pos)
    index_size, pos = varint(footer, pos)
    index = parse_block(data[index_off:index_off + index_size])
    out = []
    for _key, handle in index or []:
        off, q = varint(handle, 0)
        size, q = varint(handle, q)
        out.extend(parse_block(data[off:off + size]) or [])
    return out


def read_wal(path):
    data = open(path, 'rb').read()
    pos, records = 0, []
    while pos + RECORD_HEADER <= len(data):
        base = (pos // BLOCK_SIZE) * BLOCK_SIZE
        inside = pos - base
        if inside + RECORD_HEADER > BLOCK_SIZE:
            pos = base + BLOCK_SIZE
            continue
        _crc, length, kind = struct.unpack('<IHB', data[pos:pos + RECORD_HEADER])
        if length == 0 and kind == 0:
            pos = base + BLOCK_SIZE
            continue
        if inside + RECORD_HEADER + length > BLOCK_SIZE:
            pos = base + BLOCK_SIZE
            continue
        records.append(data[pos + RECORD_HEADER:pos + RECORD_HEADER + length])
        pos += RECORD_HEADER + length
    out = []
    for payload in records:
        try:
            count = struct.unpack('<I', payload[8:12])[0]
            cursor = 12
            for _ in range(count):
                tag = payload[cursor]
                cursor += 1
                key_len, cursor = varint(payload, cursor)
                key = payload[cursor:cursor + key_len]
                cursor += key_len
                value = None
                if tag == 1:
                    value_len, cursor = varint(payload, cursor)
                    value = payload[cursor:cursor + value_len]
                    cursor += value_len
                out.append((key, value))
        except (IndexError, ValueError):
            continue
    return out


def nbt_string(buf, pos):
    length = struct.unpack('<H', buf[pos:pos + 2])[0]
    return buf[pos + 2:pos + 2 + length].decode('utf-8', 'replace'), pos + 2 + length


def nbt_payload(buf, pos, tag):
    if tag == 1:
        return struct.unpack('<b', buf[pos:pos + 1])[0], pos + 1
    if tag == 2:
        return struct.unpack('<h', buf[pos:pos + 2])[0], pos + 2
    if tag == 3:
        return struct.unpack('<i', buf[pos:pos + 4])[0], pos + 4
    if tag == 4:
        return struct.unpack('<q', buf[pos:pos + 8])[0], pos + 8
    if tag == 5:
        return struct.unpack('<f', buf[pos:pos + 4])[0], pos + 4
    if tag == 6:
        return struct.unpack('<d', buf[pos:pos + 8])[0], pos + 8
    if tag == 8:
        return nbt_string(buf, pos)
    if tag == 9:
        item, count = buf[pos], struct.unpack('<i', buf[pos + 1:pos + 5])[0]
        pos += 5
        values = []
        for _ in range(count):
            value, pos = nbt_payload(buf, pos, item)
            values.append(value)
        return values, pos
    if tag == 10:
        out = {}
        while True:
            child = buf[pos]
            pos += 1
            if child == TAG_END:
                return out, pos
            key, pos = nbt_string(buf, pos)
            out[key], pos = nbt_payload(buf, pos, child)
    raise ValueError('未知 NBT tag %d' % tag)


def palette_of(value):
    """subchunk 值 → [(name, states)]；调色板在值尾部，从后往前试。"""
    starts, pos = [], value.find(b'\n\x00\x00')
    while pos >= 0:
        starts.append(pos)
        pos = value.find(b'\n\x00\x00', pos + 1)
    for start in reversed(starts):
        if start < 4:
            continue
        count = struct.unpack('<I', value[start - 4:start])[0]
        if not 0 < count <= MAX_PALETTE:
            continue
        cursor, rows, ok = start, [], True
        for _ in range(count):
            if cursor >= len(value) or value[cursor] != TAG_COMPOUND:
                ok = False
                break
            cursor += 1
            try:
                _name, cursor = nbt_string(value, cursor)
                body, cursor = nbt_payload(value, cursor, TAG_COMPOUND)
            except (ValueError, IndexError, struct.error):
                ok = False
                break
            rows.append((body.get('name'), body.get('states') or {}))
        if ok and cursor == len(value):
            return [(name, states) for name, states in rows if name]
    return None


def scan(db_dir):
    items = []
    for path in sorted(glob.glob(os.path.join(db_dir, '*.ldb'))):
        items.extend(read_sstable(path))
    for path in sorted(glob.glob(os.path.join(db_dir, '*.log'))):
        items.extend(read_wal(path))
    samples, failed = {}, 0
    for key, value in items:
        if not value or len(key) < 10 or key[8] != 0x2F:   # 0x2f = SubChunkPrefix
            continue
        palette = palette_of(value)
        if palette is None:
            failed += 1
            continue
        for name, states in palette:
            norm = tuple((str(k), str(v)) for k, v in sorted(states.items()))
            samples.setdefault(name, set()).add(norm)
    table = {}
    for name, rows in sorted(samples.items()):
        keys = {}
        for row in rows:
            for key, value in row:
                keys.setdefault(key, set()).add(value)
        table[name] = {key: sorted(values) for key, values in sorted(keys.items())}
    return table, failed, len(items)


def main():
    parser = argparse.ArgumentParser(description='BDS 世界库 → 方块状态地面真值')
    parser.add_argument('--db', required=True, help='世界目录下的 db 目录（只读）')
    parser.add_argument('--out', required=True, help='输出 JSON（方块名 → {状态键: [观测值]}）')
    args = parser.parse_args()
    table, failed, records = scan(args.db)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(table, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write('\n')
    keys = {key for states in table.values() for key in states}
    values = sum(len(v) for states in table.values() for v in states.values())
    print('记录 %d | subchunk 调色板解析失败 %d | 方块 %d | 状态键 %d | 状态值 %d'
          % (records, failed, len(table), len(keys), values))
    return 0 if table else 1


if __name__ == '__main__':
    sys.exit(main())

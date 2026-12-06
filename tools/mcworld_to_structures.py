#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 Bedrock 世界（`.mcworld` / 世界目录）里的方块转换成 StructGen 的 `.bin` 结构模板。

用途（2026-11-26 测试插件 StructGenProbe）：`Debug_World_26.60.mcworld` 是一张"全方块状态"地图
（Y=60 一层 barrier 地板 + Y=70 稀疏网格上的 1.4 万种方块状态）。本工具把它逐 subchunk 转成模板：

- 一个 16×16×16 的 subchunk → 一个 `.bin`（尺寸 16/16/16，坐标是该 section 内的局部坐标）；
- `manifest.json` 记录每个模板的 **世界原点**（section 最小角）与体素数；
- 测试插件按 `origin + (0, offsetY, 0)` 放置（本工具只写数据，不碰世界）。

## 格式依据

Bedrock subchunk v9（Little Endian；Team Lodestone 文档 + 本地实测对齐）：

```
u8  version (8/9)
u8  layer_count
u8  y_index            # 仅 v9
每个 layer：
  u8   header          # bit0 = palette 类型（0=持久化 NBT，1=运行时 ID），bit1..7 = bits per index
  u32 × words          # 索引位流（4096 个索引，YZX 序：y 最快 → idx = x*256 + z*16 + y）
  u32  palette_count
  NBT  palette[count]  # {name, states}，持久化格式
```

实测对齐证据：Y=60 的地板在 section y=3 里全部落在 `idx % 16 == 12`（48+12=60），且 16×16 全覆盖；
解码 192,864 个 subchunk 失败 0。

## 不做的事

- 不写世界、不用 `bedtools`/LevelDB 写接口（本工具只读）。
- 不搬方块实体 NBT（`.bin` 的 blockEntities 段留空）；测试目标是"方块状态"本身。

用法：
    python mcworld_to_structures.py --world "C:/Users/MCMin/Downloads/Debug_World_26.60.mcworld" \
        --out ../../StructGenProbe/data/structures
    python mcworld_to_structures.py --world ... --include-name minecraft:barrier   # 连地板一起转换
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'blockmap'))
import world_palette as wp  # noqa: E402  （tools/blockmap：LevelDB 的 sstable/WAL/NBT 读取）

SUBCUNK_TAG = 0x2F
SECTION = 16
AIR_NAMES = {'minecraft:air', 'minecraft:cave_air', 'minecraft:void_air'}
DEFAULT_SKIP_BELOW_Y = 64   # 测试地图的地板在 Y=60（barrier 平台）；默认跳过它，保留 Y>=64 的展台


def varint_signed(buf, pos):
    value, pos = wp.varint(buf, pos)
    return (value >> 1) ^ -(value & 1), pos


def nbt_compound(buf, pos):
    if pos >= len(buf) or buf[pos] != 10:
        raise ValueError('palette 条目不是 TAG_Compound')
    pos += 1
    _name, pos = wp.nbt_string(buf, pos)
    body, pos = wp.nbt_payload(buf, pos, 10)
    return body, pos


def decode_subchunk(value):
    """subchunk 值 → (y_index, [(palette, indices)])；palette = [(name, states), ...]。"""
    version = value[0]
    if version not in (8, 9):
        raise ValueError('subchunk 版本 %d 不支持（只认 8/9）' % version)
    layer_count = value[1]
    pos = 2
    y_index = value[pos] if version == 9 else None
    if version == 9:
        pos += 1
    layers = []
    for _ in range(layer_count):
        header = value[pos]
        pos += 1
        palette_type = header & 1
        bits = header >> 1
        if palette_type != 0:
            raise ValueError('palette 类型 %d（运行时 ID）未支持' % palette_type)
        words = 0 if bits == 0 else -(-4096 // (32 // bits))
        indices = []
        if words:
            packed = value[pos:pos + words * 4]
            pos += words * 4
            per_word = 32 // bits
            mask = (1 << bits) - 1
            # bits ∈ {3,5,6} 时 32 位里只装得下 floor(32/bits) 个索引（30 位），高 2 位是文档说的
            # "2 bits padding"。索引本身仍从**低位**开始排：实测（Y=60 地板=local y 12、
            # 展台=local y 6）只有这个读法能复原；若按 MSB 跳 2 位读，地板/展台会错行。
            for word_index in range(words):
                word = struct.unpack('<I', packed[word_index * 4:word_index * 4 + 4])[0]
                for slot in range(per_word):
                    indices.append((word >> (slot * bits)) & mask)
        count_pos = pos
        count = struct.unpack('<I', value[count_pos:count_pos + 4])[0]
        pos += 4
        palette = []
        for _ in range(count):
            body, pos = nbt_compound(value, pos)
            palette.append((body.get('name'), body.get('states') or {}))
        layers.append((palette, indices or [0] * 4096))
    return y_index, layers


def state_string(name, states):
    """Bedrock 状态串：name[k=v,...]（键排序，值统一转字符串）。"""
    if not states:
        return name
    parts = []
    for key in sorted(states):
        value = states[key]
        if isinstance(value, bool):
            text = 'true' if value else 'false'
        else:
            text = str(value)
        parts.append('%s=%s' % (key, text))
    return '%s[%s]' % (name, ','.join(parts))


def world_db(world_arg):
    """`.mcworld`（zip）→ 临时目录里的 db；世界目录 → 其 db。返回 (db_dir, temp_root|None)。"""
    if os.path.isdir(world_arg):
        db = os.path.join(world_arg, 'db')
        if not os.path.isdir(db):
            raise SystemExit('世界目录下没有 db：%s' % db)
        return db, None
    if not zipfile.is_zipfile(world_arg):
        raise SystemExit('既不是目录也不是 zip：%s' % world_arg)
    temp_root = tempfile.mkdtemp(prefix='sgm_world_')
    with zipfile.ZipFile(world_arg) as archive:
        archive.extractall(temp_root)
    db = os.path.join(temp_root, 'db')
    if not os.path.isdir(db):
        raise SystemExit('mcworld 里没有 db 目录')
    return db, temp_root


def read_sections(db_dir):
    """→ {(cx, sy, cz): (palette, indices)}，只保留主方块层（layer 0）。"""
    items = []
    for path in sorted(__import__('glob').glob(os.path.join(db_dir, '*.ldb'))):
        items.extend(wp.read_sstable(path))
    for path in sorted(__import__('glob').glob(os.path.join(db_dir, '*.log'))):
        items.extend(wp.read_wal(path))
    sections = {}
    for key, value in items:
        if not value or len(key) < 10 or key[8] != SUBCUNK_TAG:
            continue
        cx, cz = struct.unpack('<ii', key[0:8])
        y_index, layers = decode_subchunk(value)
        if y_index is None:                       # v8：section y 在 key 里
            y_index = struct.unpack('<b', key[9:10])[0]
        palette, indices = layers[0]
        sections[(cx, y_index, cz)] = (palette, indices)
    return sections, len(items)


def write_pack(path, palette, voxels):
    """写 StructGen `.bin`（RUPT v2，与 Rupina tools/nbt2pack.py 的 pack_template 逐字节同构）。"""
    out = bytearray(b'RUPT' + struct.pack('<HH', 2, 0) + struct.pack('<hhh', SECTION, SECTION, SECTION))
    out += struct.pack('<BB', 1, 0) + struct.pack('<I', 0)                 # paletteCount=1 / dataVersion=0
    out += struct.pack('<IIII', len(palette), len(voxels), 0, 0)          # palette/voxel/entity/connector
    for state in palette:
        raw = state.encode('utf-8')
        out += struct.pack('<H', len(raw)) + raw
    for x, y, z, index in voxels:
        out += struct.pack('<hhhH', x, y, z, index)
    with open(path, 'wb') as handle:
        handle.write(bytes(out))
    return len(out)


def read_pack(path):
    """最小 `.bin` 读取器（只给 --verify 用）：→ (palette, [(x,y,z,index)])。"""
    data = open(path, 'rb').read()
    if data[:4] != b'RUPT':
        raise ValueError('magic 不符')
    pos = 36
    palette_size, voxel_count = struct.unpack('<II', data[20:28])
    palette = []
    for _ in range(palette_size):
        size = struct.unpack('<H', data[pos:pos + 2])[0]
        pos += 2
        palette.append(data[pos:pos + size].decode('utf-8'))
        pos += size
    voxels = []
    for _ in range(voxel_count):
        x, y, z, index = struct.unpack('<hhhH', data[pos:pos + 8])
        pos += 8
        voxels.append((x, y, z, index))
    return palette, voxels


def convert(args):
    db_dir, temp_root = world_db(args.world)
    try:
        sections, record_count = read_sections(db_dir)
        excluded = set(args.exclude or ())
        converted, skipped_air, skipped_excluded, skipped_floor = {}, 0, 0, 0
        total_blocks = 0
        for (cx, sy, cz), (palette, indices) in sections.items():
            if sy * SECTION + (SECTION - 1) < args.skip_below_y:
                skipped_floor += len(palette) and sum(1 for index in range(4096) if palette[indices[index]][0] not in AIR_NAMES)
                continue
            voxels = []
            local_palette, palette_ids = [], {}
            for index in range(4096):
                name, states = palette[indices[index]]
                if not name or name in AIR_NAMES:
                    skipped_air += 1
                    continue
                if name in excluded:
                    skipped_excluded += 1
                    continue
                text = state_string(name, states)
                if text not in palette_ids:
                    palette_ids[text] = len(local_palette)
                    local_palette.append(text)
                lx, lz, ly = index // 256, (index // 16) % 16, index % 16
                voxels.append((lx, ly, lz, palette_ids[text]))
            if voxels:
                converted[(cx, sy, cz)] = (local_palette, voxels)
                total_blocks += len(voxels)
        os.makedirs(args.out, exist_ok=True)
        manifest = {
            'version': 1,
            'source': os.path.basename(args.world) if os.path.isfile(args.world) else args.world,
            'sourceSha256': _sha256(args.world) if os.path.isfile(args.world) else '',
            'offsetY': args.offset_y,
            'header': '由 StructGen tools/mcworld_to_structures.py 生成：每个 section 一个 16³ .bin',
            'stats': {
                'subchunks': len(sections), 'records': record_count,
                'convertedSections': len(converted), 'voxels': total_blocks,
                'skippedAir': skipped_air, 'skippedExcluded': skipped_excluded,
                'skippedBelowY': skipped_floor, 'skipBelowY': args.skip_below_y,
                'excluded': sorted(excluded),
            },
            'sections': [],
        }
        for (cx, sy, cz) in sorted(converted):
            palette, voxels = converted[(cx, sy, cz)]
            name = 'section_x%d_y%d_z%d.bin' % (cx, sy, cz)
            path = os.path.join(args.out, name)
            size = write_pack(path, palette, voxels)
            manifest['sections'].append({
                'file': name,
                'origin': [cx * SECTION, sy * SECTION, cz * SECTION],
                'voxels': len(voxels),
                'paletteSize': len(palette),
                'bytes': size,
            })
        text = json.dumps(manifest, ensure_ascii=False, indent=1) + '\n'
        with open(os.path.join(args.out, 'manifest.json'), 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(text)
        print('subchunk %d | 记录 %d | 转换 section %d | 体素 %d | 跳过空气 %d / 名字排除 %d / Y<%d %d'
              % (len(sections), record_count, len(converted), total_blocks, skipped_air, skipped_excluded,
                 args.skip_below_y, skipped_floor))
        print('已写出 %s（manifest.json + %d 个 .bin）' % (args.out, len(converted)))
        if args.verify:
            _verify(converted, args.out)
        return 0
    finally:
        if temp_root:
            shutil.rmtree(temp_root, ignore_errors=True)


def _verify(converted, out_dir):
    """回读每个 .bin，与内存里的体素逐一比对（数量/坐标/调色板串）。"""
    bad = 0
    for (cx, sy, cz), (palette, voxels) in converted.items():
        path = os.path.join(out_dir, 'section_x%d_y%d_z%d.bin' % (cx, sy, cz))
        back_palette, back_voxels = read_pack(path)
        if back_palette != palette or sorted(back_voxels) != sorted(voxels):
            bad += 1
            if bad <= 3:
                print('  [verify] %s 不一致' % os.path.basename(path))
    if bad:
        raise SystemExit('校验失败：%d 个模板回读不一致' % bad)
    print('校验：%d 个模板全部回读一致' % len(converted))


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description='Bedrock 世界 → StructGen .bin 模板')
    parser.add_argument('--world', required=True, help='.mcworld 或含 db 的世界目录')
    parser.add_argument('--out', required=True, help='输出目录（plugin 的 data/structures）')
    parser.add_argument('--offset-y', type=int, default=3, help='测试插件放置时的 Y 偏移（写进 manifest）')
    parser.add_argument('--skip-below-y', type=int, default=DEFAULT_SKIP_BELOW_Y,
                        help='世界 Y 低于该值的方块整段跳过（默认 %d：测试地图的 Y=60 地板）'
                             % DEFAULT_SKIP_BELOW_Y)
    parser.add_argument('--exclude', action='append',
                        help='额外不转换的方块名（可重复；默认无，地板靠 --skip-below-y 跳过）')
    parser.add_argument('--verify', action='store_true', default=True, help=argparse.SUPPRESS)
    parser.add_argument('--no-verify', dest='verify', action='store_false')
    args = parser.parse_args()

    return convert(args)


if __name__ == '__main__':
    sys.exit(main())

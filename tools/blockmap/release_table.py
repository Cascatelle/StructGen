"""生成 / 核验每个正式版的不可变翻译索引。运行时只需一个目标目录，无需原版 JAR。"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import uuid
import zlib

from release_domains import sources
from release_sources import releases
from release_target import Target
from release_v2 import build_container, encode_group, group_rows
from paths import structgen_root

MAGIC = b'SGBMAP01'
HEADER = struct.Struct('<8sIII')  # 魔数、解压长度、正文 CRC、行数。
LIMIT = 32 << 20
STATUSES = ('candidate', 'rail', 'unmapped', 'context_required', 'filtered', 'dropped')


def snapshot(record, entries, target):
    values = {}
    outcomes = defaultdict(list)
    misses = Counter()
    for key, source, props, origin in entries:
        if key in values:
            raise ValueError('同一版本输入重复：' + key)
        primary, extra, status = target.translate(source, props, record['dataVersion'], origin)
        values[key] = [primary, extra, status, origin, '']
        if status == 'unmapped' and origin != 'default':
            misses[source] += 1
        if primary and origin != 'default':
            outcomes[(primary, extra)].append(key)
    # 别名默认态不算碰撞。只声称多对一，不把多个同义编码直接判作视觉损失。
    for keys in outcomes.values():
        if len(keys) > 1:
            for key in keys:
                values[key][-1] = 'shared'
    metrics = Counter(v[2] for v in values.values() if v[3] != 'default')
    metrics['states'] = sum(metrics.values())
    metrics['defaultAliases'] = len(values) - metrics['states']
    metrics['shared'] = sum(bool(v[-1]) for v in values.values())
    metrics['legacyContext'] = sum(v[3] == 'context' for v in values.values())
    return values, dict(metrics), dict(sorted(misses.items()))


def encode_v1(values, target):
    lines = [target + '\n']
    for key, row in sorted(values.items()):
        if any('\t' in item or '\n' in item or '\r' in item for item in [key, *row]):
            raise ValueError('状态字段含非法控制字符')
        lines.append('\t'.join([key, *row]) + '\n')
    raw = ''.join(lines).encode('utf-8')
    if not 0 < len(raw) <= LIMIT:
        raise ValueError('输出超过单表预算')
    return HEADER.pack(MAGIC, len(raw), zlib.crc32(raw), len(values)) + zlib.compress(raw, 6)


def table_info(values, groups):
    blocks = {}
    for name, rows in group_rows(values).items():
        raw = encode_group(rows)
        signature = hashlib.sha256(raw).hexdigest()
        existing = groups.get(signature)
        if existing is None:
            groups[signature] = {'raw': raw, 'row_count': len(rows)}
        elif existing['raw'] != raw or existing['row_count'] != len(rows):
            raise ValueError('方块组摘要冲突：' + name)
        blocks[name] = signature
    return {'count': len(values), 'blocks': blocks}


def save(path, data, check):
    if path.is_file():
        current = path.read_bytes()
        # Git on Windows 可能把 JSON 的 LF 检出为 CRLF；--check 不应因此失败。
        if path.suffix == '.json':
            current = current.replace(b'\r\n', b'\n')
        if current == data:
            return
    if check:
        raise ValueError(f'缺少或不一致：{path}')
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.part')
    temp.write_bytes(data)
    os.replace(temp, path)


def serialize(value):
    return (json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + '\n').encode('utf-8')


def clean_v1_tables(directory):
    tables = directory / 'tables'
    if not tables.is_dir():
        return 0
    removed = 0
    for path in sorted(tables.glob('*.sgmap')):
        path.unlink()
        removed += 1
    try:
        tables.rmdir()
    except OSError:
        pass
    return removed


def generate(root, archive, version, check, keep_v1_tables=False):
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('必须明确指定完整 Bedrock 目标版本，如 1.26.60')
    index = releases(archive)
    target = Target(root, version)
    directory = root / 'releases' / version
    profiles, tables, groups, missing = {}, {}, {}, {}
    totals = Counter()
    for record, entries in sources(archive, index):
        values, metrics, misses = snapshot(record, entries, target)
        if not values:
            raise ValueError('没有有效输入：' + record['java'])
        payload = encode_v1(values, version)
        key = hashlib.sha256(payload).hexdigest()
        if key not in tables:
            tables[key] = table_info(values, groups)
        profiles[record['java']] = dict(record, table=key, crc32=zlib.crc32(payload), count=len(values), stats=metrics)
        if misses:
            missing[record['java']] = misses
        totals.update(metrics)
    container, manifest = build_container(version, index['manifest'], groups, tables)
    doc = {'schema': 2, 'bedrock': version, 'mojangManifest': index['manifest'], 'profiles': profiles,
           'container': 'mapping.sgmap', 'containerSha256': hashlib.sha256(container).hexdigest(),
           'containerCrc32': zlib.crc32(container), 'containerBytes': len(container),
           'tableCount': len(tables), 'groupCount': len(groups), 'bytes': len(container),
           'totals': dict(totals)}
    save(directory / 'mapping.sgmap', container, check)
    save(directory / 'missing.json', serialize(missing), check)
    # 最后发布版本清单；容器先写，生成中断不会破坏旧清单正在使用的文件。
    save(directory / 'index.json', serialize(doc), check)
    if not check and not keep_v1_tables:
        removed = clean_v1_tables(directory)
        if removed:
            print(f'已清理旧 v1 物理表：{removed} 个')
    print(f'{version}：{len(profiles)} 个正式版，{len(tables)} 张唯一表，{len(groups)} 个方块组，'
          f'容器 {len(container)} 字节')
    print('不含默认别名：', dict(totals))
    print('存在未映射输入的正式版：', len(missing))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(structgen_root()) / 'data/blockmap')
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--bedrock', required=True)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--keep-v1-tables', action='store_true')
    args = parser.parse_args()
    generate(args.root.resolve(), args.archive.resolve(), args.bedrock, args.check, args.keep_v1_tables)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tessera / Chunker 的 Java→Bedrock 方块表读取器（只作为额外证据源）。

数据来源是 Tessera 仓库里的
`third_party/chunker/GeneratedChunkerMappings.inc`（Chunker，MIT，目标 Bedrock 1.26.20），
或同格式的 TSV：min_data_version / java_name / java_properties / bedrock_name / bedrock_states。

这张表只用于离线转换的证据核对：
  - 1.26.20 的词表比 1.26.60 旧，不能整体替换 StructGen 的人工表；
  - 名字只有在 1.26.60 三源（world / brarchive / exe）确认目标存在时才采用；
  - 状态值只有在现有规则也会产出同一个键值时，才写进 `chunker_states.json` 白名单。

用法：
    python chunker_adapter.py --source <GeneratedChunkerMappings.inc | mappings.tsv> --audit
"""
import argparse
import collections
import os
import re
import sys
import zlib

INC_PATTERN = re.compile(r'kChunkerMappingCompressed\[\]\s*=\s*\{(.*?)\};', re.S)
BYTE_PATTERN = re.compile(r'0x[0-9a-fA-F]{2}')
BOOLS = {'true': '1', 'false': '0'}


def normalize_value(value):
    text = str(value)
    return BOOLS.get(text, text)


def parse_states(text):
    out = {}
    if not text:
        return out
    for pair in text.split(','):
        key, sep, value = pair.partition('=')
        if sep:
            out[key] = normalize_value(value)
    return out


def read_text(path):
    raw = open(path, 'rb').read()
    if path.lower().endswith('.inc'):
        wrapper = raw.decode('utf-8', errors='replace')
        match = INC_PATTERN.search(wrapper)
        if not match:
            raise ValueError('找不到 kChunkerMappingCompressed 数组：%s' % path)
        packed = bytes(int(item, 16) for item in BYTE_PATTERN.findall(match.group(1)))
        return zlib.decompress(packed).decode('utf-8')
    return raw.decode('utf-8')


class ChunkerTable:
    """按 (Java 名, Java 属性串) 保存最高 data-version 的 Bedrock 目标。"""

    def __init__(self, path):
        self.path = path
        self.rows = {}
        self.meta = {}
        for line in read_text(path).splitlines():
            if not line:
                continue
            if line.startswith('#'):
                for prefix, key in (('Target Bedrock version:', 'bedrock'),
                                    ('Chunker source commit:', 'commit'),
                                    ('Generated from Chunker commit', 'commit')):
                    if line.startswith('# ' + prefix):
                        value = line[len(prefix) + 2:]
                        self.meta[key] = value[1:].strip() if value.startswith(':') else value.strip()
                continue
            columns = line.split('\t')
            if len(columns) != 5:
                continue
            try:
                version = int(columns[0])
            except ValueError:
                continue
            key = (columns[1], columns[2])
            row = (version, columns[3], columns[4])
            if key not in self.rows or version >= self.rows[key][0]:
                self.rows[key] = row

    def java_names(self):
        return sorted({name for name, _ in self.rows})

    def targets(self, java_name):
        return sorted({row[1] for (name, _), row in self.rows.items() if name == java_name})

    def rows_for(self, java_names):
        names = set(java_names)
        return {key: row for key, row in self.rows.items() if key[0] in names}


def normalize_name(name):
    return name[10:] if name.startswith('minecraft:') else name


def default_source():
    env = os.environ.get('STRUCTGEN_CHUNKER', '').strip()
    if env:
        return env
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidate = os.path.join(root, 'third_party', 'chunker', 'GeneratedChunkerMappings.inc')
    return candidate if os.path.isfile(candidate) else ''


def audit(path):
    table = ChunkerTable(path)
    targets = collections.Counter()
    for java_name in table.java_names():
        for target in table.targets(java_name):
            targets[normalize_name(target)] += 1
    print('Chunker 表：%s' % path)
    print('  Java 方块 %d | Java 状态 %d | Bedrock 目标名 %d | %s'
          % (len(table.java_names()), len(table.rows), len(targets),
             ' '.join('%s=%s' % item for item in sorted(table.meta.items())) or '无版本头'))
    return 0


def main():
    parser = argparse.ArgumentParser(description='读取 Tessera/Chunker Java→Bedrock 映射表')
    parser.add_argument('--source', default=default_source(),
                        help='GeneratedChunkerMappings.inc 或同格式 TSV（默认 third_party/chunker 或 STRUCTGEN_CHUNKER）')
    parser.add_argument('--audit', action='store_true', help='打印表的统计信息')
    args = parser.parse_args()
    if not args.source or not os.path.isfile(args.source):
        print('找不到 Chunker 表：用 --source 或环境变量 STRUCTGEN_CHUNKER 指定', file=sys.stderr)
        return 2
    return audit(args.source)


if __name__ == '__main__':
    sys.exit(main())

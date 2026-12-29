"""独立、只读的 Java 正式版 → Bedrock 查询；不走进程全局选档，不回落到其他版本。"""
import argparse
import hashlib
import json
from pathlib import Path
import re
from types import MappingProxyType
import zlib

from paths import structgen_root
from release_table import HEADER, LIMIT, MAGIC, STATUSES
from release_v2 import Container

_CONTAINERS = {}


def canonical(text):
    if re.fullmatch(r'[0-9]+:[0-9]+', text):
        return text
    name, sep, rest = text.partition('[')
    if not re.fullmatch(r'(?:minecraft:)?[a-z0-9_]+', name):
        raise ValueError('方块名不合法')
    if ':' not in name:
        name = 'minecraft:' + name
    if not sep:
        return name
    if not rest.endswith(']'):
        raise ValueError('属性列表未闭合')
    fields = {}
    for part in rest[:-1].split(','):
        key, eq, value = part.partition('=')
        if not eq or not key or not value or key in fields or '=' in value:
            raise ValueError('重复或非法属性：' + part)
        fields[key] = value
    return name + '[' + ','.join(f'{k}={fields[k]}' for k in sorted(fields)) + ']'


def decode(payload, target):
    if len(payload) < HEADER.size or len(payload) > LIMIT:
        raise ValueError('文件长度异常')
    magic, size, crc, count = HEADER.unpack_from(payload)
    if magic != MAGIC or not 0 < size <= LIMIT:
        raise ValueError('不支持的表头')
    inflater = zlib.decompressobj()
    raw = inflater.decompress(payload[HEADER.size:], size + 1)
    if not inflater.eof or inflater.unused_data or len(raw) != size or zlib.crc32(raw) != crc:
        raise ValueError('翻译表校验失败')
    lines = raw.decode('utf8').splitlines()
    if not lines or lines[0] != target or len(lines) != count + 1:
        raise ValueError('目标版本或条数不一致')
    rows = {}
    for line in lines[1:]:
        key, primary, extra, status, source, shared = line.split('\t')
        if not key or key in rows or status not in STATUSES:
            raise ValueError('重复或非法状态行')
        rows[key] = (primary, extra, status, source, shared)
    return MappingProxyType(rows)


def load_container(base, doc):
    name = doc.get('container')
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ValueError('容器文件名非法')
    path = base / name
    payload = path.read_bytes()
    if (len(payload) != doc.get('containerBytes')
            or hashlib.sha256(payload).hexdigest() != doc.get('containerSha256')
            or zlib.crc32(payload) != doc.get('containerCrc32')):
        raise ValueError('容器摘要或大小不符')
    key = (str(path.resolve()), doc['containerSha256'])
    cached = _CONTAINERS.get(key)
    if cached is None:
        cached = Container(payload, doc['bedrock'])
        _CONTAINERS[key] = cached
    return cached


class ReleaseMap:
    def __init__(self, root, java, bedrock):
        if not re.fullmatch(r'\d+\.\d+\.\d+', bedrock):
            raise ValueError('目标必须为精确版本')
        base = Path(root) / 'releases' / bedrock
        doc = json.loads((base / 'index.json').read_bytes())
        if doc.get('schema') not in (1, 2) or doc.get('bedrock') != bedrock:
            raise ValueError('目标不匹配')
        profile = doc['profiles'][java]
        key = profile['table']
        if profile['java'] != java or not re.fullmatch('[0-9a-f]{64}', key):
            raise ValueError('非法版本档')
        if doc['schema'] == 1:
            file = base / 'tables' / (key + '.sgmap')
            if file.stat().st_size > LIMIT:
                raise ValueError('文件过大')
            payload = file.read_bytes()
            if hashlib.sha256(payload).hexdigest() != key:
                raise ValueError('内容不匹配')
            self.rows = decode(payload, bedrock)
        else:
            self.rows = load_container(base, doc).table_rows(key)
        if len(self.rows) != profile['count']:
            raise ValueError('行数不一致')
        self.java, self.bedrock, self.evidence = java, bedrock, profile['evidence']

    def translate(self, text):
        state = canonical(text)
        main, extra, status, source, shared = self.rows.get(state, ('', '', 'unknown_input', '', ''))
        return dict(java=self.java, bedrock=self.bedrock, input=state, primary=main or None,
                    extra=extra or None, status=status, origin=source or 'explicit',
                    shared=bool(shared), evidence=self.evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(structgen_root()) / 'data/blockmap')
    parser.add_argument('--java', required=True)
    parser.add_argument('--bedrock', required=True)
    parser.add_argument('states', nargs='+')
    args = parser.parse_args()
    try:
        table = ReleaseMap(args.root, args.java, args.bedrock)
        for state in args.states:
            print(json.dumps(table.translate(state), ensure_ascii=False))
    except (KeyError, OSError, ValueError, zlib.error) as exc:
        parser.error(f'拒绝使用其他版本替代：{exc}')


if __name__ == '__main__':
    main()

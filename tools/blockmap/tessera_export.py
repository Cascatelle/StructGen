#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 StructGen 持有的 Chunker 表导出成 Tessera 的 Bedrock mapping profile。

Tessera 只消费版本化映射数据，不再自行维护 Chunker 表；StructGen 是这张表的唯一持有者。
导出前会核对表头的目标 Bedrock 版本，绝不把 1.26.20 表标成 1.26.60。

用法：
    python tessera_export.py --out <Tessera>/versions/bedrock/1.26.20/mapping.tsv.z
    python tessera_export.py --out ... --profile <...>/profile.json
    python tessera_export.py --out ... --check
"""
import argparse
import json
import os
import re
import sys
import zlib

import chunker_adapter


def table_target(text):
    match = re.search(r'^#\s*Target Bedrock version:\s*(\S+)', text, re.M)
    return match.group(1) if match else ''


def main():
    parser = argparse.ArgumentParser(description='导出 Tessera Bedrock mapping profile')
    parser.add_argument('--source', default='', help='Chunker .inc / TSV（默认 StructGen third_party/chunker）')
    parser.add_argument('--out', required=True, help='Tessera versions/bedrock/<target>/mapping.tsv.z')
    parser.add_argument('--target', default='', help='必须与表头目标版本一致；空 = 自动读取表头')
    parser.add_argument('--profile', default='', help='同时写 profile.json')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    source = args.source or chunker_adapter.default_source()
    if not source or not os.path.isfile(source):
        print('找不到 Chunker 表：%s' % source, file=sys.stderr)
        return 2
    text = chunker_adapter.read_text(source)
    target = table_target(text)
    if not target:
        print('表头没有 Target Bedrock version：%s' % source, file=sys.stderr)
        return 2
    if args.target and args.target != target:
        print('目标版本不一致：表头 %s / 请求 %s；拒绝导出' % (target, args.target), file=sys.stderr)
        return 2
    payload = zlib.compress(text.encode('utf-8'), 9)
    profile = {
        'format': 1,
        'target': target,
        'mapping': os.path.basename(args.out),
        'mappingTarget': target,
        'note': '由 StructGen tools/blockmap/tessera_export.py 从 third_party/chunker 导出；不要手改 mapping.tsv.z。',
    }
    if args.check:
        current = open(args.out, 'rb').read() if os.path.isfile(args.out) else b''
        if current != payload:
            print('导出结果与现有 %s 不一致' % args.out, file=sys.stderr)
            return 1
        print('%s 一致（target=%s）' % (args.out, target))
        return 0
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    open(args.out, 'wb').write(payload)
    if args.profile:
        os.makedirs(os.path.dirname(os.path.abspath(args.profile)), exist_ok=True)
        with open(args.profile, 'w', encoding='utf-8', newline='\n') as stream:
            json.dump(profile, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
    print('已导出 %s（target=%s，%d 字节）' % (args.out, target, len(payload)))
    return 0


if __name__ == '__main__':
    sys.exit(main())

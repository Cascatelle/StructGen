#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 Java 客户端 jar 提取**方块状态空间**（`data/blockmap/java_space.json`）。

## 它回答什么问题

「Java 侧到底有哪些方块、每个方块有哪些状态键、键的值域是什么」——这是映射表的**输入定义**。
没有它，"补全"只能靠转换器实际遇到的 1,426 条状态串，永远不知道漏了什么。

数据源：`assets/minecraft/blockstates/<name>.json`（1,170 个）。从两种写法里恢复属性空间：

- `variants`：键是 `facing=north,half=bottom` 这种逗号分隔的赋值，值可能是单个模型或模型数组；
- `multipart`：`when` 里的条件，支持 `{"OR":[...]}` / `{"AND":[...]}` 嵌套，键可写成
  `north|east`（多键同义），值可写成 `low|tall`（多值同义）。

提取的是**属性空间的上界**：blockstates 只列"模型需要的组合"，但键与值域的并集与真实状态空间一致
（少数方块的真实值域比模型用到的宽，例如 `cave_vines[age]`；这不影响映射表——我们只要求
"映射表覆盖 Java 可能给的值"）。

## 不做什么

- 不读 Java 代码、不猜注册表；只读 jar 里的资源。
- 不碰 Bedrock；那不在这份文件的职责里（见 `bedrock_state_space.py`）。

用法：
    python java_space.py --jar "E:/SC/versions/26.1.2-Fabric 0.19.2/26.1.2-Fabric 0.19.2.jar"
    python java_space.py                 # 用环境变量 STRUCTGEN_JAVA_JAR
    python java_space.py --check         # 只核对现有 java_space.json 是否与 jar 一致（幂等检查）
"""
import argparse
import hashlib
import json
import os
import sys
import zipfile

import paths

OUT_NAME = 'java_space.json'
BLOCKSTATE_PREFIX = 'assets/minecraft/blockstates/'
BLOCK_NAMESPACE = 'minecraft:'


def split_values(value):
    """把 `a|b` 拆成 ['a','b']；把列表原样展开。"""
    items = value if isinstance(value, list) else [value]
    out = []
    for item in items:
        out.extend(str(item).split('|'))
    return [piece for piece in out if piece]


def add_condition(props, condition):
    """`when` 条件 → {键: set(值)}；处理 OR/AND 嵌套与 `k1|k2` 多键同义。"""
    if not isinstance(condition, dict):
        return
    for key, value in condition.items():
        if key in ('OR', 'AND'):
            for child in (value if isinstance(value, list) else [value]):
                add_condition(props, child)
            continue
        if key.startswith('|'):
            continue
        for real_key in key.split('|'):
            props.setdefault(real_key, set()).update(split_values(value))


def properties_of(doc):
    """一个 blockstates 文档 → {键: [排序后的值]}。variants 与 multipart 取并集。"""
    props = {}
    for variant in (doc.get('variants') or {}):
        if '=' not in variant:
            continue
        for pair in variant.split(','):
            key, sep, value = pair.partition('=')
            if sep:
                props.setdefault(key, set()).update(split_values(value))
    for part in (doc.get('multipart') or []):
        add_condition(props, part.get('when'))
    return {key: sorted(values) for key, values in sorted(props.items())}


def build(jar_path):
    """→ (blocks {name: {keys}}, sha256, 解析失败清单)。"""
    with open(jar_path, 'rb') as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    archive = zipfile.ZipFile(jar_path)
    entries = sorted(name for name in archive.namelist()
                     if name.startswith(BLOCKSTATE_PREFIX) and name.endswith('.json'))
    blocks, failed = {}, []
    for entry in entries:
        short = entry[len(BLOCKSTATE_PREFIX):-len('.json')]
        full = BLOCK_NAMESPACE + short
        try:
            doc = json.loads(archive.read(entry))
        except (json.JSONDecodeError, KeyError) as error:
            failed.append((full, str(error)))
            continue
        keys = properties_of(doc)
        if keys:  # 无属性方块（石头/泥土…）也记录，keys 为空
            blocks[full] = {'keys': keys}
        else:
            blocks[full] = {'keys': {}}
    return blocks, digest, failed


def document(blocks, digest, jar_path, failed):
    keys = {}
    for name, block in blocks.items():
        for key in block['keys']:
            keys.setdefault(key, []).append(name)
    stats = {
        'blocks': len(blocks),
        'blocksWithStates': sum(1 for block in blocks.values() if block['keys']),
        'keys': len(keys),
        'keyValues': sum(len(values) for block in blocks.values() for values in block['keys'].values()),
    }
    return {
        'version': 1,
        'note': 'Java 方块状态空间（只读证据，由 tools/blockmap/java_space.py 从客户端 jar 的 '
                'assets/minecraft/blockstates/*.json 提取；不含 Mojang 原始数据，只含键/值域摘要）',
        'sources': {'jar': os.path.basename(jar_path), 'sha256': digest},
        'stats': stats,
        'failed': failed,
        'blocks': {name: blocks[name] for name in sorted(blocks)},
        'keyBlocks': {key: sorted(names) for key, names in sorted(keys.items())},
    }


def main():
    parser = argparse.ArgumentParser(description='从 Java jar 提取方块状态空间')
    parser.add_argument('--jar', default=paths.java_jar() or '',
                        help='客户端 jar（默认环境变量 STRUCTGEN_JAVA_JAR）')
    parser.add_argument('--out', default=os.path.join(paths.require_blockmap_root(), OUT_NAME))
    parser.add_argument('--check', action='store_true', help='只与现有文件比对，不写盘')
    args = parser.parse_args()
    if not args.jar or not os.path.isfile(args.jar):
        print('找不到 Java jar：用 --jar 或环境变量 STRUCTGEN_JAVA_JAR 指定', file=sys.stderr)
        return 2
    blocks, digest, failed = build(args.jar)
    doc = document(blocks, digest, args.jar, failed)
    text = json.dumps(doc, ensure_ascii=False, indent=1) + '\n'
    print('Java 方块 %d 个 | 有状态 %d | 状态键 %d | 键值对 %d | 解析失败 %d'
          % (doc['stats']['blocks'], doc['stats']['blocksWithStates'], doc['stats']['keys'],
             doc['stats']['keyValues'], len(failed)))
    if args.check:
        if not os.path.isfile(args.out):
            print('没有现有文件可比对：%s' % args.out, file=sys.stderr)
            return 1
        current = open(args.out, encoding='utf-8').read()
        if current != text:
            print('现有 java_space.json 与 jar 不一致（需要重新生成）', file=sys.stderr)
            return 1
        print('现有 java_space.json 与 jar 一致（幂等）')
        return 0
    open(args.out, 'w', encoding='utf-8', newline='\n').write(text)
    print('已写出 %s' % args.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())

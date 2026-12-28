#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""映射表路径解析（与 C++ `structures::blockmapDir()` 同序）。

## 为什么要有它

表在 **`mods/StructGen/data/blockmap/`**（结构数据层的自建知识：Java 名/状态 → Bedrock 名/状态）。
读表的人有三类：StructGen 自己的工具、Rupina 的转换器（`tools/nbt2pack.py`）、C++
消费者（`StructGen::BlockMap` / `ObservedStates`）。三类必须**按同一个顺序**找表，
否则会出现「转换器读新表、运行期读旧表」这种静默漂移。

顺序（§2 of docs/MAPPING.md）：

1. 环境变量 `STRUCTGEN_BLOCKMAP_DIR` —— 测试/CI 用；**给了就必须可读**，读不到直接报错（不静默回落）；
2. `mods/StructGen/data/blockmap` —— 工作区形态（本文件所在的仓库布局）；
3. `mods/Rupina/packs/structures` —— 迁移前旧布局，只读兜底（2026-11-25 已清空映射 JSON）；
4. `packs/structures` —— 部署形态兜底。

找不到任何一份 → `blockmap_root()` 返回 None；调用方必须显式降级（只写方块名，不写状态），
不许拿空表当「没有规则」。

## 另一类路径

模板产物（`.bin` / `worldgen.json`）仍在 `mods/Rupina/packs/structures`（StructGen 不持有产物），
由 `pack_root()` 解析；世界库、exe、官方模板库由 `world_db()/server_exe()/template_root()` 解析。
"""
import os
import json

BLOCKMAP_ENV = 'STRUCTGEN_BLOCKMAP_DIR'
PROFILE_ENV = 'STRUCTGEN_PROFILE'
STRUCTGEN_J2B_ENV = 'STRUCTGEN_J2B'
LEGACY_J2B_ENV = 'RUPINA_J2B'


def tool_dir():
    """本文件所在目录（mods/StructGen/tools/blockmap）。"""
    return os.path.dirname(os.path.abspath(__file__))


def structgen_root():
    """mods/StructGen。"""
    return os.path.dirname(os.path.dirname(tool_dir()))


def mods_root():
    """mods。"""
    return os.path.dirname(structgen_root())


def workspace_root():
    """工作区根（E:/111FWQ/xb26.60.x）。"""
    return os.path.dirname(mods_root())


def _first_dir(candidates):
    for candidate in candidates:
        if candidate and os.path.isdir(candidate):
            return candidate
    return None


def profile_name():
    """版本档名（STRUCTGEN_PROFILE）；空 = 默认档。"""
    return os.environ.get(PROFILE_ENV, '').strip()


def _profile_root(base, name):
    """按 data/blockmap/profiles.json 解析版本档目录；找不到时抛 SystemExit。"""
    path = os.path.join(base, 'profiles.json')
    if not os.path.isfile(path):
        return base  # 老数据根没有 profiles.json：按默认档继续
    try:
        with open(path, encoding='utf-8') as stream:
            doc = json.load(stream)
    except (OSError, ValueError) as error:
        raise SystemExit('profiles.json 解析失败：%s（%s）' % (path, error))
    entry = (doc.get('profiles') or {}).get(name)
    if entry is None:
        raise SystemExit('版本档 %s 不在 %s' % (name, path))
    root = entry.get('root', os.path.join('profiles', name)) if isinstance(entry, dict) else os.path.join('profiles', name)
    resolved = os.path.normpath(os.path.join(base, root))
    if not os.path.isdir(resolved) or not os.path.isfile(os.path.join(resolved, 'blockmap.json')):
        raise SystemExit('版本档 %s 指向的目录缺 blockmap.json：%s' % (name, resolved))
    return resolved


def blockmap_root():
    """映射表数据根；None = 不可用（调用方必须降级）。"""
    env = os.environ.get(BLOCKMAP_ENV, '').strip()
    if env:
        if not os.path.isdir(env):
            raise SystemExit('%s 指向的目录不存在：%s' % (BLOCKMAP_ENV, env))
        return env
    base = _first_dir((
        os.path.join(structgen_root(), 'data', 'blockmap'),
        os.path.join(mods_root(), 'Rupina', 'packs', 'structures'),
        os.path.join(os.getcwd(), 'packs', 'structures'),
    ))
    name = profile_name()
    if base and name:
        return _profile_root(base, name)
    return base


def require_blockmap_root():
    """同 `blockmap_root()`，但找不到就退出（工具用；运行期 C++ 用降级，不退出）。"""
    root = blockmap_root()
    if root is None:
        raise SystemExit('找不到映射表目录（试过 %s / mods/StructGen/data/blockmap / packs/structures）'
                         % BLOCKMAP_ENV)
    return root


def pack_root():
    """模板产物根（`.bin` / worldgen.json / biome_tags.json）；None = 不可用。"""
    return _first_dir((
        os.path.join(mods_root(), 'Rupina', 'packs', 'structures'),
        os.path.join(os.getcwd(), 'packs', 'structures'),
    ))


def world_db(name='RupinaTec'):
    """某世界的 LevelDB 目录（只读）。"""
    return os.path.join(workspace_root(), 'worlds', name, 'db')


def server_exe():
    """BDS 二进制（NUL 串表证据源）。"""
    return os.path.join(workspace_root(), 'bedrock_server_mod.exe')


def template_root():
    """官方对照模板库（Java 格式，仅名字证据）。"""
    return os.path.join(workspace_root(), '.testserver', 'behavior_packs')


def java_jar():
    """Java 客户端 jar（`assets/minecraft/blockstates/*.json` 的来源）；未设置 `STRUCTGEN_JAVA_JAR` 时返回空。"""
    return os.environ.get('STRUCTGEN_JAVA_JAR', '').strip()


def j2b_table():
    """McSTools j2b 表路径（仓库外，不入库）；未设置返回空。"""
    return (os.environ.get(STRUCTGEN_J2B_ENV, '').strip()
            or os.environ.get(LEGACY_J2B_ENV, '').strip())

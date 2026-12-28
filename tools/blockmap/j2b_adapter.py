#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""转换期第二证据的适配层（McSTools j2b 表；Chunker 白名单另由 `blockmap_rules.py` 合并）。

McSTools `bedrock_blocks_j2b.json` 的适配层（Java 状态 → Bedrock 1.26.60 状态值）。

## 分工（2026-11-23 拍板）

- **方块名**：永远用 `packs/structures/blockmap.json` 的 `nameMap`（408 条，对 BDS 1.26.60 实测过）。
  j2b 的名字是 1.20 时代词表（`granite→stone[stone_type]`、`oak_planks→planks[wood_type]`、
  `white_terracotta→stained_hardened_clay[color]`、`note_block→noteblock`），直接采用会退化成错误方块。
- **状态值**：用 j2b。它和我们 D44 已验的族映射逐键一致 1831/1873 = 97.76%，可以当"未实测值"的
  权威来源 —— 但必须先翻译到 1.26.60 的键名，并按 1.26.60 的状态模型过滤。

## 翻译规则（三层，全部有据）

1. **名字已编码的键**直接丢：`wall_block_type`/`wood_type`/`stone_type`/`color`/`*_leaf_type` …
   —— 我们的方块名已经表达了它们（`mossy_cobblestone_wall` vs `cobblestone_wall[wall_block_type=]`）。
2. **键名重命名**（只在目标方块模型没有旧键、且新键存在时）：
   - `direction` → `minecraft:cardinal_direction`：数值→方位的对应**逐方块从 j2b 自己推导**
     （j2b 条目同时带 Java `facing` 和 Bedrock `direction`；不同族编号不同：门 0=east、活板门 0=east、
     床/铁砧 0=south，所以不能写死一张全局表）。
   - `top_slot_bit` → `minecraft:vertical_half`：`true→top`、`false→bottom`。
3. **硬门**：翻译后的键 ∈ 该方块模型，且值 ∈ domain（exe 词表；`true/false` 与 `0/1` 视为同义）。
   不看 `observed` —— 这正是"j2b 命中不再受实测门限制"的落点。

模型来自 `packs/structures/bedrock_states.json`：方块不在表里 = 没有 1.26.60 模型可核对 → 一律不写状态
（调用方回落到 observed 门，见 `blockmap_rules.Rules.map`）。
"""
import collections
import json
import os

# 名字已编码的 Bedrock 旧键：1.20 用"一个方块 + 变体状态"，1.26.60 已拆成独立方块名。
NAME_ENCODED = frozenset((
    'wall_block_type', 'wood_type', 'stone_type', 'stone_slab_type', 'stone_slab_type_2',
    'sand_stone_type', 'stone_brick_type', 'dirt_type', 'chisel_type', 'double_plant_type',
    'flower_type', 'tall_grass_type', 'old_leaf_type', 'new_leaf_type', 'huge_mushroom_bits',
    'coral_color', 'monster_egg_stone_type', 'prismarine_block_type', 'sand_type', 'sponge_type',
    'stripped_bit', 'deprecated', 'color',
))
# 数值 → 方位（只在目标模型用 minecraft:cardinal_direction 时按块推导，见 _build_direction_maps）
FACINGS = ('north', 'south', 'east', 'west')
BOOL_ALIASES = {'true': '1', 'false': '0', '1': 'true', '0': 'false'}
# 保守例外（2026-11-23 拍板）：这些方块本轮不用 j2b 值，回落到 observed 门。
#   ladder     —— 客户端报错（'Ladder'）的正主：j2b 会给 facing_direction=2..5，而 observed 只有 0，
#                 真机确认前一个状态都不写（转成 observed 后实际输出 = 只有方块名）。
#   wall_torch —— j2b 把 facing 反相（west→east），我们的族规则是同相，1.26.60 又没有实测样本可判；
#                 359 个体素，风险大于收益，本轮维持"不带状态"。
EXCLUDED = {'minecraft:ladder': '客户端报错样本，待真机确认', 'minecraft:wall_torch': 'j2b 与我们反相，无实测可判'}


def parse_state(text):
    if '[' not in text:
        return text, {}
    name, rest = text.split('[', 1)
    body = rest[:-1]
    states = {}
    if body:
        for pair in body.split(','):
            key, sep, value = pair.partition('=')
            if sep:
                states[key] = value
    return name, states


def render_state(name, states):
    if not states:
        return name
    return '%s[%s]' % (name, ','.join('%s=%s' % (k, states[k]) for k in sorted(states)))


class Adapter:
    """j2b 表 → 1.26.60 可写的状态键值。一次加载，进程内只读。"""

    def __init__(self, path):
        raw = json.load(open(path, encoding='utf-8'))
        self.table = {}
        for key, value in raw.items():
            name, states = parse_state(key)
            self.table[render_state(name, states)] = value
        self.direction = self._build_direction_maps(raw)
        self.stats = collections.Counter()

    @staticmethod
    def _build_direction_maps(raw):
        """Bedrock 方块名 → {direction 数值: Java facing}；逐方块从表自己推导（不写死全局表）。"""
        maps = {}
        for key, value in raw.items():
            jname, jstates = parse_state(value)
            if 'direction' not in jstates:
                continue
            _, java = parse_state(key)
            facing = java.get('facing')
            if facing in FACINGS:
                maps.setdefault(jname, {})[jstates['direction']] = facing
        return maps

    def states_for(self, java_state, bedrock_name, model):
        """Java 状态串 → {1.26.60 键: 值}；None = 表里没有这一条（或该方块在保守例外表里）。"""
        name, states = parse_state(java_state)
        # 源名也须检查；wall_torch 改名为 torch 后仍不能借 j2b 猜墙挂朝向。
        if name in EXCLUDED or bedrock_name in EXCLUDED:
            self.stats['excluded'] += 1
            return None
        hit = self.table.get(render_state(name, states))
        if hit is None:
            self.stats['miss-' + name] += 1
            return None
        jname, jstates = parse_state(hit)
        out = {}
        for key, value in jstates.items():
            self._translate(jname, key, value, model, out)
        return out

    def _translate(self, jname, key, value, model, out):
        if key in NAME_ENCODED:
            self.stats['drop-name-encoded'] += 1
            return
        target = key
        if key not in model:
            if key == 'direction' and 'minecraft:cardinal_direction' in model:
                value = self.direction.get(jname, {}).get(str(value))
                if value is None:
                    self.stats['drop-direction'] += 1
                    return
                target = 'minecraft:cardinal_direction'
            elif key == 'top_slot_bit' and 'minecraft:vertical_half' in model:
                target = 'minecraft:vertical_half'
                value = 'top' if str(value).lower() in ('1', 'true') else 'bottom'
            else:
                self.stats['drop-key-' + key] += 1
                return
        fitted = self._fit(target, value, model[target])
        if fitted is not None:
            out[target] = fitted

    def _fit(self, key, value, spec):
        """值归一到模型 word 表；不在 domain → None（调用方丢键）。"""
        domain = spec.get('domain') or []
        if not domain or value in domain:
            return value
        alias = BOOL_ALIASES.get(str(value).lower())
        if alias is not None and alias in domain:
            return alias
        self.stats['drop-value-' + key] += 1
        return None

    def summary(self):
        return {key: value for key, value in self.stats.items() if value}


def report_lines(report, model):
    """report.txt 的"状态来源"一节：j2b / observed 兜底 / 无状态，并按族拆 j2b 贡献。"""
    src = report.get('source') or {}
    j2b_entries, obs_entries = src.get('j2bEntries', 0), src.get('observedEntries', 0)
    name_only = src.get('nameOnlyEntries', 0)
    total = max(1, j2b_entries + obs_entries + name_only)
    lines = ['', '## 状态来源（j2b / observed 兜底 / 无状态）',
             '  %s' % (src.get('note') or 'j2b 未启用'),
             '  调色板条目：j2b 命中 %d（%.2f%%）/ observed 兜底 %d（%.2f%%）/ 无状态 %d（%.2f%%）'
             % (j2b_entries, 100.0 * j2b_entries / total, obs_entries, 100.0 * obs_entries / total,
                name_only, 100.0 * name_only / total),
             '  状态键值：j2b %d 个 / observed %d 个'
             % (src.get('j2bValues', 0), src.get('observedValues', 0)),
             '  保守例外（不用 j2b，回落 observed）：%s'
             % ('、'.join('%s（%s）' % item for item in sorted(EXCLUDED.items())) or '无')]
    families = collections.Counter()
    for pair in report.get('j2bKeys', {}):
        name = pair.partition('.')[0]
        family = ((model.get(name) or {}).get('family')) or '（无族）'
        families[family] += report['j2bKeys'][pair]
    lines += ['  j2b 键值按族（前 20）：']
    for family, count in families.most_common(20):
        lines.append('    %-18s %5d' % (family, count))
    return lines


def write_allowlist(report, out, model):
    """写 `j2b_states.json`：运行期实测门的第二证据源（只含真正写出的 j2b 键值）。

    运行期不读 24135 条的 j2b 表，只读这张派生出来的白名单（`ObservedStates::gate` 用）。
    """
    allow = {}
    for name, key, value in report.get('j2bPairs', ()):
        allow.setdefault(name, {}).setdefault(key, set()).add(value)
    doc = {'version': 1,
           'note': 'tools/nbt2pack.py 生成的第二证据白名单：这些 (方块, 键, 值) 由 McSTools j2b 表'
                   '或 Chunker/1.26.20 表确认，运行期实测门按它放行；不是 observed，不要手改。',
           'blocks': {name: {key: sorted(values) for key, values in sorted(keys.items())}
                      for name, keys in sorted(allow.items())}}
    with open(os.path.join(out, 'j2b_states.json'), 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
        fh.write('\n')
    return len(allow), sum(len(keys) for keys in allow.values())

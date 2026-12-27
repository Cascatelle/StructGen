#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Java 方块状态串 → Bedrock 方块状态串（Python 侧唯一实现，与 C++ BlockMap 同规则）。

规则来源与优先级（固定）：
  1. `blockmap.json` 的 nameMap / filter / connectors / drop：Java 名 → Bedrock 名；
  2. `state_families.json` 的 nameOverrides：名字随状态变（半砖 `type=double` → `*_double_slab`）；
  3. `state_families.json` 的 families：按名字后缀匹配方块族，套用 Java 键/值 → Bedrock 键/值；
  4. `blockmap.json` 的 states：单方块规则（老格式，族规则优先）；
  5. `state_families.json` 的 global：全局键映射/丢弃（axis→pillar_axis 等）；
  6. **实测门**（`bedrock_states.json` 的 `observed`）：唯一允许写出的状态值必须被 BDS 写库实测见过。

实测门（2026-11-23 起；本文件唯一出口，`gate_states`）：
  · 值 ∈ 该方块的 observed 列表        → 输出
  · 值 ∈ domain 但不在 observed        → 丢该键
  · 键不在 bedrock_states.json 里      → 丢该键
  · 方块在表里但 states 为空           → 丢该方块的全部键（只写方块名）
  · 方块不在表里                       → 丢该方块的全部键（键无从核对 = 未实测）
一句话：**没实测见过的状态值，一律不写。**

为什么必须这样：BDS 的 `tryGetFromRegistry(name, states)` 对不认识的键是**宽容的**（实测：Java 键
`facing/half/shape` 的楼梯落库后是 Bedrock 默认状态，既没失败也没报错）。给错值 → 客户端进服报
"出错了…搜索 'Ladder'"；不给值 → 客户端用默认状态，不会崩。所以不能靠运行期失败兜底。

三种来源（`RUPINA_STRUCT_STATES`，2026-11-23 起）：
  · `j2b`（默认）—— 先查 McSTools 的 Java→Bedrock 表（`tools/j2b_adapter.py`）：命中且我们能核对
    （键 ∈ 1.26.60 模型、值 ∈ domain）→ 不写进实测门，直接落；其余键仍走实测门兜底；
  · `observed`    —— 旧行为，只有实测门；
  · `off`         —— 完全不写任何状态，只写方块名。
  表路径由 `RUPINA_J2B`（环境变量）给；未设置/文件不存在 → `j2b` 自动退回 `observed`（报告里会写明）。

额外证据（可选）：`chunker_states.json` 是 Tessera/Chunker 表在「现有族规则也会产出同一键值」时
写下的白名单（`tools/blockmap/chunker_import.py` 生成）。它和 j2b 一样只放行已有输出里的
逐键值项，不改变族规则；文件不存在时没有影响。

总开关（便于真机二分）：环境变量 `RUPINA_STRUCT_STATES=off` → 完全不写任何状态，只写方块名。
"""
import json
import os

try:  # 包内直接跑（同目录）；被 Rupina 的 nbt2pack 拉起时也在 sys.path 里
    import paths
except ImportError:  # pragma: no cover - 理论上不会发生：paths.py 与本文件同目录
    paths = None

STATE_KEYS = ('name', 'bedrock', 'states', 'dropped', 'kind')
STATES_ENV = 'RUPINA_STRUCT_STATES'
STATES_OFF = 'off'
STATES_OBSERVED = 'observed'
STATES_J2B = 'j2b'
J2B_ENV = 'RUPINA_J2B'
CHUNKER_FILE = 'chunker_states.json'
# 丢键原因（统计用；顺序即报告顺序）
REASON_SWITCH = 'switch-off'          # RUPINA_STRUCT_STATES=off
REASON_NO_BLOCK = 'no-block'          # 方块不在 bedrock_states.json
REASON_NO_STATES = 'no-states'        # 方块在表里，states 为空
REASON_NO_KEY = 'unknown-key'         # 键不在该方块的状态模型里
REASON_NO_OBSERVED = 'no-observed'    # 键在模型里，但没有任何实测值
REASON_VALUE = 'value-not-observed'   # 值不在实测值域里
REASON_ORDER = (REASON_VALUE, REASON_NO_OBSERVED, REASON_NO_KEY, REASON_NO_STATES, REASON_NO_BLOCK,
                REASON_SWITCH)


def states_mode():
    """'off' / 'observed' / 'j2b'（默认 j2b：表可用就用表，否则内部退回 observed）。"""
    raw = os.environ.get(STATES_ENV, '').strip().lower()
    if raw == STATES_OFF:
        return STATES_OFF
    if raw == STATES_OBSERVED:
        return STATES_OBSERVED
    return STATES_J2B


def states_disabled():
    """总开关：RUPINA_STRUCT_STATES=off → 只写方块名，不写任何状态。"""
    return states_mode() == STATES_OFF


def parse_state(text):
    """'minecraft:x[a=b,c=d]' → (name, {key: value})；不合法抛 ValueError。"""
    if '[' not in text:
        return text, {}
    name, rest = text.split('[', 1)
    if not rest.endswith(']'):
        raise ValueError('状态串不闭合：%s' % text)
    states = {}
    body = rest[:-1]
    if body:
        for pair in body.split(','):
            key, sep, value = pair.partition('=')
            if not sep or not key or not value:
                raise ValueError('状态项不合法：%s' % pair)
            states[key] = value
    return name, states


def render_state(name, states):
    if not states:
        return name
    return '%s[%s]' % (name, ','.join('%s=%s' % (k, states[k]) for k in sorted(states)))


def suffix_of(name):
    return name.split(':', 1)[-1]


class Rules:
    def __init__(self, root):
        self.root = root
        self.doc = json.load(open(os.path.join(root, 'blockmap.json'), encoding='utf-8'))
        self.families_doc = json.load(open(os.path.join(root, 'state_families.json'), encoding='utf-8'))
        self.truth = json.load(open(os.path.join(root, 'bedrock_states.json'), encoding='utf-8'))
        self.names = {key: value[0] if isinstance(value, list) else value
                      for key, value in self.doc['nameMap'].items()}
        self.filter = set(self.doc.get('filter', []))
        self.drop = set(self.doc.get('drop', []))
        self.connectors = set(self.doc.get('connectors', []))
        self.legacy = self.doc.get('states', {})
        self.families = list(self.families_doc['families'].items())
        self.global_map = self.families_doc.get('global', {})
        self.overrides = self.families_doc.get('nameOverrides', {})
        self.blocks = self.truth['blocks']
        self.mode = states_mode()
        self.adapter = None
        self.chunker = self._load_chunker(root)
        self.j2b_note = '未启用（RUPINA_STRUCT_STATES=observed）'
        if self.mode == STATES_J2B:
            # 表路径统一走 paths.j2b_table()：STRUCTGEN_J2B 优先，兼容旧 RUPINA_J2B。
            path = (paths.j2b_table() if paths is not None else os.environ.get(J2B_ENV, '').strip())
            if path and os.path.isfile(path):
                from j2b_adapter import Adapter   # 延迟导入：observed 模式不碰这张表
                self.adapter = Adapter(path)
                self.j2b_note = 'j2b 表已加载（%s）' % path
            else:
                self.mode = STATES_OBSERVED
                self.j2b_note = 'RUPINA_J2B 未设置或文件不存在 → 退回 observed'

    @staticmethod
    def _load_chunker(root):
        """可选白名单：{Bedrock 名: {键: {值}}}；缺失或坏档 = 没有这项证据。"""
        path = os.path.join(root, CHUNKER_FILE)
        if not os.path.isfile(path):
            return {}
        try:
            doc = json.load(open(path, encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        return {name: {key: {str(value) for value in values}
                       for key, values in (keys or {}).items()}
                for name, keys in (doc.get('blocks') or {}).items()}

    # ── 名字 ────────────────────────────────────────────────────────────────
    def family_of(self, name):
        short = suffix_of(name)
        for family_name, family in self.families:
            for pattern in family.get('match', []):
                if pattern.startswith('*') and short.endswith(pattern[1:]):
                    return family_name, family
                if pattern.endswith('*') and short.startswith(pattern[:-1]):
                    return family_name, family
                if short == pattern:
                    return family_name, family
        return None, None

    def double_slab_name(self, name):
        """双半砖：Bedrock 是独立方块。`*_slab` → `*_double_slab`，切铜铜砖插在 cut 前。"""
        if name in self.overrides:
            return self.overrides[name]['name']
        short = suffix_of(name)
        if 'cut_copper_slab' in short:
            return name.replace('cut_copper_slab', 'double_cut_copper_slab')
        if short.endswith('_slab'):
            return name[:-len('_slab')] + '_double_slab'
        return name

    # ── 实测门（唯一的状态出口）──────────────────────────────────────────────
    def observed_map(self, bedrock_name):
        """Bedrock 名 → {状态键: 实测值元组}；None = 该方块不在真实状态空间表里。

        键在但没有任何 `observed` 的，值记为空元组（= 该键本身没被实测过）。
        """
        block = self.blocks.get(bedrock_name)
        if block is None:
            return None
        return {key: tuple(spec.get('observed') or ())
                for key, spec in (block.get('states') or {}).items()}

    def gate_states(self, bedrock_name, out):
        """按 `bedrock_states.json` 的 observed 过滤 `out`（原地改），返回 [(被丢弃的键, 原因)]。"""
        gated = []
        for key in sorted(out):
            reason = self._gate_reason(bedrock_name, key, out[key])
            if reason is None:
                continue
            gated.append((key, reason))
            del out[key]
        return gated

    def _gate_reason(self, bedrock_name, key, value):
        """None = 可以写；否则返回丢键原因。"""
        if states_disabled():
            return REASON_SWITCH
        model = self.observed_map(bedrock_name)
        if model is None:
            return REASON_NO_BLOCK
        if not model:
            return REASON_NO_STATES
        if key not in model:
            return REASON_NO_KEY
        if not model[key]:
            return REASON_NO_OBSERVED
        if value not in model[key]:
            return REASON_VALUE
        return None

    def _map_family(self, family, java_states, out, dropped):
        spec = family.get('java', {})
        out.update({key: str(value) for key, value in family.get('add', {}).items()})
        for key, value in java_states.items():
            rule = spec.get(key)
            if rule is None:
                self._apply_global(key, value, out, dropped)
                continue
            if rule.get('drop'):
                dropped.append(key)
                continue
            target = rule.get('to', key)
            if 'map' in rule:
                if value not in rule['map']:
                    dropped.append(key)
                    continue
                value = str(rule['map'][value])
            out[target] = self._typed(rule, value)

    def _apply_global(self, key, value, out, dropped):
        rule = self.global_map.get(key)
        if rule is None:
            dropped.append(key)
            return
        if rule.get('drop'):
            dropped.append(key)
            return
        target = rule.get('to', key)
        # global 也支持值映射（与族规则同语义，C++ BlockMap::applyGlobal 同源）：
        # 没列在 map 里的值 → 丢键，不猜。
        if 'map' in rule:
            if value not in rule['map']:
                dropped.append(key)
                return
            out[target] = str(rule['map'][value])
            return
        out[target] = self._typed(rule, value)

    @staticmethod
    def _typed(rule, value):
        kind = rule.get('type', 'string')
        if kind == 'bool':
            return '1' if str(value).lower() in ('1', 'true') else '0'
        if kind == 'int':
            try:
                return str(int(value))
            except ValueError:
                return value
        return value

    def _map_legacy(self, rule, java_states, out, dropped):
        derived = {}
        for cond in rule.get('when', []):
            if java_states.get(cond['key']) == cond['is']:
                derived.update(cond['set'])
        for key, value in java_states.items():
            rename = rule.get('rename', {}).get(key)
            if rename is None:
                out[key] = value
                continue
            target, values = rename[0], rename[1]
            if value in values:
                out[target] = values[value]
            else:
                dropped.append(key)
        out.update({k: str(v) for k, v in rule.get('add', {}).items()})
        out.update(derived)
        for key in rule.get('drop', []):
            out.pop(key, None)
            dropped.append(key)

    def state_model(self, bedrock_name):
        """该方块在 1.26.60 实测表里的状态模型（{键: spec}）；方块不在表里 → 空（j2b 不给状态）。"""
        block = self.blocks.get(bedrock_name)
        return (block or {}).get('states') or {}

    def _merge_j2b(self, java_state, bedrock, out):
        """把 j2b 命中项并进 `out`，返回 j2b 键集合（这些键不过实测门，见文件头三种来源）。"""
        if self.adapter is None:
            return set()
        states = self.adapter.states_for(java_state, bedrock, self.state_model(bedrock))
        if not states:
            return set()
        out.update(states)   # j2b 值覆盖族映射的同一个键（表是验证过的转换，以它为准）
        return set(states)

    def _merge_chunker(self, bedrock, out):
        """Chunker 白名单只确认 `out` 里已有的键值，不新增键、不改值。"""
        allowed = self.chunker.get(bedrock)
        if not allowed:
            return set()
        return {key for key, value in out.items() if value in allowed.get(key, ())}

    def map(self, java_state):
        """返回 {'kind','name','states','dropped','gated','j2b'}；kind ∈ ok/filter/drop/connector/unmapped。

        `dropped` = 因 Bedrock 没有对应状态而被丢的 Java 键（老语义）；
        `gated`  = 因"未实测"被丢的 Bedrock 键 [(键, 原因)]（实测门记账）；
        `j2b`    = 由 McSTools 表确认、**不经过**实测门的键。
        """
        name, java_states = parse_state(java_state)
        result = {'kind': 'ok', 'name': '', 'states': {}, 'dropped': [], 'gated': [], 'j2b': []}
        if name in self.drop:
            result['kind'] = 'drop'
            return result
        if name in self.filter:
            result['kind'] = 'filter'
            return result
        if name in self.connectors:
            result['kind'] = 'connector'
            return result
        if name not in self.names:
            result['kind'] = 'unmapped'
            return result
        bedrock = self.names[name]
        if java_states.get('type') == 'double' and (name in self.overrides or suffix_of(name).endswith('_slab')):
            bedrock = self.double_slab_name(name)
            result['dropped'] = list(java_states.keys())
            result['name'] = bedrock
            return result
        out, dropped = {}, []
        family_name, family = self.family_of(name)
        if family is not None:
            self._map_family(family, java_states, out, dropped)
        elif name in self.legacy:
            self._map_legacy(self.legacy[name], java_states, out, dropped)
        else:
            for key, value in java_states.items():
                self._apply_global(key, value, out, dropped)
        j2b_keys = self._merge_j2b(java_state, bedrock, out)
        evidence_keys = j2b_keys | self._merge_chunker(bedrock, out)
        observed_only = {key: value for key, value in out.items() if key not in evidence_keys}
        result['gated'] = self.gate_states(bedrock, observed_only)
        states = {key: value for key, value in out.items() if key in evidence_keys}
        states.update(observed_only)
        result['name'] = bedrock
        result['states'] = states
        result['dropped'] = dropped
        result['j2b'] = sorted(evidence_keys)
        return result

    def map_string(self, java_state):
        result = self.map(java_state)
        return render_state(result['name'], result['states']), result['kind'], result['dropped']

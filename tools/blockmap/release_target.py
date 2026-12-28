"""源态和 Bedrock 目标独立维护。官方版本限制输入，Chunker 同目标候选不冒充 BDS 回读。"""
from collections import defaultdict
import hashlib
from pathlib import Path
import re
import zlib

from blockmap_rules import parse_state, render_state
from release_domains import read

WATER = 'minecraft:water[liquid_depth=0]'
RAILS = {'minecraft:rail': 'rail', 'minecraft:powered_rail': 'rail_powered',
         'minecraft:detector_rail': 'rail_powered', 'minecraft:activator_rail': 'rail_powered'}
FIRST_FLAT = 1519  # Java 1.13，旧数字 ID 先转该代状态名称。
TNT_CHANGE = 1628  # 1.13.1 恢复 unstable 位；旧数字 TNT 元数据包含该位。


def normalized_states(text):
    _, states = parse_state('x[' + text + ']')
    water = states.pop('waterlogged', 'false')
    if water not in ('true', 'false'):
        raise ValueError('附加水层值域错误')
    flags = {'true': '1', 'false': '0'}
    return {k: flags.get(v, v) for k, v in states.items()}, water == 'true'


def load_candidates(root, target):
    spec = read(root / 'release_targets.json')['targets'][target]
    if spec['bedrock'] != target or not re.fullmatch(r'\d+\.\d+\.\d+', target):
        raise ValueError('目标版本标识冲突')
    file = (root / spec['candidate']).resolve()
    if not file.is_relative_to(root.resolve()):
        raise ValueError('候选文件必须在映射目录中')
    data = zlib.decompress(file.read_bytes())
    if hashlib.sha256(data).hexdigest() != spec['sha256']:
        raise ValueError('候选文件未通过锁定摘要校验')
    lines = data.decode('utf-8').splitlines()
    if '# Target Bedrock version: ' + target not in lines[:8]:
        raise ValueError('候选表与请求的 Bedrock 目标不符')
    rows = defaultdict(list)
    for line in lines:
        if not line or line.startswith('#'):
            continue
        minimum, name, props, block, state = line.split('\t')
        values, water = normalized_states(state)
        source = name + ('[' + props + ']' if props else '')
        rows[source].append((int(minimum), render_state(block, values), WATER if water else ''))
    for key, variants in rows.items():
        variants.sort(reverse=True)
        if len({v[0] for v in variants}) != len(variants):
            raise ValueError('重复的源版本/源态：' + key)
    return rows


class Target:
    def __init__(self, root, version):
        self.version = version
        self.rows = load_candidates(root, version)
        spec = read(root / 'release_targets.json')['targets'][version]
        folder = (root / spec['rules']).resolve()
        if not folder.is_relative_to(root.resolve()):
            raise ValueError('目标档路径越界')
        rules = read(folder / 'blockmap.json')
        self.names = rules['nameMap']
        self.skip = set(rules['filter'] + rules['connectors'])
        self.drop = set(rules['drop'])
        self.families = read(folder / 'state_families.json')['families']
        self.truth = read(folder / 'bedrock_states.json')['blocks']

    def rail(self, name, props):
        family = self.families[RAILS[name]]
        target = self.names[name]
        target = target[0] if isinstance(target, list) else target
        result = {}
        for key, spec in family['java'].items():
            if spec.get('drop'):
                continue
            field = spec['to']
            value = str(spec['map'][props[key]])
            if value not in self.truth[target]['states'][field]['observed']:
                raise ValueError(f'{target}: 铁轨字段未通过实测门 {field}={value}')
            result[field] = value
        water = WATER if props.get('waterlogged') == 'true' else ''
        return render_state(target, result), water, 'rail'

    def translate(self, name, props, dv, flag):
        if name in self.skip:
            return '', '', 'filtered'
        if name in self.drop:
            return '', '', 'dropped'
        if name in RAILS:
            return self.rail(name, props)
        if name == 'minecraft:moving_piston':
            return '', '', 'context_required'
        old = flag in ('legacy', 'context')
        limit = (TNT_CHANGE if name == 'minecraft:tnt' else FIRST_FLAT) if old else dv
        candidates = self.rows.get(render_state(name, props), ())
        if old and not candidates and 'waterlogged' not in props:
            candidates = self.rows.get(render_state(name, dict(props, waterlogged='false')), ())
        for minimum, primary, extra in candidates:
            if minimum <= limit:
                # 即使目标主层折叠，水层也不能被省略。
                if props.get('waterlogged') == 'true' and not extra:
                    extra = WATER
                return primary, extra, 'candidate'
        return '', '', 'unmapped'

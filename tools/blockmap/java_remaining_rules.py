"""Java 26.3 → Bedrock 26.60 展台的附着面、苔藓、紫颂植物和藤蔓规则。"""

from collections.abc import Mapping


_NS = 'minecraft:'
_BOOL = {'false': '0', 'true': '1'}
_CARDINAL = {direction: direction for direction in ('north', 'south', 'west', 'east')}
# 旧 McSTools glow_lichen/sculk_vein 的单面与组合掩码；树脂团用同一基岩状态。
_FACE_MASK = {'down': 1, 'up': 2, 'south': 4, 'west': 8, 'north': 16, 'east': 32}
_MULTIFACE = frozenset(('glow_lichen', 'sculk_vein', 'resin_clump'))
_MOSS_SIDE = {'none': 'none', 'low': 'short', 'tall': 'tall'}
_HYDRATION = {str(i): str(i) for i in range(4)}
_VINE_AGE = {str(i): str(i) for i in range(26)}


def _pale_moss(target, props):
    bottom = props.get('bottom')
    if bottom not in _BOOL or any(props.get(side) not in _MOSS_SIDE for side in _CARDINAL):
        return None
    # Java bottom 为真即下半；基岩 upper_block_bit 表达反面。
    states = {f'pale_moss_carpet_side_{side}': _MOSS_SIDE[props[side]] for side in _CARDINAL}
    states['upper_block_bit'] = '0' if bottom == 'true' else '1'
    return target, states, {'bottom', *_CARDINAL}


def _cave_vines(short, props):
    berries = props.get('berries')
    if berries not in _BOOL:
        return None
    if short == 'cave_vines':
        age = _VINE_AGE.get(props.get('age'))
        if age is None:
            return None
        name = 'cave_vines_head_with_berries' if berries == 'true' else 'cave_vines'
        return _NS + name, {'growing_plant_age': age}, {'age', 'berries'}
    # Java 身段没有 age；无果沿用旧 j2b 的 0，有果采用 26.60 展台实测身段值 25。
    if berries == 'true':
        return _NS + 'cave_vines_body_with_berries', {'growing_plant_age': '25'}, {'berries'}
    return _NS + 'cave_vines', {'growing_plant_age': '0'}, {'berries'}


def translate(name: str, props: Mapping[str, str], target_name: str) -> tuple[str, dict[str, str], set[str]] | None:
    """返回 (主层方块名, 状态, 已表达 Java 键)，不推断缺失属性或处理水层。"""
    if not name.startswith(_NS) or not target_name.startswith(_NS):
        return None
    short = name[len(_NS):]
    if short in ('cave_vines', 'cave_vines_plant'):
        return _cave_vines(short, props)
    if target_name != name:
        return None
    if short in _MULTIFACE or short == 'chorus_plant':
        if any(props.get(face) not in _BOOL for face in _FACE_MASK):
            return None
        if short == 'chorus_plant':
            # 基岩 26.60 六个 connection 键与 Java 的六个同向连接一一对应。
            states = {f'minecraft:connection_{face}': _BOOL[props[face]] for face in _FACE_MASK}
        else:
            states = {'multi_face_direction_bits': str(sum(bit for face, bit in _FACE_MASK.items()
                                                            if props[face] == 'true'))}
        return target_name, states, set(_FACE_MASK)
    if short == 'pale_moss_carpet':
        return _pale_moss(target_name, props)
    if short == 'dried_ghast':
        facing = _CARDINAL.get(props.get('facing'))
        hydration = _HYDRATION.get(props.get('hydration'))
        if facing is not None and hydration is not None:
            return target_name, {'minecraft:cardinal_direction': facing, 'rehydration_level': hydration}, {
                'facing', 'hydration',
            }
    return None

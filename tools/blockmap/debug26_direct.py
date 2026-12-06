"""Java 26.3 展台的楼梯、墙、栅栏与潜影盒状态映射。"""
from blockmap_rules import render_state

DIRECTIONS = ('east', 'north', 'south', 'west')
STAIR_DIRECTION = {'east': '0', 'west': '1', 'south': '2', 'north': '3'}
FACING = {name: i for i, name in enumerate(('down', 'up', 'north', 'south', 'west', 'east'))}
WALL_HEIGHT = {'none': 'none', 'low': 'short', 'tall': 'tall'}
CORNERS = ('straight', 'inner_left', 'inner_right', 'outer_left', 'outer_right')
BOOL = {'true': '1', 'false': '0'}
WATER = 'minecraft:water[liquid_depth=0]'
# 26.60 保留了圆石楼梯的旧 ID；普通石头楼梯另有独立 ID。
# 两个目标在基岩回放中均出现，旧 j2b 的两类记录也明确区分材料。
STAIR_NAMES = {'minecraft:cobblestone_stairs': 'minecraft:stone_stairs',
               'minecraft:stone_stairs': 'minecraft:normal_stone_stairs'}


def family(name):
    if name == 'minecraft:shulker_box' or name.endswith('_shulker_box'):
        return 'shulker'
    for kind in ('stairs', 'wall', 'fence'):
        if name.endswith('_' + kind):
            return kind
    return None


def domains(kind):
    if kind == 'shulker':
        return {'facing': tuple(FACING)}
    if kind == 'stairs':
        return {'facing': DIRECTIONS, 'half': ('bottom', 'top'), 'shape': CORNERS, 'waterlogged': tuple(BOOL)}
    result = {d: tuple(WALL_HEIGHT if kind == 'wall' else BOOL) for d in DIRECTIONS}
    if kind == 'wall':
        result['up'] = tuple(BOOL)
    result['waterlogged'] = tuple(BOOL)
    return result


def convert_direct(name, props, names):
    kind = family(name)
    if name in ('minecraft:fire', 'minecraft:soul_fire'):
        return None, 'fire_deferred'
    if not kind:
        return None, 'no_direct_rule'
    spec = domains(kind)
    if not props.keys() == spec.keys() or any(props[k] not in values for k, values in spec.items()):
        return None, 'missing_or_unknown_java_properties'
    # 仅从维护的名字表取已知改名；未入表的新块以同名作为注册表待核验名称。
    target = names.get(name, name)
    states, face = {}, None
    if kind == 'shulker':
        target = 'minecraft:undyed_shulker_box' if name == 'minecraft:shulker_box' else name
        face = FACING[props['facing']]
    elif kind == 'stairs':
        target = STAIR_NAMES.get(name, target)
        shape = props['shape']
        states = {'weirdo_direction': STAIR_DIRECTION[props['facing']],
                  'upside_down_bit': str(int(props['half'] == 'top')),
                  'minecraft:corner': 'none' if shape == 'straight' else shape}
    elif kind == 'wall':
        states = {f'wall_connection_type_{d}': WALL_HEIGHT[props[d]] for d in DIRECTIONS}
        states['wall_post_bit'] = BOOL[props['up']]
    else:
        states = {f'minecraft:connection_{d}': BOOL[props[d]] for d in DIRECTIONS}
    return (render_state(target, states), WATER if props.get('waterlogged') == 'true' else None, face), kind



"""Java 26.3 → Bedrock 26.60 展台主层补充规则（不读取世界或运行期数据）。"""

from collections.abc import Mapping


_NS = 'minecraft:'
_BOOL = {'false': '0', 'true': '1'}
_CARDINAL = 'minecraft:cardinal_direction'
_HORIZONTAL = {d: d for d in ('north', 'south', 'west', 'east')}
_SIX_FACES = _HORIZONTAL | {'up': 'up', 'down': 'down'}
_AXES = {a: a for a in ('x', 'y', 'z')}
_OPPOSITE = {'north': 'south', 'south': 'north', 'east': 'west', 'west': 'east'}

# 旧 McSTools j2b：门旧数字方向不同；26.60 展台里的门已是 cardinal 字符串。
_TRAPDOOR_DIRECTION = {'east': '0', 'west': '1', 'south': '2', 'north': '3'}
_BOOKSHELF_DIRECTION = {'south': '0', 'west': '1', 'north': '2', 'east': '3'}
_PISTON_DIRECTION = {'down': '0', 'up': '1', 'south': '2', 'north': '3', 'east': '4', 'west': '5'}
_BOOK_SLOTS = tuple(f'slot_{i}_occupied' for i in range(6))
# BDS SDK ShelfBlock::PoweredType；Java 26.3 shelf blockstates 同义模型名。
_SHELF_TYPES = {'unconnected': '0', 'right': '1', 'center': '2', 'left': '3'}

_WOODS = ('oak', 'spruce', 'birch', 'jungle', 'acacia', 'dark_oak', 'mangrove', 'cherry', 'pale_oak', 'poplar')
_SHELF_MATERIALS = (*_WOODS, 'bamboo', 'crimson', 'warped')
_COPPER = tuple(f'{wax}{age}copper' for wax in ('', 'waxed_')
                for age in ('', 'exposed_', 'weathered_', 'oxidized_'))
_DOOR_MATERIALS = (*_SHELF_MATERIALS, 'iron', *_COPPER)
_DOORS = frozenset(f'{material}_door' for material in _DOOR_MATERIALS)
_TRAPDOORS = frozenset(f'{material}_trapdoor' for material in _DOOR_MATERIALS)
_SHELVES = frozenset(f'{material}_shelf' for material in _SHELF_MATERIALS)
_BULBS = frozenset(f'{material}_bulb' for material in _COPPER)
_CARDINAL_ACTORS = frozenset(('chest', 'trapped_chest', 'ender_chest',
                              *(f'{material}_{kind}' for material in _COPPER
                                for kind in ('chest', 'golem_statue'))))
_PILLARS = frozenset((
    *(f'{prefix}{wood}_{kind}' for wood in _WOODS for kind in ('log', 'wood')
      for prefix in ('', 'stripped_')),
    *(f'{prefix}{wood}_{kind}' for wood in ('crimson', 'warped') for kind in ('stem', 'hyphae')
      for prefix in ('', 'stripped_')),
    'bamboo_block', 'stripped_bamboo_block', 'deepslate', 'infested_deepslate',
    'basalt', 'polished_basalt', 'muddy_mangrove_roots', 'quartz_pillar', 'purpur_pillar',
    'ochre_froglight', 'pearlescent_froglight', 'verdant_froglight', 'hay_block', 'bone_block',
    'iron_chain', *(f'{material}_chain' for material in _COPPER),
))
_ALIASES = {'oak_door': 'wooden_door', 'oak_trapdoor': 'trapdoor', 'powered_rail': 'golden_rail'}
_STRAIGHT_RAIL_SHAPES = {'north_south': '0', 'east_west': '1',
                         'ascending_east': '2', 'ascending_west': '3',
                         'ascending_north': '4', 'ascending_south': '5'}
_RAIL_SHAPES = _STRAIGHT_RAIL_SHAPES | {'south_east': '6', 'south_west': '7',
                                       'north_west': '8', 'north_east': '9'}
_POWERED_RAILS = frozenset(('powered_rail', 'activator_rail', 'detector_rail'))
_LIT_IDS = ('redstone_lamp', 'redstone_ore', 'deepslate_redstone_ore')


def _mapped(target, props, *spec):
    """所需输入不全或值未知时拒绝整条规则，不猜默认值。"""
    out, handled = {}, set()
    for source, key, values in spec:
        value = values.get(props.get(source))
        if value is None:
            return None
        out[key] = value
        handled.add(source)
    return target, out, handled


def _cardinal(source='facing'):
    return source, _CARDINAL, _HORIZONTAL


def _bookshelf(target, props):
    # McSTools 256 条排列：槽 i 是 books_stored 的第 i 位，不是书本计数。
    if any(props.get(key) not in _BOOL for key in _BOOK_SLOTS):
        return None
    result = _mapped(target, props, ('facing', 'direction', _BOOKSHELF_DIRECTION))
    if result is not None:
        _, out, handled = result
        out['books_stored'] = str(sum(1 << i for i, key in enumerate(_BOOK_SLOTS) if props[key] == 'true'))
        handled.update(_BOOK_SLOTS)
    return result


def _rail(short, target, props):
    # BDS 26.60 SDK RailDirection 对应形状编号；仅普通铁轨有弯轨排列。
    if short == 'rail':
        return _mapped(target, props, ('shape', 'rail_direction', _RAIL_SHAPES))
    return _mapped(target, props, ('shape', 'rail_direction', _STRAIGHT_RAIL_SHAPES),
                   ('powered', 'rail_data_bit', _BOOL))


def _redstone(short, target, props):
    if short == 'redstone_wire':
        # 26.60 展台和 state_families 已支持红石粉连接方向；旧 j2b 只支持信号强度。
        connection = {v: v for v in ('none', 'side', 'up')}
        return _mapped(target, props, ('power', 'redstone_signal', {str(i): str(i) for i in range(16)}),
                       *((d, f'redstone_{d}', connection) for d in _HORIZONTAL))
    if short == 'observer':
        return _mapped(target, props, ('facing', 'minecraft:facing_direction', _SIX_FACES),
                       ('powered', 'powered_bit', _BOOL))
    if short in ('repeater', 'comparator'):
        powered = props.get('powered')
        if powered not in _BOOL:
            return None
        prefix = 'powered' if powered == 'true' else 'unpowered'
        name = f'{_NS}{prefix}_{short}'
        if short == 'repeater':
            # Bedrock ID 编码供电；延迟值比 Java 少 1。locked 无主层等价键。
            result = _mapped(name, props, _cardinal(), ('delay', 'repeater_delay',
                             {str(ticks): str(ticks - 1) for ticks in range(1, 5)}))
            if result is not None:
                result[2].add('powered')
            return result
        return _mapped(name, props, _cardinal(), ('powered', 'output_lit_bit', _BOOL),
                       ('mode', 'output_subtract_bit', {'compare': '0', 'subtract': '1'}))
    lit = props.get('lit')
    if lit not in _BOOL:
        return None
    if short in _LIT_IDS:
        # Bedrock 以独立 ID 表达点亮的红石灯/矿石，不写 lit 状态键。
        name = f'{_NS}lit_{short}' if lit == 'true' else _NS + short
        return name, {}, {'lit'}
    if short in ('redstone_torch', 'redstone_wall_torch'):
        name = _NS + ('redstone_torch' if lit == 'true' else 'unlit_redstone_torch')
        if short == 'redstone_torch':
            return name, {'torch_facing_direction': 'top'}, {'lit'}
        # j2b 的红石墙炬方向指向支撑；不能套用普通墙炬规则。
        result = _mapped(name, props, ('facing', 'torch_facing_direction', _OPPOSITE))
        if result is not None:
            result[2].add('lit')
        return result
    return None


def _piston(short, target, props):
    if short != 'piston_head':
        # 扩展状态属于活塞方块实体，不宣称已转换 extended。
        return _mapped(target, props, ('facing', 'facing_direction', _PISTON_DIRECTION))
    head = {'normal': 'piston_arm_collision', 'sticky': 'sticky_piston_arm_collision'}.get(props.get('type'))
    if head is None:
        return None
    result = _mapped(_NS + head, props, ('facing', 'facing_direction', _PISTON_DIRECTION))
    if result is not None:
        result[2].add('type')
    return result


def translate(name: str, props: Mapping[str, str], target_name: str) -> tuple[str, dict[str, str], set[str]] | None:
    """返回 (主层方块名, 字符串状态字典, 已表达 Java 键集合)，或 None。

    输入为带命名空间的 ID 和已解析的 Java 属性。调用方负责独立解析省略的
    默认属性、验证完整目标状态、处理 waterlogged 附加层，并记录未表达的属性。
    不迁移方块实体：例如书槽内容、箱子配对/库存、铜傀儡雕像姿势。
    """
    if not name.startswith(_NS) or not target_name.startswith(_NS):
        return None
    short = name[len(_NS):]
    # 普通族不接收与经验证语义不同的同族替代；明确支持的改名在下方处理。
    canonical = _NS + _ALIASES.get(short, short)
    if short in ('piston', 'sticky_piston', 'piston_head'):
        if short == 'piston_head' or target_name == canonical:
            return _piston(short, canonical, props)
        return None
    if short in (*_LIT_IDS, 'redstone_torch', 'redstone_wall_torch', 'observer',
                 'redstone_wire', 'repeater', 'comparator'):
        if short in ('observer', 'redstone_wire') and target_name != canonical:
            return None
        return _redstone(short, canonical, props)
    if target_name not in (canonical, name):
        return None
    if short == 'rail' or short in _POWERED_RAILS:
        return _rail(short, canonical, props)
    if short == 'bookshelf' and not props:
        return canonical, {}, set()
    if short == 'chiseled_bookshelf':
        return _bookshelf(canonical, props)
    if short in _DOORS:
        return _mapped(canonical, props, _cardinal(), ('half', 'upper_block_bit', {'lower': '0', 'upper': '1'}),
                       ('hinge', 'door_hinge_bit', {'left': '0', 'right': '1'}), ('open', 'open_bit', _BOOL))
    if short in _TRAPDOORS:
        return _mapped(canonical, props, ('facing', 'direction', _TRAPDOOR_DIRECTION),
                       ('half', 'upside_down_bit', {'bottom': '0', 'top': '1'}), ('open', 'open_bit', _BOOL))
    if short in _SHELVES:
        return _mapped(canonical, props, _cardinal(), ('powered', 'powered_bit', _BOOL),
                       ('side_chain', 'powered_shelf_type', _SHELF_TYPES))
    if short in _BULBS:
        return _mapped(canonical, props, ('lit', 'lit', _BOOL), ('powered', 'powered_bit', _BOOL))
    if short in _CARDINAL_ACTORS:
        return _mapped(canonical, props, _cardinal())
    if short in _PILLARS:
        result = _mapped(canonical, props, ('axis', 'pillar_axis', _AXES))
        if result is not None and short in ('bone_block', 'hay_block'):
            # 两个方块在 26.60 展台所有轴的旧兼容键均为 0。
            result[1]['deprecated'] = '0'
        return result
    return None

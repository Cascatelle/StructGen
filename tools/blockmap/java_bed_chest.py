"""Java 26.3 床与箱子在 Bedrock 26.60 的排列；孤立样本不补相邻方块。"""

_DYES = frozenset(('white', 'orange', 'magenta', 'light_blue', 'yellow', 'lime', 'pink', 'gray',
                   'light_gray', 'cyan', 'purple', 'blue', 'brown', 'green', 'red', 'black'))
_COLORED_BEDS = frozenset(f'minecraft:{dye}_bed' for dye in _DYES)
_STRAW_BED = 'minecraft:straw_bed'
_CHESTS = frozenset(('minecraft:chest', 'minecraft:trapped_chest'))
_LEGACY_DIRECTION = {'south': '0', 'west': '1', 'north': '2', 'east': '3'}
_PART = {'foot': '0', 'head': '1'}
_BOOL = {'false': '0', 'true': '1'}


def translate(name, props, _target):
    facing = props.get('facing')
    if facing not in _LEGACY_DIRECTION:
        return None
    if name in _COLORED_BEDS or name == _STRAW_BED:
        part, occupied = props.get('part'), props.get('occupied')
        if part not in _PART or occupied not in _BOOL:
            return None
        values = {'head_piece_bit': _PART[part], 'occupied_bit': _BOOL[occupied]}
        if name == _STRAW_BED:
            # 26.60 @minecraft/vanilla-data StrawBedStates：草床使用基数方向，不是旧床的 direction。
            values['minecraft:cardinal_direction'] = facing
        else:
            values['direction'] = _LEGACY_DIRECTION[facing]
        return (name if name == _STRAW_BED else 'minecraft:bed'), values, {'facing', 'part', 'occupied'}
    if name in _CHESTS:
        chest_type = props.get('type')
        if chest_type not in ('single', 'left', 'right'):
            return None
        # 基岩单箱没有配对载荷。左右半箱只有在两个相邻方块实体配对时才能表达；
        # 展台的样本彼此间隔，保留朝向/水层，但不声称保留 type，也不在源坐标之外合成另一半。
        handled = {'facing', 'type'} if chest_type == 'single' else {'facing'}
        return name, {'minecraft:cardinal_direction': facing}, handled
    return None

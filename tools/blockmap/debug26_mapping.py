"""Java 26.3 展台专用离线翻译。展台只用于验证目标状态，不以坐标/排序配对。"""
import json
from collections import defaultdict
from pathlib import Path

from blockmap_rules import parse_state, render_state, Rules

AIR_NAMES = {'minecraft:air', 'minecraft:cave_air', 'minecraft:void_air'}
WATER = 'minecraft:water[liquid_depth=0]'
BOOL = {'true': '1', 'false': '0'}
DYE = ('white', 'orange', 'magenta', 'light_blue', 'yellow', 'lime', 'pink', 'gray',
       'light_gray', 'cyan', 'purple', 'blue', 'brown', 'green', 'red', 'black')
ALIASES = {'minecraft:note_block': 'minecraft:noteblock', 'minecraft:oak_door': 'minecraft:wooden_door',
           'minecraft:oak_trapdoor': 'minecraft:trapdoor', 'minecraft:tripwire': 'minecraft:trip_wire'}


def registry_defaults(path):
    with Path(path).open(encoding='utf-8') as stream:
        doc = json.load(stream)
    out = {}
    for name, spec in doc.items():
        default, = (s for s in spec['states'] if s.get('default') is True)
        out[name] = default.get('properties', {})
    return out


def raw_rules(rules, name, props):
    out, dropped = {}, []
    _, family = rules.family_of(name)
    if family is not None:
        rules._map_family(family, props, out, dropped)
    elif name in rules.legacy:
        rules._map_legacy(rules.legacy[name], props, out, dropped)
    else:
        for key, value in props.items():
            rules._apply_global(key, value, out, dropped)
    return out, dropped


def banner_dye(name):
    short = name.removeprefix('minecraft:')
    for suffix in ('_wall_banner', '_banner'):
        if short.endswith(suffix) and short.removesuffix(suffix) in DYE:
            return 15 - DYE.index(short.removesuffix(suffix))
    return None


def actor_projection(name, props):
    dye = banner_dye(name)
    if dye is not None:
        return ('banner', dye), set()
    if name in ('minecraft:piston', 'minecraft:sticky_piston') and 'extended' in props:
        return ('piston', int(props['extended'] == 'true')), {'extended'}
    if name == 'minecraft:chiseled_bookshelf':
        keys = {f'slot_{i}_occupied' for i in range(6)}
        if keys <= props.keys():
            mask = sum(1 << i for i in range(6) if props[f'slot_{i}_occupied'] == 'true')
            return ('bookshelf', mask), keys
    if name.endswith('_bed') and name.removeprefix('minecraft:')[:-4] in DYE:
        return ('bed', DYE.index(name.removeprefix('minecraft:')[:-4])), set()
    if name == 'minecraft:note_block' and 'note' in props:
        return ('note', int(props['note'])), {'note'}
    if name in FLOOR_SKULLS and 'rotation' in props:
        return ('skull', int(props['rotation'])), {'rotation'}
    return None, set()


FLOOR_SKULLS = {f'minecraft:{name}' for name in ('skeleton_skull', 'wither_skeleton_skull', 'zombie_head',
                'player_head', 'creeper_head', 'dragon_head', 'piglin_head')}
FACING = {name: str(i) for i, name in enumerate(('down', 'up', 'north', 'south', 'west', 'east'))}


def explicit_projection(name, props, target):
    short = name.removeprefix('minecraft:')
    if short == 'shelf_mushroom' and props.get('age') in ('0', '1') and props.get('facing') in ('north', 'south', 'west', 'east'):
        return name, {'growth': props['age'], 'minecraft:cardinal_direction': props['facing']}, {'age', 'facing'}
    if name in FLOOR_SKULLS and 'rotation' in props:
        return name, {'facing_direction': '1'}, {'rotation'}
    if '_wall_' in short and short.endswith(('_head', '_skull')) and 'facing' in props:
        return name.replace('_wall_', '_'), {'facing_direction': FACING[props['facing']]}, {'facing'}
    if short.endswith('lightning_rod'):
        return name, {'facing_direction': FACING[props['facing']], 'powered_bit': BOOL[props['powered']]}, {'facing', 'powered'}
    if short == 'creaking_heart':
        return name, {'pillar_axis': props['axis'], 'natural': BOOL[props['natural']],
                      'creaking_heart_state': props['creaking_heart_state']}, set(props)
    if short in ('sculk_sensor', 'calibrated_sculk_sensor'):
        # 基岩排列只表示相位和校频感测器朝向；输出信号强度不是方块属性。
        values = {'sculk_sensor_phase': {'inactive': '0', 'active': '1', 'cooldown': '2'}[props['sculk_sensor_phase']]}
        handled = {'sculk_sensor_phase'}
        if short == 'calibrated_sculk_sensor':
            values['minecraft:cardinal_direction'] = props['facing']
            handled.add('facing')
        return name, values, handled
    if short == 'vine':
        # 旧表的单面样本分别为南 1、西 2、北 4、东 8；现代展台包含全部 16 个掩码。
        faces = {'south': 1, 'west': 2, 'north': 4, 'east': 8}
        bits = sum(bit for side, bit in faces.items() if props[side] == 'true')
        return name, {'vine_direction_bits': str(bits)}, set(faces)
    if short == 'bell':
        # 旧表给出四向和四种挂法；目标版展台仅确认 toggle_bit=0，明确不保留 powered。
        attachment = {'floor': 'standing', 'ceiling': 'hanging', 'single_wall': 'side', 'double_wall': 'multiple'}
        direction = {'north': '0', 'east': '1', 'south': '2', 'west': '3'}
        return name, {'attachment': attachment[props['attachment']], 'direction': direction[props['facing']],
                      'toggle_bit': '0'}, {'attachment', 'facing'}
    if short.endswith('_wall_hanging_sign'):
        # 侧挂告示牌没有独立旋转角；26.60 展台的两个方向字段使用同一编号。
        facing = FACING[props['facing']]
        return name.replace('_wall_hanging_sign', '_hanging_sign'), {
            'attached_bit': '0', 'facing_direction': facing, 'ground_sign_direction': facing, 'hanging': '0',
        }, {'facing'}
    if short.endswith('_hanging_sign'):
        # 展台旋转 0..15 每四格一组：南、西、北、东；实际旋转由 ground_sign_direction 保留。
        rotation = props['rotation']
        facing = ('3', '4', '2', '5')[int(rotation) // 4]
        return name, {'attached_bit': BOOL[props['attached']], 'facing_direction': facing,
                      'ground_sign_direction': rotation, 'hanging': '1'}, {'attached', 'rotation'}
    if short == 'vault':
        return name, {'minecraft:cardinal_direction': props['facing'], 'ominous': BOOL[props['ominous']],
                      'vault_state': props['vault_state']}, set(props)
    if short == 'stonecutter':
        return 'minecraft:stonecutter_block', {'minecraft:cardinal_direction': props['facing']}, {'facing'}
    if short == 'bubble_column':
        return name, {'drag_down': BOOL[props['drag']]}, {'drag'}
    if short == 'farmland':
        return name, {'moisturized_amount': props['moisture']}, {'moisture'}
    if short == 'snow':
        return 'minecraft:snow_layer', {'height': str(int(props['layers']) - 1), 'covered_bit': '0'}, {'layers'}
    if short in ('kelp', 'twisting_vines', 'weeping_vines'):
        return name, {short + '_age': props['age']}, {'age'}
    if short in ('wheat', 'carrots', 'potatoes'):
        return target, {'growth': props['age']}, {'age'}
    if short.endswith('_candle') or short == 'candle':
        return target, {'candles': str(int(props['candles']) - 1), 'lit': BOOL[props['lit']]}, {'candles', 'lit'}
    if short in ('campfire', 'soul_campfire'):
        return name, {'minecraft:cardinal_direction': props['facing'],
                      'extinguished': str(int(props['lit'] == 'false'))}, {'facing', 'lit'}
    if short == 'potent_sulfur' and props.get('potent_sulfur_state') in ('dry', 'wet', 'dormant', 'erupting', 'continuous'):
        # 26.60.6 串表包含此键，SDK PotentSulfurState 声明相同五态；排列仍需注册表精确核对。
        return name, {'potent_sulfur_state': props['potent_sulfur_state']}, {'potent_sulfur_state'}
    if short == 'crafter':
        return name, {'crafting': BOOL[props['crafting']], 'orientation': props['orientation'],
                      'triggered_bit': BOOL[props['triggered']]}, {'crafting', 'orientation', 'triggered'}
    if short == 'tripwire':
        states = {f'minecraft:connection_{d}': BOOL[props[d]] for d in ('north', 'east', 'south', 'west')}
        states.update({key + '_bit': BOOL[props[key]] for key in ('attached', 'disarmed', 'powered')})
        return 'minecraft:trip_wire', states | {'suspended_bit': '0'}, set(props)
    if short in ('furnace', 'blast_furnace', 'smoker'):
        return ('minecraft:lit_' + short if props['lit'] == 'true' else name), {
            'minecraft:cardinal_direction': props['facing']}, {'lit', 'facing'}
    if short.endswith('_amethyst_bud') or short == 'amethyst_cluster':
        return name, {'minecraft:block_face': props['facing']}, {'facing'}
    if short == 'pitcher_crop':
        return name, {'growth': props['age'], 'upper_block_bit': str(int(props['half'] == 'upper'))}, {'age', 'half'}
    if short.endswith('_candle_cake') or short == 'candle_cake':
        return target, {'lit': BOOL[props['lit']]}, {'lit'}
    if short == 'tnt':
        return name, {'explode_bit': BOOL[props['unstable']]}, {'unstable'}
    if short in ('leaf_litter', 'wildflowers', 'pink_petals'):
        key = 'segment_amount' if short == 'leaf_litter' else 'flower_amount'
        return name, {'growth': str(int(props[key]) - 1), 'minecraft:cardinal_direction': props['facing']}, {key, 'facing'}
    if short.endswith('_sapling') and 'stage' in props:
        return target, {'age_bit': props['stage']}, {'stage'}
    if short in ('pumpkin_stem', 'melon_stem'):
        return name, {'growth': props['age'], 'facing_direction': '0'}, {'age'}
    if short == 'torchflower_crop':
        return name, {'growth': props['age']}, {'age'}
    if short == 'beetroots':
        return 'minecraft:beetroot', {'growth': ('0', '2', '4', '7')[int(props['age'])]}, {'age'}
    if short == 'pointed_dripstone':
        thickness = props['thickness']
        return name, {'dripstone_thickness': 'merge' if thickness == 'tip_merge' else thickness,
                      'hanging': str(int(props['vertical_direction'] == 'down'))}, {'thickness', 'vertical_direction'}
    if short.endswith('_pressure_plate') and 'powered' in props:
        return target, {'redstone_signal': BOOL[props['powered']]}, {'powered'}
    if short == 'pale_oak_sign':
        return 'minecraft:pale_oak_standing_sign', {'ground_sign_direction': props['rotation']}, {'rotation'}
    if short.endswith('_wall_sign') and 'facing' in props:
        return target, {'facing_direction': FACING[props['facing']]}, {'facing'}
    if short.endswith('_button') and 'face' in props:
        mount = props['face']
        facing = {'floor': '1', 'ceiling': '0'}.get(mount)
        if mount == 'wall':
            facing = FACING[props['facing']]
        if facing is not None:
            handled = {'face', 'powered'} | ({'facing'} if mount == 'wall' else set())
            return target, {'facing_direction': facing, 'button_pressed_bit': BOOL[props['powered']]}, handled
    if short.endswith('_fence_gate') and 'in_wall' in props:
        return target, {'minecraft:cardinal_direction': props['facing'],
                        'in_wall_bit': BOOL[props['in_wall']], 'open_bit': BOOL[props['open']]}, {'facing', 'in_wall', 'open'}
    if short in ('orange_poplar_leaves', 'yellow_poplar_leaves'):
        # 同族树叶使用完整的两个键；静态展示不请求更新，不把 update_bit 当作 Java distance。
        return name, {'persistent_bit': BOOL[props['persistent']], 'update_bit': '0'}, {'persistent'}
    if short == 'bamboo':
        # j2b 的厚度来自 Java age；Java stage 不等于基岩 age_bit，不宣称已转换。
        return name, {'bamboo_stalk_thickness': ('thin', 'thick')[int(props['age'])],
                      'bamboo_leaf_size': {'none': 'no_leaves', 'small': 'small_leaves', 'large': 'large_leaves'}[props['leaves']],
                      'age_bit': '0'}, {'age', 'leaves'}
    if short == 'mangrove_propagule':
        return name, {'hanging': BOOL[props['hanging']], 'propagule_stage': props['age']}, {'hanging', 'age'}
    return None


# 基岩 huge_mushroom_bits 是纹理预设编号，不是六面位掩码。
MUSHROOM_FACES = frozenset(('down', 'up', 'north', 'south', 'west', 'east'))
CAP_PRESETS = {0: frozenset(), 1: {'up', 'west', 'north'}, 2: {'up', 'north'}, 3: {'up', 'north', 'east'},
               4: {'up', 'west'}, 5: {'up'}, 6: {'up', 'east'}, 7: {'up', 'south', 'west'},
               8: {'up', 'south'}, 9: {'up', 'east', 'south'}, 14: MUSHROOM_FACES}
STEM_PRESETS = {10: {'north', 'south', 'west', 'east'}, 15: MUSHROOM_FACES}


def mushroom_projection(name, props, observed):
    if props.keys() != MUSHROOM_FACES or any(value not in BOOL for value in props.values()):
        return None
    if name in ('minecraft:brown_mushroom_block', 'minecraft:red_mushroom_block'):
        presets = CAP_PRESETS
    elif name == 'minecraft:mushroom_stem':
        presets = STEM_PRESETS
    else:
        return None
    source = {side for side, value in props.items() if value == 'true'}
    candidates = [(len(source ^ faces), bits, faces) for bits, faces in presets.items() if str(bits) in observed]
    if not candidates:
        return None
    # 同样多的差异时，选编号最小的实测排列，保证重生成结果稳定。
    _, bits, faces = min(candidates, key=lambda entry: entry[:2])
    return name, {'huge_mushroom_bits': str(bits)}, set(MUSHROOM_FACES - (source ^ faces))


class Mapping:
    def __init__(self, rule_dir, index, translate, server_names=()):
        self.rules = Rules(str(rule_dir))
        archive = json.loads((Path(rule_dir) / 'bedrock_brarchive.json').read_text(encoding='utf-8'))
        self.archive = archive['blocks']
        self.server_names = set(server_names)
        self.known_names = set(self.rules.blocks) | set(self.rules.names.values()) | set(self.archive) | self.server_names
        self.translate = translate
        self.permutations = {}
        self.values = {}
        for name, variants in index.items():
            self.permutations[name] = {state: props for (state, _), (props, _) in variants.items()}
            domains = defaultdict(set)
            for props in self.permutations[name].values():
                for key, value in props.items():
                    domains[key].add(value)
            self.values[name] = domains

    def name_for(self, name, props, legacy_hit):
        if name.endswith('_bed') and name.removeprefix('minecraft:')[:-4] in DYE:
            return 'minecraft:bed'
        if name == 'minecraft:potted_poplar_sapling':
            # 与现有 potted_* 策略一致：只放经实测的空盆，植物载荷在导出表中标为未表达。
            return 'minecraft:flower_pot'
        if name in ALIASES:
            return ALIASES[name]
        if name == 'minecraft:stone_slab':
            return 'minecraft:normal_stone_double_slab' if props['type'] == 'double' else 'minecraft:normal_stone_slab'
        if props.get('type') == 'double' and name.endswith('_slab'):
            return self.rules.double_slab_name(name)
        desired = self.rules.names.get(name, name)
        if desired not in self.permutations and legacy_hit:
            old_name, old_states = parse_state(legacy_hit)
            from j2b_adapter import NAME_ENCODED
            # 老版折叠 ID 若丢掉材质属性，不允许用来代替新版名称。
            if old_name in self.permutations and not (old_states.keys() & NAME_ENCODED):
                return old_name
        return desired

    def map(self, name, props):
        if name in ('minecraft:fire', 'minecraft:soul_fire'):
            return None, {'status': 'fire_deferred', 'reason': '按要求暂缓；不尝试静态回放火焰'}
        if name == 'minecraft:moving_piston':
            return None, {'status': 'unsupported_dynamic_actor', 'target': 'minecraft:moving_block',
                          'reason': '移动方块实体需要被推动方块和父活塞，静态状态不能表达六向与黏性组合'}
        if name in ('minecraft:test_block', 'minecraft:test_instance_block'):
            return None, {'status': 'no_target_evidence', 'reason': '目标版资料无对应调试行为，不替换成展示占位'}
        if name in self.rules.filter or name in self.rules.connectors or name in self.rules.drop:
            return None, {'status': 'technical_block'}
        adapter = self.rules.adapter
        text = render_state(name, props)
        hit = adapter.table.get(text) if adapter else None
        target = self.name_for(name, props, hit)
        actor, actor_keys = actor_projection(name, props)
        explicit = explicit_projection(name, props, target) or self.translate(name, props, target)
        if explicit is None and 'huge_mushroom_bits' in self.values.get(name, {}):
            explicit = mushroom_projection(name, props, self.values[name]['huge_mushroom_bits'])
        has_explicit = explicit is not None
        if explicit:
            target, values, handled = explicit
        else:
            values, dropped = raw_rules(self.rules, name, props)
            handled = props.keys() - set(dropped)
        if props.get('type') == 'double' and name.endswith('_slab'):
            # 26.60 已回读的双半砖仍序列化 vertical_half，且均为 bottom。
            # 采用完整排列供 BDS 精确查找；不以裸 ID 隐式请求默认态。
            values = {'minecraft:vertical_half': 'bottom'}
            handled = {'type'}
        return self.finish(name, props, target, values, handled | actor_keys, text, hit, has_explicit, actor)

    def finish(self, name, props, target, values, handled, text, hit, explicit, actor):
        domains = self.values.get(target)
        # Java 的水生方块自带水流体状态；它不出现在方块属性列表中。
        aquatic = {'minecraft:kelp', 'minecraft:kelp_plant', 'minecraft:seagrass', 'minecraft:tall_seagrass',
                   'minecraft:bubble_column'}
        extra = WATER if name in aquatic or props.get('waterlogged') == 'true' else None
        handled = handled | ({'waterlogged'} if 'waterlogged' in props else set())
        if domains is None:
            if target not in self.known_names:
                return None, {'status': 'no_target_evidence', 'target': target}
            if not values and props.keys() - handled:
                return None, {'status': 'no_target_state_evidence', 'target': target}
            state = render_state(target, values)
            return (state, extra, None), {'status': 'registry_check_needed', 'actor': actor,
                                          'lost': sorted(props.keys() - handled)}
        adapter = self.rules.adapter
        invalid = {k: str(v) for k, v in values.items() if str(v) not in domains.get(k, ())}
        if invalid:
            return None, {'status': 'target_keys_or_values_not_observed', 'target': target, 'invalid': invalid}
        if adapter and hit and not explicit:
            # 旧表只提供目标版展台确实出现的键/值；不能覆盖更明确的新规则。
            model = {key: {'domain': domain} for key, domain in domains.items()}
            old = adapter.states_for(text, target, model) or {}
            values = old | values
        if not values and props.keys() - handled and domains and not hit and not actor:
            return None, {'status': 'no_property_rule', 'target': target}
        candidates = [state for state, p in self.permutations[target].items()
                      if all(p.get(key) == value for key, value in values.items())]
        if len(candidates) != 1:
            # 完整键集合由规则生成时，允许 BDS 验证展台未采样到的排列；不挑任意候选。
            if not candidates and values.keys() == domains.keys():
                return (render_state(target, values), extra, None), {
                    'status': 'registry_check_needed', 'actor': actor, 'lost': sorted(props.keys() - handled)}
            return None, {'status': 'ambiguous_target' if candidates else 'no_target_permutation',
                          'target': target, 'translated': values, 'candidates': len(candidates)}
        lost = sorted(props.keys() - handled)
        status = 'legacy_projection_not_equivalence' if hit and not explicit and lost else (
            'lossy_projection' if lost else 'rule_target_observed')
        return (candidates[0], extra, None), {'status': status, 'actor': actor, 'lost': lost}

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给 `state_families.json` 的 `global` 追加「Java 状态键 → Bedrock 状态键」的完整归属。

## 为什么单独一个脚本

覆盖率要求「74 个 Java 状态键每一个都有归属」。归属分两种：
- **映射**（`to`/`type`/`map`）：Bedrock 有对应键，值按 j2b 表/实测翻译；
- **丢弃**（`drop` + `evidence`）：Bedrock 没有对应键，或语义要合并多个 Java 键（按钮的 face+facing、
  蘑菇块的六向位掩码），单键引擎做不到 —— 显式丢弃比猜一个"看起来像"的键安全。

判据全部来自 2026-11-25 的 `java_space.json`（Java 键清单）与 `bedrock_states.json`/j2b 表（Bedrock 键证据），
逐条 `evidence` 写在数据里，不写在代码里。

本脚本只**追加缺失的 global 键**，不改已有条目；`--check` 用于幂等检查。

用法：
    python complete_keys.py --write
    python complete_keys.py --check
"""
import argparse
import json
import os
import sys

import paths

FAMILIES = 'state_families.json'
SPACE = 'java_space.json'

# ── 映射：Bedrock 有同名/近名键，值按 j2b 表（2026-11-23 j2b 接入）翻译 ─────────────────────
MAPPED = {
    'attachment': {'to': 'attachment', 'map': {'floor': 'standing', 'ceiling': 'hanging',
                                               'single_wall': 'side', 'double_wall': 'multiple'},
                   'evidence': 'j2b：bell 的 attachment 四值 floor/ceiling/single_wall/double_wall → '
                               'standing/hanging/side/multiple；world 实测 bell.attachment=standing'},
    'bites': {'to': 'bite_counter', 'type': 'int',
              'evidence': 'j2b：cake 的 bites 0..6 → bite_counter 0..6'},
    'bloom': {'to': 'bloom', 'type': 'bool',
              'evidence': 'j2b：sculk_catalyst 的 bloom 同名同值'},
    'can_summon': {'to': 'can_summon', 'type': 'bool',
                   'evidence': 'j2b：sculk_shrieker 的 can_summon 同名同值'},
    'charges': {'to': 'respawn_anchor_charge', 'type': 'int',
                'evidence': 'j2b：respawn_anchor 的 charges 0..4 → respawn_anchor_charge 0..4'},
    'conditional': {'to': 'conditional_bit', 'type': 'bool',
                    'evidence': 'j2b：三种命令方块的 conditional → conditional_bit'},
    'delay': {'to': 'repeater_delay', 'type': 'int', 'map': {'1': 0, '2': 1, '3': 2, '4': 3},
              'evidence': 'j2b：repeater 的 delay 1..4 → repeater_delay 0..3'},
    'dusted': {'to': 'brushed_progress', 'type': 'int',
               'evidence': 'j2b：suspicious_sand/gravel 的 dusted 0..3 → brushed_progress 0..3'},
    'eggs': {'to': 'turtle_egg_count',
             'map': {'1': 'one_egg', '2': 'two_egg', '3': 'three_egg', '4': 'four_egg'},
             'evidence': 'j2b：turtle_egg 的 eggs 1..4 → turtle_egg_count one_egg..four_egg'},
    'eye': {'to': 'end_portal_eye_bit', 'type': 'bool',
            'evidence': 'j2b：end_portal_frame 的 eye → end_portal_eye_bit'},
    'flower_amount': {'to': 'growth', 'type': 'int', 'map': {'1': 0, '2': 1, '3': 2, '4': 3},
                      'evidence': 'j2b：pink_petals 的 flower_amount 1..4 → growth 0..3'},
    'has_bottle_0': {'to': 'brewing_stand_slot_a_bit', 'type': 'bool',
                     'evidence': 'j2b：brewing_stand 的 has_bottle_0 → brewing_stand_slot_a_bit'
                                 '（world 实测该键存在）'},
    'has_bottle_1': {'to': 'brewing_stand_slot_b_bit', 'type': 'bool',
                     'evidence': 'j2b：brewing_stand 的 has_bottle_1 → brewing_stand_slot_b_bit'},
    'has_bottle_2': {'to': 'brewing_stand_slot_c_bit', 'type': 'bool',
                     'evidence': 'j2b：brewing_stand 的 has_bottle_2 → brewing_stand_slot_c_bit'},
    'hatch': {'to': 'cracked_state',
              'map': {'0': 'no_cracks', '1': 'cracked', '2': 'max_cracked'},
              'evidence': 'j2b：turtle_egg/sniffer_egg 的 hatch 0..2 → cracked_state'},
    'honey_level': {'to': 'honey_level', 'type': 'int',
                    'evidence': 'j2b：beehive/bee_nest 的 honey_level 0..5 同名同值'},
    'leaves': {'to': 'bamboo_leaf_size',
               'map': {'none': 'no_leaves', 'small': 'small_leaves', 'large': 'large_leaves'},
               'evidence': 'j2b：bamboo 的 leaves → bamboo_leaf_size（none/small/large）'},
    'ominous': {'to': 'ominous', 'type': 'bool',
                'evidence': 'j2b：vault/trial_spawner 的 ominous；world 实测 vault.ominous=0'},
    'pickles': {'to': 'cluster_count', 'type': 'int', 'map': {'1': 0, '2': 1, '3': 2, '4': 3},
                'evidence': 'j2b：sea_pickle 的 pickles 1..4 → cluster_count 0..3'},
    'sculk_sensor_phase': {'to': 'sculk_sensor_phase',
                           'map': {'inactive': 0, 'active': 1, 'cooldown': 2},
                           'evidence': 'j2b：sculk_sensor 的 active/inactive/cooldown → 1/0/2；'
                                       'world 实测 sculk_sensor.sculk_sensor_phase=0'},
    'thickness': {'to': 'dripstone_thickness',
                  'map': {'base': 'base', 'frustum': 'frustum', 'middle': 'middle',
                          'tip': 'tip', 'tip_merge': 'merge'},
                  'evidence': 'j2b：pointed_dripstone 的 thickness → dripstone_thickness（tip_merge→merge）'},
    'tilt': {'to': 'big_dripleaf_tilt',
             'map': {'none': 'none', 'unstable': 'unstable', 'partial': 'partial_tilt',
                     'full': 'full_tilt'},
             'evidence': 'j2b：big_dripleaf 的 tilt → big_dripleaf_tilt'},
    'vault_state': {'to': 'vault_state',
                    'evidence': 'world 实测 vault.vault_state=inactive；j2b 同名'},
}

# ── 丢弃：Bedrock 1.26.60 没有对应键，或需要合并多个 Java 键（单键引擎做不到） ──────────────
DROPPED = {
    'berries': 'Bedrock cave_vines 用**方块名**区分（cave_vines / cave_vines_head_with_berries），'
               '无 berries 键（j2b 只给 growing_plant_age）',
    'bottom': 'scaffolding 在 Bedrock 用 stability(0..7)，语义不同；pale_moss_carpet 无对应键',
    'crafting': 'crafter 是 1.21 方块，j2b 无条目、world 无模型',
    'creaking_heart_state': 'creaking_heart 是 1.21.4 方块，无 1.26.60 模型证据',
    'down': '蘑菇块 huge_mushroom_bits / 多面附着 multi_face_direction_bits 是**位掩码**，'
            '单键无法等价；墙类的 up 由 wall 族单独处理',
    'extended': 'Bedrock 活塞无 extended 键（world 无该键；j2b 只给 facing_direction）',
    'face': 'Bedrock 把按钮/拉杆朝向编进 facing_direction / lever_direction，face 与 facing 必须**合并**，'
            '单键规则做不到（合并要按方块类型分叉）',
    'hydration': 'dried_ghast 是 1.21.5 方块，无模型证据',
    'inverted': 'Bedrock 是**独立方块** daylight_detector_inverted（名字级差异），状态层不表达',
    'locked': 'Bedrock repeater 无 locked 键（j2b 只给 direction/repeater_delay）',
    'map': 'Bedrock frame/glow_frame 的 map 语义走方块实体 NBT，不在方块状态',
    'mode': 'comparator 用 output_subtract_bit、structure_block 用 structure_block_type，'
            '语义按方块分叉；未逐块确认前丢弃',
    'orientation': 'crafter/jigsaw 的 12 向编解码不明（j2b 只给 facing_direction+rotation 且全 0）；'
                   'jigsaw 本身在 filter 里',
    'segment_amount': 'leaf_litter 是 1.21.5 方块，无模型证据',
    'short': 'piston_head 的 short 在 Bedrock 无对应键（j2b 只给 facing_direction）',
    'side_chain': 'shelf 系列是 1.21.9 方块，无模型证据',
    'slot_0_occupied': 'chiseled_bookshelf 在 Bedrock 用 books_stored 位掩码，单槽无法逐位对应',
    'slot_1_occupied': 'chiseled_bookshelf 在 Bedrock 用 books_stored 位掩码，单槽无法逐位对应',
    'slot_2_occupied': 'chiseled_bookshelf 在 Bedrock 用 books_stored 位掩码，单槽无法逐位对应',
    'slot_3_occupied': 'chiseled_bookshelf 在 Bedrock 用 books_stored 位掩码，单槽无法逐位对应',
    'slot_4_occupied': 'chiseled_bookshelf 在 Bedrock 用 books_stored 位掩码，单槽无法逐位对应',
    'slot_5_occupied': 'chiseled_bookshelf 在 Bedrock 用 books_stored 位掩码，单槽无法逐位对应',
    'tip': 'pale_hanging_moss 是 1.21.4 方块，无模型证据',
    'trial_spawner_state': 'trial_spawner 的状态机未在 1.26.60 实测（world 无该方块样本），不猜',
    'triggered': 'crafter 是 1.21 方块，j2b 无条目、world 无模型',
}


def main():
    parser = argparse.ArgumentParser(description='补齐 global 状态键归属')
    parser.add_argument('--root', default=paths.require_blockmap_root())
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()

    families = json.load(open(os.path.join(args.root, FAMILIES), encoding='utf-8'))
    space = json.load(open(os.path.join(args.root, SPACE), encoding='utf-8'))
    global_rules = families.setdefault('global', {})
    java_keys = set(space['keyBlocks'])

    missing = java_keys - set(global_rules)
    covered_by_family = set()
    for family in families['families'].values():
        covered_by_family.update(family.get('java', {}))
    legacy = set()
    blockmap = json.load(open(os.path.join(args.root, 'blockmap.json'), encoding='utf-8'))
    for rule in (blockmap.get('states') or {}).values():
        legacy.update(rule.get('rename', {}))
        legacy.update(rule.get('drop', []))
        legacy.update(when['key'] for when in rule.get('when', []))
    planned = set(MAPPED) | set(DROPPED) | set(global_rules)
    uncovered = java_keys - covered_by_family - legacy - planned
    print('Java 状态键 %d | 族已覆盖 %d | 旧式单方块规则 %d | global 已有 %d | 本次计划 %d | 仍缺 %d'
          % (len(java_keys), len(java_keys & covered_by_family), len(java_keys & legacy),
             len(global_rules), len(set(MAPPED) | set(DROPPED)), len(uncovered)))
    for key in sorted(uncovered):
        print('  [仍缺] %s' % key)

    if args.check:
        bad = [key for key in MAPPED if global_rules.get(key) != MAPPED[key]]
        bad += [key for key in DROPPED if global_rules.get(key, {}).get('drop') is not True]
        if bad:
            print('global 未补全或不一致：%s' % bad, file=sys.stderr)
            return 1
        print('global 已补全（幂等）')
        return 0
    if not args.write:
        print('（--write 才写盘）')
        return 0

    for key, rule in {**MAPPED, **{k: {'drop': True, 'evidence': v} for k, v in DROPPED.items()}}.items():
        if key not in global_rules:
            global_rules[key] = rule
    families['global'] = dict(sorted(global_rules.items()))
    text = json.dumps(families, ensure_ascii=False, indent=1) + '\n'
    open(os.path.join(args.root, FAMILIES), 'w', encoding='utf-8', newline='\n').write(text)
    print('已写回 %s（global %d 条）' % (os.path.join(args.root, FAMILIES), len(families['global'])))
    return 0


if __name__ == '__main__':
    sys.exit(main())

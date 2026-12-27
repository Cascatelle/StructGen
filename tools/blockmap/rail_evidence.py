"""将两组 BDS 1.26.60.6 历史回读的交集写入正式状态族；不读取世界或启动服务。"""
import argparse
import csv
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path

from blockmap_rules import parse_state
from gen_family_observed import rewrite
from bedrock_state_space import family_schema
from paths import structgen_root

IDS = {'rail': 'rail', 'powered_rail': 'golden_rail', 'detector_rail': 'detector_rail',
       'activator_rail': 'activator_rail'}
TABLES = {'java-runtime.tsv': 'a7dc5130d51a8741e4f6532e9acda08c6f529b0679a1b9d8886e66ec01bd6b95',
          'bedrock-runtime.tsv': 'e11d5f4465566325637f7eac6245f0b8c5e610ce9d3caab2453bd0828d5f05d8',
          'data/java-preview/crosswalk.tsv': '95bb7ff2b8d69653160861f0430e6fafe5b149be632b35009360d7503f251731'}
AIR = 'minecraft:air'
WATER = 'minecraft:water[liquid_depth=0]'
PLAIN = 'rail'
POWERED = 'rail_powered'
EXPECTED = 92  # (10 个普通方向 + 三类 × 6 个方向 × 2 个通电状态) × 2 种水层。


def rows(folder, name):
    path = folder / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != TABLES[name]:
        raise ValueError(f'历史样本已变，需先核对目标版本和回读记录：{name}')
    with path.open(encoding='utf-8', newline='') as stream:
        yield from csv.DictReader(stream, delimiter='\t')


def pairs(folder, name):
    valid = set()
    for row in rows(folder, name):
        if row['stage'] != 'write_match;verify_match':
            continue
        pair = row['bedrock_actual'], row['extra_actual']
        if pair == (row['bedrock_expected'], row['extra_expected']):
            valid.add(pair)
    return valid


def collect(folder):
    verified = pairs(folder, 'java-runtime.tsv') & pairs(folder, 'bedrock-runtime.tsv')
    found = defaultdict(lambda: defaultdict(set))
    distinct = set()
    for row in rows(folder, 'data/java-preview/crosswalk.tsv'):
        source, props = parse_state(row['java'])
        short = source.removeprefix('minecraft:')
        if short not in IDS:
            continue
        pair = row['bedrock_expected'], row['extra_expected']
        target, values = parse_state(pair[0])
        if target != 'minecraft:' + IDS[short] or pair not in verified:
            raise ValueError(f'没有完整回读交集：{row["java"]}')
        if pair[1] != (WATER if props.get('waterlogged') == 'true' else AIR):
            raise ValueError('水层不一致')
        expected_keys = {'rail_direction'} if short == PLAIN else {'rail_direction', 'rail_data_bit'}
        if values.keys() != expected_keys or row['lost_java_properties']:
            raise ValueError('铁轨出现意外状态或丢失属性')
        for key, value in values.items():
            found[target][key].add(value)
        distinct.add(pair)
    if len(distinct) != EXPECTED:
        raise ValueError(f'需要 {EXPECTED} 个已回读组合，实际 {len(distinct)}')
    return found


def make_family(plain):
    # 26.60 SDK RailDirection：0..5 直轨和坡道；6..9 只对普通铁轨成立。
    shapes = ['north_south', 'east_west', 'ascending_east', 'ascending_west', 'ascending_north', 'ascending_south']
    if plain:
        shapes += ['south_east', 'south_west', 'north_west', 'north_east']
    directions = {s: i for i, s in enumerate(shapes)}
    schema = {'rail_direction': {'type': 'int', 'domain': list(map(str, directions.values()))}}
    java = {'shape': {'to': 'rail_direction', 'type': 'int', 'map': directions}, 'waterlogged': {'drop': True}}
    if not plain:
        schema['rail_data_bit'] = {'type': 'bool', 'domain': ['0', '1']}
        java['powered'] = {'to': 'rail_data_bit', 'type': 'bool', 'map': {'false': 0, 'true': 1}}
    return {'match': [k for k in IDS if (k == PLAIN) == plain], 'schema': schema, 'java': java,
            'evidence': 'probe-1.26.60.6：RailDirection 与双展台 92 组写入及延后回读交集；水层独立。'}


def integrate(families, truth, observed):
    for key in (PLAIN, POWERED):
        spec = families['families'][key] = make_family(key == PLAIN)
        truth['families'][key] = dict(spec, schema=family_schema(spec))
    for short, mapped in IDS.items():
        name = 'minecraft:' + mapped
        family = PLAIN if short == PLAIN else POWERED
        schema = family_schema(families['families'][family])
        for key, rule in schema.items():
            values = sorted(observed[name][key])
            if values != sorted(rule['domain']):
                raise ValueError('缺少回读证据：' + name + '/' + key)
            rule.update(source='probe-1.26.60.6', observed=values)
        truth['blocks'][name] = {'states': schema, 'nameSource': 'probe-1.26.60.6', 'family': family}
    truth['sources']['railProbe'] = {'target': '1.26.60.6', 'verifiedPairs': EXPECTED, 'sha256': TABLES}
    truth['blocks'] = dict(sorted(truth['blocks'].items()))
    blocks = list(truth['blocks'].values())
    truth['stats'].update(blockNames=len(blocks), withStates=sum(bool(b['states']) for b in blocks),
                          stateKeys=len({k for b in blocks for k in b['states']}))
    rewrite(families, truth)


def main():
    root = Path(structgen_root())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=root / 'data/blockmap')
    parser.add_argument('--probe', type=Path, default=root.parent / 'StructGenProbe')
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    data = {key: json.loads((args.root / (key + '.json')).read_bytes())
            for key in ('state_families', 'bedrock_states')}
    integrate(data['state_families'], data['bedrock_states'], collect(args.probe))
    for key, doc in data.items():
        path = args.root / (key + '.json')
        text = json.dumps(doc, ensure_ascii=False, indent=1) + '\n'
        if args.write:
            tmp = path.with_suffix('.json.rail.tmp')
            with tmp.open('x', encoding='utf8', newline='\n') as stream:
                stream.write(text)
            os.replace(tmp, path)
        elif text != path.read_text(encoding='utf-8'):
            raise ValueError('正式表与回读不一致：' + key)
    print(f'PASS: {EXPECTED} 个铁轨主层/附加层组合，双份历史回读完全一致')


if __name__ == '__main__':
    main()

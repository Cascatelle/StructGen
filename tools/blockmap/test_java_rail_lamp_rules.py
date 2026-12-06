"""铁轨与红石灯的展台转换回归（不启动服务器）。"""
import csv
from collections import Counter
import json
from pathlib import Path
import unittest

from blockmap_rules import parse_state, render_state
from java_extra_rules import translate


_PROBE = Path(__file__).resolve().parents[3] / 'StructGenProbe'
_NAMES = {f'minecraft:{name}' for name in (
    'rail', 'powered_rail', 'activator_rail', 'detector_rail', 'redstone_lamp')}


def _table(path):
    with path.open(encoding='utf-8', newline='') as stream:
        return list(csv.DictReader(stream, delimiter='\t'))


def _pos(row):
    return tuple(row[axis] for axis in 'xyz')


class RailLampRulesTest(unittest.TestCase):
    def test_explicit_main_layer(self):
        self.assertEqual(translate('minecraft:rail', {'shape': 'north_east', 'waterlogged': 'true'},
                                   'minecraft:rail'),
                         ('minecraft:rail', {'rail_direction': '9'}, {'shape'}))
        self.assertEqual(translate('minecraft:powered_rail', {'shape': 'ascending_west', 'powered': 'true'},
                                   'minecraft:golden_rail'),
                         ('minecraft:golden_rail', {'rail_direction': '3', 'rail_data_bit': '1'}, {'shape', 'powered'}))
        for lit, target in (('false', 'minecraft:redstone_lamp'), ('true', 'minecraft:lit_redstone_lamp')):
            self.assertEqual(translate('minecraft:redstone_lamp', {'lit': lit}, 'minecraft:redstone_lamp'),
                             (target, {}, {'lit'}))

    def test_invalid_inputs(self):
        for name in ('powered_rail', 'activator_rail', 'detector_rail'):
            source = f'minecraft:{name}'
            target = 'minecraft:golden_rail' if name == 'powered_rail' else source
            for props in ({'shape': 'north_east', 'powered': 'true'},
                          {'shape': 'east_west'},
                          {'shape': 'east_west', 'powered': 'unknown'}):
                with self.subTest(name=name, props=props):
                    self.assertIsNone(translate(source, props, target))
        self.assertIsNone(translate('minecraft:rail', {'shape': 'diagonal'}, 'minecraft:rail'))
        self.assertIsNone(translate('minecraft:rail', {'shape': 'north_south'}, 'minecraft:stone'))
        self.assertIsNone(translate('minecraft:redstone_lamp', {}, 'minecraft:redstone_lamp'))

    def test_all_samples_against_historical_runtime(self):
        crosswalk_path = _PROBE / 'data' / 'java-preview' / 'crosswalk.tsv'
        runtime_path = _PROBE / 'java-runtime.tsv'
        report_path = _PROBE / 'build' / 'java-defaults-verified' / 'reports' / 'blocks.json'
        if not all(path.is_file() for path in (crosswalk_path, runtime_path, report_path)):
            self.skipTest('本地展台 crosswalk、历史运行回读或官方 Java 报告未安装')
        registry = json.loads(report_path.read_text(encoding='utf-8'))
        defaults = {name: next(s['properties'] for s in registry[name]['states'] if s.get('default'))
                    for name in _NAMES}
        runtime = {_pos(row): row for row in _table(runtime_path)}
        count = Counter()
        for row in _table(crosswalk_path):
            name, props = parse_state(row['java'])
            if name not in _NAMES:
                continue
            with self.subTest(pos=_pos(row), source=row['java']):
                props = defaults[name] | props
                expected, _ = parse_state(row['bedrock_expected'])
                target, states, handled = translate(name, props, expected)
                self.assertEqual(handled, props.keys() - {'waterlogged'})
                self.assertEqual(render_state(target, states), row['bedrock_expected'])
                extra = 'minecraft:water[liquid_depth=0]' if props.get('waterlogged') == 'true' else 'minecraft:air'
                self.assertEqual(row['extra_expected'], extra)
                readback = runtime[_pos(row)]
                self.assertEqual(readback['stage'], 'write_match;verify_match')
                self.assertEqual(readback['bedrock_actual'], row['bedrock_expected'])
                self.assertEqual(readback['extra_actual'], extra)
                count[name] += 1
        self.assertEqual(count, {'minecraft:rail': 20, 'minecraft:powered_rail': 24,
                                 'minecraft:detector_rail': 24, 'minecraft:activator_rail': 24,
                                 'minecraft:redstone_lamp': 2})


if __name__ == '__main__':
    unittest.main()

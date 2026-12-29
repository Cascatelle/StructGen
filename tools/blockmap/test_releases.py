"""验证全库、签名键边界及跨语言逐字段摘要。可选传入 sg_release_test 的日志。"""
from collections import Counter
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
import zlib

from blockmap_rules import Rules, parse_state, render_state
from paths import structgen_root
from release_query import ReleaseMap, decode, load_container
from release_table import encode_v1
from release_v2 import Container

BASE = Path(structgen_root()) / 'data/blockmap'
TARGET = '1.26.60'
FOLDER = BASE / 'releases' / TARGET
INDEX = json.loads((FOLDER / 'index.json').read_bytes())


def checksum(rows):
    # 与 C++ 的 FNV-1a 相同，每个字段末尾补零；包含附加层、质量标签和来源。
    value = 2166136261
    for key, fields in rows.items():
        for byte in ('\0'.join((key, *fields)) + '\0').encode():
            value = ((value ^ byte) * 16777619) & 0xffffffff
    return value


class ReleaseTests(unittest.TestCase):
    def test_all_profiles(self):
        expected = {}
        if os.environ.get('SG_CPP_RELEASE_LOG'):
            text = Path(os.environ['SG_CPP_RELEASE_LOG']).read_text(encoding='utf-8-sig')
            expected = {v: (int(n), int(h)) for v, n, h in re.findall(r'^profile (\S+) (\d+) (\d+)$', text, re.M)}
            self.assertEqual(expected.keys(), INDEX['profiles'].keys())
        cache, totals = {}, Counter()
        for name, record in INDEX['profiles'].items():
            table = ReleaseMap(BASE, name, TARGET)
            if record['table'] not in cache:
                rows = table.rows
                self.assertEqual(list(rows), sorted(rows))
                counts = Counter(row[2] for row in rows.values() if row[3] != 'default')
                counts.update(states=sum(counts.values()), shared=sum(bool(r[4]) for r in rows.values()),
                              defaultAliases=sum(r[3] == 'default' for r in rows.values()),
                              legacyContext=sum(r[3] == 'context' for r in rows.values()))
                for primary, extra, status, origin, shared in rows.values():
                    self.assertEqual(bool(primary), status in ('candidate', 'rail'))
                    self.assertIn(extra, ('', 'minecraft:water[liquid_depth=0]'))
                    self.assertIn(origin, ('', 'context', 'legacy', 'default'))
                    self.assertIn(shared, ('', 'shared'))
                    self.assertNotIn('waterlogged=', primary)
                cache[record['table']] = counts, checksum(rows)
            counts, value = cache[record['table']]
            self.assertEqual(dict(counts), record['stats'])
            if expected:
                self.assertEqual(expected[name], (len(table.rows), value), name)
            totals.update(counts)
        self.assertEqual(dict(totals), INDEX['totals'])
        self.assertEqual(len(cache), INDEX['tableCount'])
        print('profiles', len(INDEX['profiles']), 'physical', len(cache), 'C++ checksums', len(expected))

    def test_rails_through_gate(self):
        gate = Rules(str(BASE))
        count = 0
        for key, row in ReleaseMap(BASE, '26.3', TARGET).rows.items():
            if row[2] != 'rail' or row[3]:
                continue
            out = gate.map(key)
            self.assertEqual(out['kind'], 'ok')
            self.assertFalse(out['gated'])
            self.assertEqual(render_state(out['name'], out['states']), row[0])
            self.assertEqual(bool(row[1]), parse_state(key)[1]['waterlogged'] == 'true')
            count += 1
        self.assertEqual(count, 92)

    def test_source_rename_and_format(self):
        a, b = ReleaseMap(BASE, '1.13', TARGET), ReleaseMap(BASE, '1.14', TARGET)
        key = 'stone_slab[waterlogged=false,type=bottom]'
        self.assertTrue(a.translate(key)['primary'].startswith('minecraft:smooth_stone_slab['))
        self.assertTrue(b.translate(key)['primary'].startswith('minecraft:normal_stone_slab['))
        self.assertEqual(a.translate('2:0')['status'], 'unknown_input')
        self.assertEqual(ReleaseMap(BASE, '1.0', TARGET).translate('95:0')['status'], 'unknown_input')
        self.assertEqual(ReleaseMap(BASE, '1.12.2', TARGET).translate('66:9')['primary'], 'minecraft:rail[rail_direction=9]')
        self.assertEqual(b.translate('rail[shape=north_east]')['primary'], 'minecraft:rail[rail_direction=9]')
        self.assertEqual(b.translate('rail[shape=invalid]')['status'], 'unknown_input')
        for query in ('rail[', 'rail[]', 'rail[shape=north_east,shape=north_east]', 'rail[shape=]'):
            with self.assertRaises(ValueError):
                b.translate(query)

    def test_early_doors(self):
        for version in ('1.0', '1.1'):
            table = ReleaseMap(BASE, version, TARGET)
            for block, name in ((64, 'wooden_door'), (71, 'iron_door')):
                for meta in range(16):
                    direction = ('south', 'west', 'north', 'east')[meta & 3]
                    expected = (f'minecraft:{name}[door_hinge_bit=0,minecraft:cardinal_direction={direction},'
                                f'open_bit={(meta >> 2) & 1},upper_block_bit={meta >> 3}]')
                    self.assertEqual(table.translate(f'{block}:{meta}')['primary'], expected)
        # 1.2 起上半部单独存储铰链，不再重复下半部的低三位。
        later = ReleaseMap(BASE, '1.2.1', TARGET)
        self.assertIn('door_hinge_bit=1', later.translate('64:9')['primary'])
        self.assertEqual(later.translate('64:12')['status'], 'unknown_input')

    def test_legacy_levers(self):
        for version in ('1.0', '1.2.5', '1.3.1', '1.12.2'):
            table = ReleaseMap(BASE, version, TARGET)
            mounts = {5: 'up_north_south', 6: 'up_east_west'}
            if version in ('1.3.1', '1.12.2'):
                mounts.update({0: 'down_east_west', 7: 'down_north_south'})
            for mount, direction in mounts.items():
                for powered in (0, 1):
                    key = f'69:{mount + 8 * powered}'
                    expected = f'minecraft:lever[lever_direction={direction},open_bit={powered}]'
                    self.assertEqual(table.translate(key)['primary'], expected, (version, key))

    def test_legacy_comparators(self):
        for version in ('1.5.1', '1.12.2'):
            table = ReleaseMap(BASE, version, TARGET)
            for meta in range(8):
                direction = ('south', 'west', 'north', 'east')[meta & 3]
                for powered in (0, 1):
                    key = f'149:{meta + 8 * powered}'
                    name = 'powered_comparator' if powered else 'unpowered_comparator'
                    expected = (f'minecraft:{name}[minecraft:cardinal_direction={direction},'
                                f'output_lit_bit={powered},output_subtract_bit={meta >> 2}]')
                    self.assertEqual(table.translate(key)['primary'], expected, (version, key))

    def test_no_fallback(self):
        for v, t in [('1.14-pre1', TARGET), ('1.14', '1.26.70'), ('1.14', '../1.26.60')]:
            with self.assertRaises((FileNotFoundError, KeyError, ValueError)):
                ReleaseMap(BASE, v, t)

    def test_default_target(self):
        doc = json.loads((BASE / 'release_targets.json').read_bytes())
        self.assertEqual(doc.get('default'), TARGET)
        self.assertIn(doc['default'], doc['targets'])

    def test_damaged_or_wrong_table(self):
        payload = (FOLDER / INDEX['container']).read_bytes()
        for data in [payload[:12], payload[:-1], payload + b'junk', payload[:20] + b'bad']:
            with self.assertRaises((ValueError, zlib.error)):
                Container(data, TARGET)
        damaged = bytearray(payload)
        damaged[-1] ^= 1
        with self.assertRaises(ValueError):
            Container(bytes(damaged), TARGET)
        with self.assertRaises(ValueError):
            Container(payload, '1.26.70')
        with self.assertRaises(ValueError):
            load_container(FOLDER, dict(INDEX, containerSha256='0' * 64))
        values = {'minecraft:stone': ['minecraft:stone', '', 'candidate', '', '']}
        legacy = encode_v1(values, TARGET)
        self.assertEqual(decode(legacy, TARGET)['minecraft:stone'],
                         ('minecraft:stone', '', 'candidate', '', ''))
        with self.assertRaises(ValueError):
            decode(legacy, '1.26.70')

    def test_v2_block_groups_are_shared(self):
        self.assertEqual(INDEX['schema'], 2)
        self.assertFalse(list((FOLDER / 'tables').glob('*.sgmap')))
        container = Container((FOLDER / INDEX['container']).read_bytes(), TARGET)
        references = 0
        for table_hash in container._table_entries:
            references += len(container.table_map(table_hash))
        self.assertEqual(len(container._table_entries), INDEX['tableCount'])
        self.assertEqual(len(container._group_entries), INDEX['groupCount'])
        self.assertGreater(references, INDEX['groupCount'])

    def test_json_check_tolerates_git_crlf(self):
        from release_table import save
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'index.json'
            path.write_bytes(b'{\r\n "ok": true\r\n}\r\n')
            save(path, b'{\n "ok": true\n}\n', True)
            with self.assertRaises(ValueError):
                save(path, b'{\n "ok": false\n}\n', True)


if __name__ == '__main__':
    unittest.main()

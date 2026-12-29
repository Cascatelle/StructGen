#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读审计：证明 SG 1.26.60 正式版索引的候选输出有多少被实测/模型/白名单支撑。

用法（需要同工作区的 BDS 历史回读文件）：
    python tools/blockmap/audit_release_evidence.py
可选环境变量：STRUCTGEN_WORKSPACE（工作区根，默认从脚本位置推导）、
STRUCTGEN_PROBE_DIR（StructGenProbe 目录）、STRUCTGEN_AUDIT_OUT（报告输出目录）。
默认输出到 <workspace>/.tmp/sg-release-evidence-audit/，不会改索引或证据输入。
"""
from __future__ import annotations

from collections import Counter, defaultdict, namedtuple
import csv
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
import struct
import zlib

SG_ROOT = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get('STRUCTGEN_WORKSPACE', Path(__file__).resolve().parents[4])).resolve()
OUT = Path(os.environ.get('STRUCTGEN_AUDIT_OUT', ROOT / '.tmp/sg-release-evidence-audit')).resolve()
DATA = SG_ROOT / 'data/blockmap'
INDEX = DATA / 'releases/1.26.60/index.json'
PROBE = Path(os.environ.get('STRUCTGEN_PROBE_DIR', ROOT / 'mods/StructGenProbe')).resolve()
OUT.mkdir(parents=True, exist_ok=True)
AIR = 'minecraft:air'
HEADER = struct.Struct('<8sIII')

CATS = (
    'candidate', 'bds_fixture', 'bds_java', 'bds_union', 'bds_both', 'debug_exact',
    'observed', 'model', 'j2b', 'chunker', 'allow', 'gate_cpp', 'gate_ch', 'gate_changed',
    'unverified', 'model_only', 'none', 'rail', 'rail_bds',
)
Facts = namedtuple('Facts', 'name props model observed j2b chunker allow gate_cpp gate_ch dropped_cpp dropped_ch')
Pair = namedtuple('Pair', 'bds_fixture bds_java bds_union bds_both debug_exact observed model '
                        'j2b chunker allow gate_cpp gate_ch gate_changed unverified model_only none '
                        'drop_primary drop_extra')


def text(value):
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, (int, float)):
        return str(value)
    return str(value)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def load_allow(path: Path):
    doc = load_json(path)
    return {str(name): {str(key): {text(v) for v in values} for key, values in keys.items()}
            for name, keys in doc['blocks'].items()}


@lru_cache(maxsize=None)
def parse_state(value: str):
    value = value.strip()
    if '[' in value:
        if not value.endswith(']'):
            raise ValueError('状态未闭合：' + value)
        name, rest = value.split('[', 1)
        props = {}
        if rest[:-1]:
            for part in rest[:-1].split(','):
                key, sep, item = part.partition('=')
                if not sep or not key or key in props:
                    raise ValueError('非法属性：' + value)
                props[key] = item
        props = tuple(sorted(props.items()))
    else:
        name, props = value, ()
    if ':' not in name:
        name = 'minecraft:' + name
    return name, props


@lru_cache(maxsize=None)
def canonical(value: str) -> str:
    if not value:
        return AIR
    name, props = parse_state(value)
    return name if not props else name + '[' + ','.join(f'{k}={v}' for k, v in props) + ']'


def block_of(state: str) -> str:
    return parse_state(state)[0]


def metric():
    return {'rows': 0, 'all_rows': 0, 'pairs': set(), 'states': set(), 'blocks': set()}


def add_metric(target, pair, primary, explicit):
    if explicit:
        target['rows'] += 1
    target['all_rows'] += 1
    target['pairs'].add(pair)
    target['states'].add(primary)
    target['blocks'].add(block_of(primary))


def metric_json(value):
    return {key: len(value[key]) if isinstance(value[key], set) else value[key] for key in value}


def read_table(path: Path):
    payload = path.read_bytes()
    magic, size, crc, count = HEADER.unpack_from(payload)
    if magic != b'SGBMAP01' or not 0 < size <= (32 << 20):
        raise ValueError('表头异常：' + path)
    raw = zlib.decompress(payload[HEADER.size:])
    if len(raw) != size or zlib.crc32(raw) != crc:
        raise ValueError('正文校验失败：' + path)
    lines = raw.decode('utf-8').splitlines()
    if len(lines) != count + 1:
        raise ValueError('行数不符：' + path)
    rows = [line.split('\t') for line in lines[1:]]
    if any(len(row) != 6 for row in rows):
        raise ValueError('字段数异常：' + path)
    return rows


def read_runtime(path: Path):
    pairs, primary, expected_pairs = set(), set(), set()
    stages, failed, anomalies = Counter(), 0, 0
    actor_rows, actor_ok = 0, 0
    facing_rows, facing_ok = 0, 0
    with path.open(encoding='utf-8', newline='') as stream:
        for row in csv.DictReader(stream, delimiter='\t'):
            stages[row['stage']] += 1
            if 'verify_match' not in row['stage'].split(';'):
                failed += 1
                continue
            actual = (row['bedrock_actual'], row['extra_actual'])
            expected = (row['bedrock_expected'], row['extra_expected'])
            if not all(actual) or not all(expected):
                anomalies += 1
                continue
            if actual != expected:
                anomalies += 1
                continue
            pairs.add((canonical(actual[0]), canonical(actual[1])))
            expected_pairs.add((canonical(expected[0]), canonical(expected[1])))
            primary.add(canonical(actual[0]))
            face = row.get('shulker_facing_expected')
            if face:
                facing_rows += 1
                facing_ok += int(row.get('shulker_facing_immediate') == face and
                                 row.get('shulker_facing_delayed') == face)
            kind = row.get('block_actor_kind')
            if kind:
                actor_rows += 1
                actor_ok += int(row.get('block_actor_kind') == kind and
                                row.get('block_actor_immediate') == row.get('block_actor_expected') and
                                row.get('block_actor_delayed') == row.get('block_actor_expected'))
    return {
        'rows': sum(stages.values()), 'stages': dict(stages), 'failed_rows': failed,
        'verify_match_rows': sum(stages.values()) - failed, 'anomalies': anomalies,
        'pairs': pairs, 'expected_pairs': expected_pairs, 'primary': primary,
        'blocks': {block_of(state) for state in primary},
        'shulker_rows': facing_rows, 'shulker_ok': facing_ok,
        'actor_rows': actor_rows, 'actor_ok': actor_ok,
    }


def read_crosswalk(path: Path):
    statuses, pairs, primary = Counter(), set(), set()
    actor_rows = 0
    with path.open(encoding='utf-8', newline='') as stream:
        for row in csv.DictReader(stream, delimiter='\t'):
            statuses[row['status']] += 1
            pairs.add((canonical(row['bedrock_expected']), canonical(row['extra_expected'])))
            primary.add(canonical(row['bedrock_expected']))
            actor_rows += int(bool(row.get('actor_kind')) or bool(row.get('shulker_facing')))
    return {'rows': sum(statuses.values()), 'statuses': dict(statuses), 'pairs': pairs,
            'primary': primary, 'blocks': {block_of(state) for state in primary},
            'actor_or_facing_rows': actor_rows}


def main():
    index = load_json(INDEX)
    if index['bedrock'] != '1.26.60' or index.get('schema') not in (1, 2):
        raise ValueError('索引版本不符')
    if index['schema'] == 2:
        from release_query import load_container
        container = load_container(INDEX.parent, index)
        table_hashes = {key: key for key in container._table_entries}
        tables = {}
        for name, profile in index['profiles'].items():
            key = profile['table']
            if key not in table_hashes:
                raise ValueError('缺少表：' + name)
            if key not in tables:
                rows = container.table_rows(key)
                tables[key] = [[row_key, *fields] for row_key, fields in rows.items()]
        table_files = [INDEX.parent / index['container']]
        table_hashes_verified = len(table_hashes) == index['tableCount']
    else:
        table_files = sorted((INDEX.parent / 'tables').glob('*.sgmap'))
        tables, table_hashes = {}, {}
        for path in table_files:
            name = path.stem
            digest = sha256(path)
            if digest != name:
                raise ValueError('表文件内容寻址不符：' + path.name)
            tables[name] = read_table(path)
            table_hashes[name] = digest
        for name, profile in index['profiles'].items():
            if profile['table'] not in tables:
                raise ValueError('缺少表：' + name)
        table_hashes_verified = len(table_hashes) == len(table_files)

    fixture = read_runtime(PROBE / 'bedrock-runtime.tsv')
    java_readback = read_runtime(PROBE / 'java-runtime.tsv')
    crosswalk = read_crosswalk(PROBE / 'data/java-preview/crosswalk.tsv')
    debug = load_json(PROBE / 'build/debug26-readback-evidence.json')
    debug_evidence = Counter(row['evidence'] for row in debug['entries'])
    debug_pairs = {(canonical(row['state']), canonical(row['extra'])) for row in debug['entries']
                   if row['evidence'] == 'both_layers_delayed_readback'}
    debug_main = {(canonical(row['state']), canonical(row['extra'])) for row in debug['entries']
                  if row['evidence'] in ('both_layers_delayed_readback', 'main_delayed_readback_only')}
    debug_actor_not_checked = sum(bool(row.get('actor_not_checked')) for row in debug['entries'])
    bds_union = fixture['pairs'] | java_readback['pairs']
    evidence_paths = [PROBE / 'bedrock-runtime.tsv', PROBE / 'java-runtime.tsv',
                      PROBE / 'data/java-preview/crosswalk.tsv',
                      PROBE / 'build/debug26-readback-evidence.json']
    evidence_hashes = {str(path.relative_to(ROOT)): {'bytes': path.stat().st_size, 'sha256': sha256(path)}
                       for path in evidence_paths}

    truth = load_json(DATA / 'bedrock_states.json')
    model = {}
    for name, spec in truth['blocks'].items():
        states = {}
        for key, data in (spec.get('states') or {}).items():
            states[str(key)] = ({
                text(value) for value in (data.get('domain') or [])
            }, {
                text(value) for value in (data.get('observed') or [])
            } if data.get('observed') is not None else set())
        model[name] = states
    j2b = load_allow(DATA / 'j2b_states.json')
    chunker = load_allow(DATA / 'chunker_states.json')

    @lru_cache(maxsize=None)
    def state_facts(value: str):
        name, props = parse_state(value)
        states = model.get(name)
        has_model = bool(states)
        model_ok = name in model
        observed_ok = name in model
        if name not in model:
            model_ok = observed_ok = False
        elif props:
            model_ok = has_model and all(k in states and v in states[k][0] for k, v in props)
            observed_ok = has_model and all(k in states and v in states[k][1] for k, v in props)
        jb = j2b.get(name)
        cb = chunker.get(name)
        j2b_ok = not props or (jb is not None and all(k in jb and v in jb[k] for k, v in props))
        chunker_ok = not props or (cb is not None and all(k in cb and v in cb[k] for k, v in props))
        allow_ok = not props or (
            (jb is not None or cb is not None) and all(
                (jb is not None and k in jb and v in jb[k]) or
                (cb is not None and k in cb and v in cb[k]) for k, v in props))

        def gate(include_chunker):
            if not props:
                return True, ()
            confirm = jb is not None or (include_chunker and cb is not None)
            if not has_model and not confirm:
                return False, tuple(props)
            dropped = []
            for key, item in props:
                ok = has_model and key in states and item in states[key][1]
                if not ok and jb is not None and key in jb and item in jb[key]:
                    ok = True
                if not ok and include_chunker and cb is not None and key in cb and item in cb[key]:
                    ok = True
                if not ok:
                    dropped.append((key, item))
            return not dropped, tuple(dropped)

        gate_cpp, dropped_cpp = gate(False)
        gate_ch, dropped_ch = gate(True)
        return Facts(name, bool(props), model_ok, observed_ok, j2b_ok, chunker_ok, allow_ok,
                     gate_cpp, gate_ch,
                     tuple(dropped_cpp), tuple(dropped_ch))

    @lru_cache(maxsize=None)
    def pair_facts(primary: str, extra: str):
        fp, fe = state_facts(primary), state_facts(extra)
        pair = (primary, extra)
        allow = (fp.props or fe.props) and fp.allow and fe.allow
        choker = (fp.props or fe.props) and fp.chunker and fe.chunker
        observed = fp.observed and fe.observed
        modeled = fp.model and fe.model
        gate_cpp = fp.gate_cpp and fe.gate_cpp
        gate_ch = fp.gate_ch and fe.gate_ch
        unverified = pair not in bds_union and not observed and not allow
        model_only = modeled and pair not in bds_union and not observed and not allow
        none = pair not in bds_union and not observed and not modeled and not allow
        return Pair(
            pair in fixture['pairs'], pair in java_readback['pairs'],
            pair in bds_union, pair in fixture['pairs'] and pair in java_readback['pairs'],
            pair in debug_pairs, observed, modeled, fp.j2b and fe.j2b and (fp.props or fe.props),
            choker, allow, gate_cpp, gate_ch, not gate_cpp, unverified, model_only, none,
            len(fp.dropped_cpp), len(fe.dropped_cpp),
        )

    global_cov = {name: metric() for name in CATS}
    profiles_out, profile_rows = {}, []
    status_rows, origin_rows, shared_rows = Counter(), Counter(), Counter()
    all_rows = missing_profiles = 0
    primary_freq, extra_freq = Counter(), Counter()
    blocks_rows, blocks_pairs = Counter(), defaultdict(set)
    unverified_blocks = Counter()
    gate_changed_blocks = Counter()
    rail_rows = 0
    tier_rows, tier_pairs = Counter(), defaultdict(set)
    tier_states, tier_blocks = defaultdict(set), defaultdict(set)
    gate_primary_changed_rows = gate_extra_changed_rows = 0
    gate_keep_not_observed_rows = gate_keep_no_model_rows = 0
    pair_rows, pair_rows_all = Counter(), Counter()

    for java, profile in index['profiles'].items():
        rows = tables[profile['table']]
        if len(rows) != profile['count']:
            raise ValueError('索引行数不符：' + java)
        prof = {name: metric() for name in CATS}
        prof_counts = Counter()
        for key, primary_raw, extra_raw, status, source, shared in rows:
            all_rows += 1
            explicit = source != 'default'
            if not explicit:
                prof_counts['default_rows'] += 1
            status_rows[(status, source == 'default')] += 1
            origin_rows[source] += 1
            if status not in ('candidate', 'rail') or not primary_raw:
                continue
            primary = canonical(primary_raw)
            extra = canonical(extra_raw) if extra_raw else AIR
            info = pair_facts(primary, extra)
            pair = (primary, extra)
            if status == 'candidate':
                cats = ['candidate']
                flags = {
                    'bds_fixture': info.bds_fixture, 'bds_java': info.bds_java,
                    'bds_union': info.bds_union, 'bds_both': info.bds_both,
                    'debug_exact': info.debug_exact, 'observed': info.observed, 'model': info.model,
                    'j2b': info.j2b, 'chunker': info.chunker, 'allow': info.allow,
                    'gate_cpp': info.gate_cpp, 'gate_ch': info.gate_ch,
                    'gate_changed': info.gate_changed, 'unverified': info.unverified,
                    'model_only': info.model_only, 'none': info.none,
                }
                cats.extend(name for name, on in flags.items() if on)
                for name in cats:
                    add_metric(global_cov[name], pair, primary, explicit)
                    add_metric(prof[name], pair, primary, explicit)
                if explicit:
                    prof_counts['candidate_rows'] += 1
                    primary_freq[primary] += 1
                    extra_freq[extra] += 1
                    tier = ('bds_exact' if info.bds_union else 'observed' if info.observed
                            else 'j2b_chunker' if info.allow else 'model_only' if info.model else 'none')
                    tier_rows[tier] += 1
                    tier_pairs[tier].add(pair)
                    tier_states[tier].add(primary)
                    tier_blocks[tier].add(block_of(primary))
                    gate_primary_changed_rows += info.drop_primary > 0
                    gate_extra_changed_rows += info.drop_extra > 0
                    gate_keep_not_observed_rows += info.gate_cpp and not info.observed
                    gate_keep_no_model_rows += info.gate_cpp and not info.model
                    if info.unverified:
                        unverified_blocks[block_of(primary)] += 1
                    if info.gate_changed:
                        gate_changed_blocks[block_of(primary)] += 1
                    blocks_rows[block_of(primary)] += 1
                    blocks_pairs[block_of(primary)].add(pair)
                    pair_rows[pair] += 1
                else:
                    prof_counts['candidate_default_rows'] += 1
                pair_rows_all[pair] += 1
            else:
                rail_rows += 1
                add_metric(global_cov['rail'], pair, primary, explicit)
                add_metric(prof['rail'], pair, primary, explicit)
                if info.bds_union:
                    add_metric(global_cov['rail_bds'], pair, primary, explicit)
                    add_metric(prof['rail_bds'], pair, primary, explicit)
                if explicit:
                    prof_counts['rail_rows'] += 1
                else:
                    prof_counts['rail_default_rows'] += 1
            if shared:
                shared_rows[(status, 'default' if not explicit else 'explicit')] += 1

        profiles_out[java] = {
            'evidence': profile['evidence'], 'count': profile['count'],
            'stats': profile['stats'], 'row_counts': dict(prof_counts),
            'metrics': {name: metric_json(prof[name]) for name in CATS},
        }
        profile_rows.append((java, profile, prof, prof_counts))

    # 按方块汇总与“全输出覆盖”判定。
    block_full = {}
    for block, pairset in blocks_pairs.items():
        entry = {'block': block, 'candidate_rows': blocks_rows[block], 'candidate_pairs': len(pairset)}
        for cat in ('bds_union', 'observed', 'model', 'allow', 'gate_cpp', 'gate_ch', 'unverified'):
            covered = global_cov[cat]['pairs']
            entry[cat + '_pairs'] = len(pairset & covered)
            entry[cat + '_all'] = pairset <= covered
        block_full[block] = entry

    # 门实际丢弃的属性（按唯一源状态出现次数计）。
    drops = Counter()
    extra_drops = Counter()
    primary_name_only_rows = 0
    for state, count in primary_freq.items():
        facts = state_facts(state)
        if parse_state(state)[1] and len(facts.dropped_cpp) == len(parse_state(state)[1]):
            primary_name_only_rows += count
        for key, value in state_facts(state).dropped_cpp:
            drops[(block_of(state), key, value)] += count
    for state, count in extra_freq.items():
        for key, value in state_facts(state).dropped_cpp:
            extra_drops[(block_of(state), key, value)] += count
    drops.update(extra_drops)

    debug_exact_missing = len(debug_pairs - fixture['pairs'])
    debug_missing_from_union = len(debug_main - bds_union)
    crosswalk_vs_java_expected = {
        'missing_from_java_expected': len(crosswalk['pairs'] - java_readback['expected_pairs']),
        'missing_from_java_actual': len(crosswalk['pairs'] - java_readback['pairs']),
        'java_expected_missing_from_crosswalk': len(java_readback['expected_pairs'] - crosswalk['pairs']),
    }
    all_candidate = global_cov['candidate']
    missing_pairs = sorted(all_candidate['pairs'] - bds_union)
    unverified_pairs = sorted(global_cov['unverified']['pairs'])

    def target_summary(pairs):
        primaries = {primary for primary, _ in pairs}
        extras = {extra for _, extra in pairs}
        return {
            'pairs': len(pairs), 'primaryStates': len(primaries), 'extraStates': len(extras),
            'blocks': len({block_of(primary) for primary in primaries}),
            'withExtra': sum(extra != AIR for _, extra in pairs),
            'layerWrites': len(pairs) + sum(extra != AIR for _, extra in pairs),
            'rows': sum(pair_rows[pair] for pair in pairs),
            'rowsWithDefaults': sum(pair_rows_all[pair] for pair in pairs),
        }

    def tier_of(info):
        if info.bds_union:
            return 'bds_exact'
        if info.observed:
            return 'observed'
        if info.allow:
            return 'j2b_chunker'
        if info.model:
            return 'model_only'
        return 'none'

    missing_tiers = Counter(tier_of(pair_facts(*pair)) for pair in missing_pairs)
    test_plan = {
        'bdsMissing': target_summary(missing_pairs),
        'anyEvidenceMissing': target_summary(unverified_pairs),
        'bdsMissingByTier': dict(missing_tiers),
    }
    explicit_candidate_rows = all_candidate['rows']
    all_candidate_rows = all_candidate['all_rows']
    explicit_mapped_rows = explicit_candidate_rows + global_cov['rail']['rows']
    summary = {
        'schema': 1,
        'inputs': {
            'index': str(INDEX.relative_to(ROOT)), 'indexSha256': sha256(INDEX),
            'tables': len(tables), 'tableBytes': sum(p.stat().st_size for p in table_files),
            'profiles': len(index['profiles']), 'rowsTotal': all_rows,
            'readmeTotals': index['totals'],
            'rowStatuses': {f'{s}|default={d}': n for (s, d), n in sorted(status_rows.items())},
            'origins': dict(origin_rows),
            'statusCountsConfig': {s: sum(n for (st, d), n in status_rows.items() if st == s) for s in
                                   ('candidate', 'rail', 'unmapped', 'context_required', 'filtered', 'dropped')},
            'sharedRows': {f'{s}|{d}': n for (s, d), n in sorted(shared_rows.items())},
            'tableHashesVerified': table_hashes_verified,
        },
        'evidenceSets': {
            'fileHashes': evidence_hashes,
            'fixture': {'rows': fixture['rows'], 'verifyMatch': fixture['verify_match_rows'],
                        'failed': fixture['failed_rows'], 'uniquePairs': len(fixture['pairs']),
                        'uniquePrimary': len(fixture['primary']), 'blocks': len(fixture['blocks'])},
            'javaRuntime': {'rows': java_readback['rows'], 'verifyMatch': java_readback['verify_match_rows'],
                            'failed': java_readback['failed_rows'], 'uniquePairs': len(java_readback['pairs']),
                            'uniquePrimary': len(java_readback['primary']), 'blocks': len(java_readback['blocks'])},
            'unionPairs': len(bds_union), 'bothReadbacksPairs': len(fixture['pairs'] & java_readback['pairs']),
            'debug': {'entries': len(debug['entries']), 'byEvidence': dict(debug_evidence),
                      'exactPairs': len(debug_pairs), 'actorNotCheckedEntries': debug_actor_not_checked},
            'crosswalk': {'rows': crosswalk['rows'], 'statuses': crosswalk['statuses'],
                          'uniquePairs': len(crosswalk['pairs']), 'uniquePrimary': len(crosswalk['primary']),
                          'blocks': len(crosswalk['blocks']), 'actorOrFacingRows': crosswalk['actor_or_facing_rows']},
            'rails': {'modelsStatsVerifiedPairs': truth['sources'].get('railProbe', {}).get('verifiedPairs'),
                      'rows': rail_rows, 'uniquePairs': len(global_cov['rail']['pairs']),
                      'bdsUnionPairs': len(global_cov['rail']['pairs'] & bds_union)},
        },
        'truths': {'blocks': len(model),
                   'withStateModels': sum(bool(states) for states in model.values()),
                   'stateKeys': sum(len(states) for states in model.values()),
                   'observedKeys': sum(1 for states in model.values() for domain, observed in states.values() if observed),
                   'j2bBlocks': len(j2b), 'j2bPairs': sum(len(values) for keys in j2b.values() for values in keys.values()),
                   'chunkerBlocks': len(chunker),
                   'chunkerPairs': sum(len(values) for keys in chunker.values() for values in keys.values()),
                   'chunkerPairsAlsoInJ2b': sum(1 for name, keys in chunker.items() for key, values in keys.items() for value in values
                                                  if name in j2b and key in j2b[name] and value in j2b[name][key]),
                   'chunkerBlocksInJ2b': sum(name in j2b for name in chunker),
                   'observedObservedStats': truth['stats']},
        'candidate': {
            'explicitRows': explicit_candidate_rows, 'allRows': all_candidate_rows,
            'uniquePairs': len(all_candidate['pairs']), 'uniquePrimary': len(all_candidate['states']),
            'uniqueBlocks': len(all_candidate['blocks']),
            'coverage': {name: metric_json(global_cov[name]) for name in CATS},
            'unverifiedRows': global_cov['unverified']['rows'],
            'unverifiedPairs': len(global_cov['unverified']['pairs']),
            'unverifiedBlocks': len(global_cov['unverified']['blocks']),
            'tiers': {tier: {'rows': tier_rows[tier], 'pairs': len(tier_pairs[tier]),
                             'primaryStates': len(tier_states[tier]), 'blocks': len(tier_blocks[tier])}
                      for tier in ('bds_exact', 'observed', 'j2b_chunker', 'model_only', 'none')},
            'blockFullCoverage': {
                cat: sum(entry[cat + '_all'] for entry in block_full.values())
                for cat in ('bds_union', 'observed', 'model', 'allow', 'gate_cpp', 'unverified')
            },
            'blockAnyCoverage': {
                cat: len(pairset) for cat, pairset in {
                    'bds_union': global_cov['bds_union']['blocks'], 'observed': global_cov['observed']['blocks'],
                    'model': global_cov['model']['blocks'], 'allow': global_cov['allow']['blocks'],
                    'gate_cpp': global_cov['gate_cpp']['blocks'], 'unverified': global_cov['unverified']['blocks'],
                }.items()
            },
            'gate': {
                'cppRowsPreserved': global_cov['gate_cpp']['rows'],
                'cppRowsChanged': all_candidate['rows'] - global_cov['gate_cpp']['rows'],
                'cppPairsPreserved': len(global_cov['gate_cpp']['pairs']),
                'cppPairsChanged': len(global_cov['gate_changed']['pairs']),
                'primaryChangedRows': gate_primary_changed_rows,
                'extraChangedRows': gate_extra_changed_rows,
                'primaryNameOnlyRows': primary_name_only_rows,
                'cppKeepButNotObservedRows': gate_keep_not_observed_rows,
                'cppKeepButNoModelRows': gate_keep_no_model_rows,
                'chunkerOnlyExtraRows': global_cov['gate_ch']['rows'] - global_cov['gate_cpp']['rows'],
                'distinctDroppedProperties': len(drops),
                'droppedPropertyOccurrences': sum(drops.values()),
                'topDroppedProperties': [{'block': b, 'key': k, 'value': v, 'rows': n}
                                         for (b, k, v), n in drops.most_common(30)],
            },
            'testPlan': test_plan,
        },
        'debugChecks': {
            'debugExactPairsNotInFixture': debug_exact_missing,
            'debugExactOrMainNotInUnion': debug_missing_from_union,
            'crosswalkVsJavaRuntime': crosswalk_vs_java_expected,
            'fixtureStages': fixture['stages'], 'javaStages': java_readback['stages'],
            'fixtureActor': {'shulkerRows': fixture['shulker_rows'], 'shulkerOk': fixture['shulker_ok'],
                             'actorRows': fixture['actor_rows'], 'actorOk': fixture['actor_ok']},
            'javaActor': {'shulkerRows': java_readback['shulker_rows'], 'shulkerOk': java_readback['shulker_ok'],
                          'actorRows': java_readback['actor_rows'], 'actorOk': java_readback['actor_ok']},
        },
        'profiles': profiles_out,
    }

    (OUT / 'release-evidence-summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    consistency = {key: summary[key] for key in ('inputs', 'evidenceSets', 'truths', 'debugChecks')}
    (OUT / 'readback-consistency.json').write_text(
        json.dumps(consistency, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')

    columns = ['java', 'evidence', 'rows_total', 'rows_explicit', 'rows_default',
               'candidate_rows', 'candidate_default_rows', 'candidate_all_rows', 'candidate_pairs',
               'candidate_primary', 'candidate_blocks', 'bds_rows', 'bds_pairs', 'bds_primary', 'bds_blocks',
               'fixture_rows', 'java_readback_rows', 'both_rows', 'debug_exact_rows',
               'observed_rows', 'observed_pairs', 'observed_blocks', 'model_rows', 'model_pairs',
               'allow_rows', 'allow_pairs', 'j2b_rows', 'chunker_rows', 'gate_cpp_rows', 'gate_cpp_pairs',
               'gate_ch_rows', 'gate_changed_rows', 'unverified_rows', 'unverified_pairs',
               'model_only_rows', 'none_rows', 'rail_rows', 'rail_pairs', 'rail_bds_rows']
    with (OUT / 'release-evidence-by-release.tsv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(columns)
        for java, profile, prof, counts in profile_rows:
            c = prof['candidate']
            writer.writerow([
                java, profile['evidence'], profile['count'],
                profile['count'] - counts['default_rows'], counts['default_rows'],
                c['rows'], counts['candidate_default_rows'], c['all_rows'], len(c['pairs']),
                len(c['states']), len(c['blocks']),
                prof['bds_union']['rows'], len(prof['bds_union']['pairs']),
                len(prof['bds_union']['states']), len(prof['bds_union']['blocks']),
                prof['bds_fixture']['rows'], prof['bds_java']['rows'], prof['bds_both']['rows'],
                prof['debug_exact']['rows'], prof['observed']['rows'], len(prof['observed']['pairs']),
                len(prof['observed']['blocks']), prof['model']['rows'], len(prof['model']['pairs']),
                prof['allow']['rows'], len(prof['allow']['pairs']), prof['j2b']['rows'],
                prof['chunker']['rows'], prof['gate_cpp']['rows'], len(prof['gate_cpp']['pairs']),
                prof['gate_ch']['rows'], prof['gate_changed']['rows'], prof['unverified']['rows'],
                len(prof['unverified']['pairs']), prof['model_only']['rows'], prof['none']['rows'],
                counts['rail_rows'], len(prof['rail']['pairs']), prof['rail_bds']['rows'],
            ])

    block_columns = ['block', 'candidate_rows', 'candidate_pairs', 'bds_pairs', 'bds_all', 'observed_pairs',
                     'observed_all', 'model_pairs', 'model_all', 'allow_pairs', 'allow_all', 'gate_cpp_pairs',
                     'gate_cpp_all', 'gate_ch_all', 'unverified_pairs', 'unverified_all',
                     'unverified_rows', 'gate_changed_rows', 'in_bedrock_states', 'in_j2b', 'in_chunker']
    with (OUT / 'release-evidence-by-block.tsv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(block_columns)
        for block, entry in sorted(block_full.items(), key=lambda item: (-item[1]['candidate_rows'], item[0])):
            writer.writerow([block, entry['candidate_rows'], entry['candidate_pairs'],
                             entry['bds_union_pairs'], entry['bds_union_all'], entry['observed_pairs'],
                             entry['observed_all'], entry['model_pairs'], entry['model_all'],
                             entry['allow_pairs'], entry['allow_all'], entry['gate_cpp_pairs'],
                             entry['gate_cpp_all'], entry['gate_ch_all'], entry['unverified_pairs'],
                             entry['unverified_all'], unverified_blocks[block], gate_changed_blocks[block],
                             block in model, block in j2b, block in chunker])

    def write_pair_file(name, pairs):
        with (OUT / name).open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
            writer.writerow(['primary', 'extra', 'rows', 'rowsWithDefaults', 'block', 'tier',
                             'bdsFixture', 'bdsJava', 'observed', 'model', 'j2b', 'chunker',
                             'allowUnion', 'gateCpp', 'gateCh'])
            for primary, extra in pairs:
                info = pair_facts(primary, extra)
                tier = ('bds_exact' if info.bds_union else 'observed' if info.observed
                        else 'j2b_chunker' if info.allow else 'model_only' if info.model else 'none')
                writer.writerow([primary, extra, pair_rows[(primary, extra)],
                                 pair_rows_all[(primary, extra)], block_of(primary), tier,
                                 info.bds_fixture, info.bds_java, info.observed, info.model, info.j2b,
                                 info.chunker, info.allow, info.gate_cpp, info.gate_ch])

    write_pair_file('bds-missing-pairs.tsv', missing_pairs)
    write_pair_file('unverified-pairs.tsv', unverified_pairs)

    print(json.dumps({
        'rowsTotal': all_rows, 'candidateExplicit': explicit_candidate_rows,
        'candidateAll': all_candidate_rows, 'candidateUniquePairs': len(all_candidate['pairs']),
        'candidateUniquePrimary': len(all_candidate['states']), 'candidateBlocks': len(all_candidate['blocks']),
        'bdsUnion': len(bds_union), 'bdsCoverage': metric_json(global_cov['bds_union']),
        'observedCoverage': metric_json(global_cov['observed']), 'modelCoverage': metric_json(global_cov['model']),
        'gateCpp': metric_json(global_cov['gate_cpp']), 'unverified': metric_json(global_cov['unverified']),
        'tiers': summary['candidate']['tiers'],
    }, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

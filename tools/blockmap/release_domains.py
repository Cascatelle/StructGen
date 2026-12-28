"""逐版构造输入集合。资源名、注册表状态和旧 id:meta 是三种不同的证据。"""
from itertools import product
from pathlib import Path
import json
import math
import zipfile

from blockmap_rules import parse_state, render_state
from release_sources import references, version_key
from vanilla_archive import digest

NAMESPACE = 'minecraft:'
STATE_FOLDER = 'assets/minecraft/blockstates/'
MAX_STATES_PER_BLOCK = 65536


def read(path):
    return json.loads(Path(path).read_bytes())


def verify_references(folder, names):
    lock = read(Path(__file__).with_name('release_sources.lock.json'))
    for key, url in references(names):
        if lock[key]['url'] != url or digest(folder / key, 'sha256') != lock[key]['sha256']:
            raise ValueError('注册表证据未锁定或文件漂移：' + key)


def inspect_jar(jar):
    with zipfile.ZipFile(jar) as z:
        files = set(z.namelist())
        assets = {x[len(STATE_FOLDER):-5] for x in files if x.startswith(STATE_FOLDER) and x.endswith('.json')}
        info = json.loads(z.read('version.json')) if 'version.json' in files else {}
        lang = next((x for x in sorted(files) if x.lower().endswith('/en_us.lang')), None)
        keys = {line.split('=', 1)[0] for line in z.read(lang).decode('utf8', 'replace').splitlines()
                if line.startswith('tile.')} if lang else set()
    return assets, info, keys


def prismarine13(folder, version, assets):
    # 1.13.1 和 .2 均增加死珊瑚；不可沿用 1.13 的 593 个 ID。
    ref = '1.13' if version == '1.13' else '1.13.2'
    definitions = {}
    for record in read(folder / 'pc' / (ref + '.json')):
        domains = {}
        for field in record['states']:
            count = field['num_values']
            if field['type'] == 'bool':
                values = ['true', 'false']
            elif field['type'] == 'int':
                values = [str(i) for i in range(count)]
            else:
                values = field['values']
            if count != len(values):
                raise ValueError('枚举长度异常：' + record['name'])
            domains[field['name']] = values
        if math.prod(map(len, domains.values())) != record['maxStateId'] - record['minStateId'] + 1:
            raise ValueError('注册表排列数不符：' + record['name'])
        definitions[record['name']] = (domains, None)
    if set(definitions) != assets - {'item_frame'}:
        raise ValueError('1.13 系列方块名称与对应 JAR 不符')
    protocol = next(r for r in read(folder / 'pc/protocol.json') if r['minecraftVersion'] == version)
    return definitions, protocol['dataVersion'], 'pc-' + ref


def modern(folder, version, assets, info):
    if version_key(version) < (1, 14):
        return prismarine13(folder, version, assets)
    meta = read(folder / version / 'version.json')
    if meta['id'] != version or meta['type'] != 'release' or info['world_version'] != meta['data_version']:
        raise ValueError('JAR 版本与注册表版本不符：' + version)
    names = set(read(folder / version / 'names.json'))
    definitions = read(folder / version / 'blocks.json')
    if not names or set(definitions) - names or names - assets:
        raise ValueError('注册表名称与本版原版资源不符：' + version)
    # 旧版摘要省略无属性方块，不能把这类 ID 当作不存在。
    return {name: definitions.get(name, ({}, {})) for name in sorted(names)}, meta['data_version'], 'mcmeta'


def modern_rows(definitions):
    for name, (domains, default) in sorted(definitions.items()):
        if default is not None and (default.keys() != domains.keys() or
                                    any(default[k] not in values for k, values in domains.items())):
            raise ValueError('默认值异常：' + name)
        if any(not values or len(set(values)) != len(values) for values in domains.values()):
            raise ValueError('非法属性值域：' + name)
        if math.prod(map(len, domains.values())) > MAX_STATES_PER_BLOCK:
            raise ValueError('单方块状态数量过大：' + name)
        keys = sorted(domains)
        for values in product(*(domains[k] for k in keys)):
            props = dict(zip(keys, values))
            full = NAMESPACE + name
            yield render_state(full, props), full, props, ''
        if domains and default is not None:
            yield NAMESPACE + name, NAMESPACE + name, default, 'default'


# 1.7 之前没有完整的逐补丁注册表。下列门限只缩小旧编号候选，绝不宣称精确回读。
EARLY_MAX = {0: 122, 1: 122, 2: 124, 3: 136, 4: 145, 5: 158, 6: 173}
DOORS = {64, 71, 193, 194, 195, 196, 197}
CONTEXT = DOORS | {26, 54, 55, 63, 68, 85, 101, 102, 106, 113, 132, 139, 140, 144, 146,
                   160, 175, 176, 177, 188, 189, 190, 191, 192}


def numeric_allowed(minor, block, meta):
    # 针对实际发生过重用的编号/位作显式限制。没有证据的历史输入宁可不产出。
    if minor < 7 and (block > EARLY_MAX[minor] or block == 95):
        return False  # 旧锁箱和后来的染色玻璃不能混用。
    if minor < 8 and (block in (1, 19) and meta or block in (165, 166, 167, 168, 169)):
        return False
    if minor < 7 and ((block == 12 and meta) or (block in (5, 6) and meta % 8 >= 4)):
        return False
    if minor < 2 and (block in DOORS or (block in (5, 6, 17, 18) and meta % 4 == 3)):
        return False
    if minor < 3 and ((block == 17 and meta >= 4) or block in (125, 126)):
        return False
    if minor < 2 and block == 5 and meta:
        return False
    if minor < 5 and block in (43, 44) and meta % 8 == 7:
        return False
    if minor < 7 and block == 38 and meta > 0:
        return False
    return True


def legacy_rows(folder, version, lang, old):
    minor = version_key(version)[1]
    family = '1.' + str(max(7, minor))
    blocks = {row['id']: row['name'] for row in read(folder / 'pc' / (family + '.json'))}
    if 'tile.rail.name' not in lang:
        raise ValueError('旧版核心包缺少铁轨证据：' + version)
    if minor == 10:
        blocks.update({213: 'magma', 214: 'nether_wart_block', 215: 'red_nether_brick',
                       216: 'bone_block', 217: 'structure_void'})
    if minor < 2:
        # 1.0/1.1 门的上下半都存方向和开关，只有 0x8 区分上下；不能套用后来的上半铰链位。
        for block, name in ((64, 'oak_door'), (71, 'iron_door')):
            for meta in range(16):
                props = {'facing': ('east', 'south', 'west', 'north')[meta & 3],
                         'half': 'upper' if meta & 8 else 'lower', 'hinge': 'left',
                         'open': 'true' if meta & 4 else 'false', 'powered': 'false'}
                yield f'{block}:{meta}', NAMESPACE + name, props, 'legacy'
    for key, source in sorted(old.items()):
        block, meta = map(int, key.split(':'))
        if block not in blocks or not numeric_allowed(minor, block, meta):
            continue
        if block == 157 and 'tile.activatorRail.name' not in lang:
            continue
        name, props = parse_state(source)
        flag = 'context' if block in CONTEXT or name.endswith('_stairs') else 'legacy'
        if block == 149:
            # 149 本身也能通电；方向和减法模式仍取低三位。
            props['powered'] = 'true' if meta & 8 else 'false'
        if block == 69:
            # 按原版扁平化方向保留手柄姿态：X 轴向西，Z 轴向北。1.3 起才有顶挂。
            mount = meta & 7
            if mount in (5, 6) or (minor >= 3 and mount in (0, 7)):
                props['facing'] = 'west' if mount in (0, 6) else 'north'
        if name.endswith('_stairs'):
            # 旧楼梯角由邻居决定。单格输入不应固定成 outer_right。
            props['shape'] = 'straight'
        if name == 'minecraft:iron_trapdoor':
            # 单格元数据不含电源，目标仅保留开关、方向和上下半部。
            props['powered'] = 'false'
            flag = 'context'
        yield key, name, props, flag


def sources(archive, index):
    folder = archive / 'references'
    verify_references(folder, index['rows'])
    old = read(folder / 'pc/legacy.json')['blocks']
    for v in sorted(index['rows'], key=version_key):
        row = index['rows'][v]
        assets, info, lang = inspect_jar(archive / 'jars' / (row['client'] + '.jar'))
        record = {'java': v, 'client': row['client'], 'assetCount': len(assets)}
        if version_key(v) < (1, 13):
            record.update(kind='numeric', evidence='early-derived' if version_key(v) < (1, 7) else 'family-derived',
                          languageKeys=len(lang), dataVersion=info.get('world_version'))
            yield record, legacy_rows(folder, v, lang, old)
        else:
            defs, dv, evidence = modern(folder, v, assets, info)
            record.update(kind='named', dataVersion=dv, evidence=evidence, names=len(defs))
            yield record, modern_rows(defs)

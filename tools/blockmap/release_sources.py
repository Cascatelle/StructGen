"""锁定可重建的 Java 正式版证据：原版 JAR + 同版注册表摘要 + 旧数字格式交叉表。"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import time
import urllib.request
from pathlib import Path

from vanilla_archive import digest, put_json, verify

PC_REV = '0472b895985a7be903a86dfd8ce814c1edb8d8d2'
PC = f'https://raw.githubusercontent.com/PrismarineJS/minecraft-data/{PC_REV}/data/pc'
MC = 'https://raw.githubusercontent.com/misode/mcmeta'
LIMIT = 8 << 20  # 每份公开 JSON 的最大字节数，超过需人工检查格式变化。


def version_key(name):
    if not re.fullmatch(r'\d+\.\d+(?:\.\d+)?', name):
        raise ValueError('不支持的正式版 ID：' + name)
    return tuple(map(int, name.split('.')))


def releases(root, recheck=True):
    index = json.loads((root / 'releases.json').read_bytes())
    key = json.loads((root / 'current.json').read_bytes())['sha256']
    if index['manifest'] != key or not re.fullmatch('[0-9a-f]{64}', key):
        raise ValueError('版本清单与正式版账本不匹配')
    manifest = root / 'manifests' / (key + '.json')
    if digest(manifest, 'sha256') != key:
        raise ValueError('原始清单受损')
    official = {r['id']: r for r in json.loads(manifest.read_bytes())['versions'] if r['type'] == 'release'}
    rows = index['rows']
    if rows.keys() != official.keys() or index['total'] != len(official):
        raise ValueError('正式版不完整，请先结束 PCL 采集')
    for name, row in rows.items():
        version_key(name)
        sha = official[name]['sha1']
        if row['type'] != 'release' or row['status'] != 'verified' or row['sha1'] != sha or row['id'] != name:
            raise ValueError('未验证的版本：' + name)
        meta = root / 'meta' / (sha + '.json')
        if not verify(meta, sha):
            raise ValueError('版本元数据损坏：' + name)
        info = json.loads(meta.read_bytes())
        client = info['downloads']['client']
        if info['id'] != name or client['sha1'] != row['client'] or client['size'] != row['size']:
            raise ValueError('客户端身份不符：' + name)
        if recheck and not verify(root / 'jars' / (row['client'] + '.jar'), row['client'], row['size']):
            raise ValueError('客户端损坏：' + name)
    return index


def references(names):
    yield 'pc/legacy.json', PC + '/common/legacy.json'
    yield 'pc/protocol.json', PC + '/common/protocolVersions.json'
    for v in ('1.7', '1.8', '1.9', '1.10', '1.11', '1.12', '1.13', '1.13.2'):
        yield 'pc/' + v + '.json', f'{PC}/{v}/blocks.json'
    for v in sorted(names, key=version_key):
        if version_key(v) < (1, 14):
            continue
        yield f'{v}/version.json', f'{MC}/{v}-summary/version.json'
        yield f'{v}/blocks.json', f'{MC}/{v}-summary/blocks/data.json'
        yield f'{v}/names.json', f'{MC}/{v}-registries/block/data.json'


def collect_ref(root, lock, entry):
    name, url = entry
    path = root / name
    expected = lock.get(name)
    if expected and expected['url'] != url:
        raise ValueError(f'参考数据地址变化，请复核：{name}')
    if path.exists() and expected and digest(path, 'sha256') == expected['sha256']:
        return name, expected
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'StructGen-block-registry/1'})
            with urllib.request.urlopen(request, timeout=22) as res:
                data = res.read(LIMIT + 1)
            if len(data) > LIMIT or not isinstance(json.loads(data), (list, dict)):
                raise ValueError(f'参考数据非预期：{name}')
            sha = hashlib.sha256(data).hexdigest()
            if expected and sha != expected['sha256']:
                raise ValueError(f'上游内容变化，拒绝替换：{name}')
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix('.part')
            temp.write_bytes(data)
            os.replace(temp, path)
            return name, {'sha256': sha, 'url': url}
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--update-lock', action='store_true', help='允许增加尚未锁定的参考数据，不覆盖已有摘要')
    args = parser.parse_args()
    index = releases(args.archive)
    dest = args.archive / 'references'
    lockfile = Path(__file__).with_name('release_sources.lock.json')
    lock = json.loads(lockfile.read_bytes()) if lockfile.is_file() else {}
    refs = dict(references(index['rows']))
    if not args.update_lock and refs.keys() - lock.keys():
        parser.error('发现未锁定的参考数据，请先审核再使用 --update-lock')
    errors = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        work = {pool.submit(collect_ref, dest, lock, pair): pair[0] for pair in refs.items()}
        for job in concurrent.futures.as_completed(work):
            try:
                name, record = job.result()
                lock[name] = record
            except (OSError, ValueError) as error:
                errors.append(work[job])
                print('失败', work[job], error, flush=True)
    if args.update_lock:
        put_json(lockfile, lock)
    print('参考数据核验通过', len(refs) - len(errors), '/', len(refs))
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())

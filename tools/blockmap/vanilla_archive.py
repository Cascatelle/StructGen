"""通过 Windows PowerShell 和 PCL CE 的公开下载函数，建立 Java 正式版原版资料库。

仅取 Mojang 清单、版本 JSON、客户端 JAR；不下载音频、依赖或服务端，不执行游戏。
按上游散列存储；中断后重复运行即可续采。所有原版内容均置于 SG 仓库外。
"""
import argparse
import concurrent.futures as futures
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import urlsplit
import uuid

MANIFEST = 'https://piston-meta.mojang.com/mc/game/version_manifest_v2.json'
PCL_SHA256 = '493ead8f8b0135a7f8abb31be385c075167c0e0aa93effdf7cd0f37a9824ff49'
MIN_FREE = 8 << 30  # 保留至少 8 GiB，给工作区构建及临时文件留空间。
MAX_JAR = 128 << 20  # 每个客户端对象的预算，未来版本超出时显式复核。
MAX_META = 8 << 20
RETRIES = 3


def digest(path, method='sha1'):
    h = hashlib.new(method)
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def put_json(path, value):
    tmp = path.with_name(f'{path.name}.{uuid.uuid4().hex}.part')
    with tmp.open('x', encoding='utf-8', newline='\n') as out:
        json.dump(value, out, sort_keys=True, ensure_ascii=False, indent=1)
        out.write('\n')
    os.replace(tmp, path)


def check_ref(info, jar=False):
    sha = info['sha1']
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('缺少合法的官方文件摘要')
    u = urlsplit(info['url'])
    sites = {'piston-data.mojang.com', 'launcher.mojang.com'} if jar else {'piston-meta.mojang.com'}
    prefix = '/v1/objects/' if jar else '/v1/packages/'
    if u.scheme != 'https' or u.netloc not in sites or not u.path.startswith(prefix + sha + '/'):
        raise ValueError('非预期对象地址：' + info['url'])
    if jar and not 0 < info['size'] <= MAX_JAR:
        raise ValueError('客户端大小超预算')
    return sha


def verify(file, sha, size=None):
    if not file.is_file():
        return False
    actual = file.stat().st_size
    return (actual == size if size is not None else 0 < actual <= MAX_META) and digest(file) == sha


class Worker:
    def __init__(self, directory, launcher):
        self.path = directory / uuid.uuid4().hex
        self.path.mkdir()
        self.app = self.path / launcher.name
        shutil.copyfile(launcher, self.app)
        if digest(self.app, 'sha256') != PCL_SHA256:
            raise ValueError('PCL CE 文件与已确认的 2.10.5 x64 不一致')
        self.proc = None

    def close(self):
        if self.proc is None:
            return
        proc, self.proc = self.proc, None
        proc.stdin.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()

    def start(self):
        self.close()
        script = Path(__file__).with_name('pcl_client.ps1').resolve()
        args = ['powershell.exe', '-NoProfile', '-NonInteractive', '-File', str(script), str(self.app)]
        self.proc = subprocess.Popen(args, cwd=self.path, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, encoding='utf-8', errors='replace')
        if self.proc.stdout.readline().strip() != 'READY':
            raise RuntimeError('无法加载 PCL CE 下载入口')

    def download(self, url):
        if not self.proc or self.proc.poll() is not None:
            self.start()
        dest = self.path / (uuid.uuid4().hex + '.part')
        self.proc.stdin.write(json.dumps({'url': url, 'name': dest.name}) + '\n')
        self.proc.stdin.flush()
        status = self.proc.stdout.readline().strip()
        if status != 'OK':
            raise OSError(status[:300] or 'PCL CE 下载进程已退出')
        return dest


class Archive:
    def __init__(self, root, launcher, local, jobs):
        self.root = root
        self.local = local
        self.launcher = launcher
        self.jobs = jobs
        self.thread = threading.local()
        self.pool = []
        for name in ('meta', 'jars', 'manifests', 'staging'):
            (root / name).mkdir(exist_ok=True, parents=True)

    def worker(self):
        if not getattr(self.thread, 'worker', None):
            self.thread.worker = Worker(self.root / 'staging', self.launcher)
            self.pool.append(self.thread.worker)
        return self.thread.worker

    def manifest(self, refresh):
        current = self.root / 'current.json'
        if refresh or not current.exists():
            tmp = self.worker().download(MANIFEST)
            if not 0 < tmp.stat().st_size <= MAX_META:
                raise ValueError('版本清单大小异常')
            data = json.loads(tmp.read_bytes())
            if not data.get('versions') or len({x['id'] for x in data['versions']}) != len(data['versions']):
                raise ValueError('版本清单为空或 ID 重复')
            for version in data['versions']:
                check_ref(version)
            key = digest(tmp, 'sha256')
            target = self.root / 'manifests' / (key + '.json')
            os.replace(tmp, target)
            put_json(current, {'sha256': key, 'url': MANIFEST})
        key = json.loads(current.read_bytes())['sha256']
        if not re.fullmatch('[a-f0-9]{64}', key):
            raise ValueError('清单索引无效')
        source = self.root / 'manifests' / (key + '.json')
        if digest(source, 'sha256') != key:
            raise ValueError('清单受损，请重新获取')
        return key, json.loads(source.read_bytes())['versions']

    def retrieve(self, ref, jar):
        sha = check_ref(ref, jar)
        size = ref['size'] if jar else None
        dest = self.root / ('jars' if jar else 'meta') / (sha + ('.jar' if jar else '.json'))
        if verify(dest, sha, size):
            return dest, 'cached'
        if shutil.disk_usage(self.root).free < MIN_FREE + self.jobs * MAX_JAR:
            raise OSError('磁盘余量不足，停止下载')
        if jar and sha in self.local:
            temp = self.root / 'staging' / (uuid.uuid4().hex + '.part')
            shutil.copyfile(self.local[sha], temp)
            if verify(temp, sha, size):
                os.replace(temp, dest)
                return dest, 'local-verified'
        for attempt in range(RETRIES):
            try:
                temp = self.worker().download(ref['url'])
                if not verify(temp, sha, size):
                    raise OSError(f'长度或摘要不符：{temp.stat().st_size} / {size} ({temp.name})')
                os.replace(temp, dest)
                return dest, 'pcl'
            except OSError:
                if attempt + 1 == RETRIES:
                    raise
                time.sleep(2 ** attempt)

    def fetch(self, record, metadata_only):
        row = {k: record[k] for k in ('id', 'type', 'releaseTime', 'sha1')}
        try:
            file, _ = self.retrieve(record, False)
            meta = json.loads(file.read_bytes())
            if meta['id'] != row['id']:
                raise ValueError('版本 ID 不符')
            jar = meta['downloads']['client']
            row.update(client=check_ref(jar, True), size=jar['size'])
            if not metadata_only:
                _, row['via'] = self.retrieve(jar, True)
            row['status'] = 'metadata' if metadata_only else 'verified'
        except (OSError, RuntimeError, KeyError, ValueError, TypeError) as exc:
            row.update(status='failed', error=str(exc)[:350])
        return row

    def run(self, args):
        key, all_versions = self.manifest(args.refresh)
        releases = [v for v in all_versions if v['type'] == 'release']
        selected = [v for v in releases if not args.version or v['id'] in args.version]
        if not selected:
            raise ValueError('没有匹配的 Java 正式版')
        if set(args.version) - {v['id'] for v in selected}:
            raise ValueError('指定版本不在此份 Mojang 正式版清单中')
        print(f'清单 {key}，正式版 {len(selected)}/{len(releases)}，并发 {self.jobs}', flush=True)
        result, failures = {}, 0
        with futures.ThreadPoolExecutor(self.jobs) as workers:
            pending = [workers.submit(self.fetch, v, args.metadata_only) for v in selected]
            for job in futures.as_completed(pending):
                row = job.result()
                result[row['id']] = row
                if row['status'] == 'failed':
                    print('失败', row['id'], row['error'], flush=True)
                    failures += 1
                if len(result) % 20 == 0 or len(result) == len(selected):
                    print(f'{len(result)}/{len(selected)}，失败 {failures}，已核验大小 {sum(r["size"] for r in result.values() if r["status"] == "verified") / (1<<30):.3f} GiB', flush=True)
                    put_json(self.root / args.report, {'manifest': key, 'total': len(releases), 'rows': result})
        return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pcl', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--local-versions', type=Path, help='只校验和导入已有客户端 JAR，不写启动器目录')
    parser.add_argument('--jobs', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--metadata-only', action='store_true')
    parser.add_argument('--refresh', action='store_true', help='刷新清单，旧清单仍保留')
    parser.add_argument('--version', action='append', default=[])
    args = parser.parse_args()
    root = args.archive.resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[2]):
        parser.error('原版仓库必须放在 StructGen 仓库外')
    if digest(args.pcl, 'sha256') != PCL_SHA256:
        parser.error('只支持已验证的 PCL CE 2.10.5 x64，其他版本需先复核公开入口')
    local = {}
    if args.local_versions:
        for path in args.local_versions.glob('*/*.jar'):
            if path.stem == path.parent.name and path.stat().st_size <= MAX_JAR:
                local[digest(path)] = path
    args.report = ('subset-' if args.version else '') + ('release-meta.json' if args.metadata_only else 'releases.json')
    archive = Archive(root, args.pcl.resolve(), local, args.jobs)
    try:
        return archive.run(args)
    finally:
        for w in archive.pool:
            w.close()


if __name__ == '__main__':
    raise SystemExit(main())

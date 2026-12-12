#!/usr/bin/env python3
"""校验 TV 两个 node 载荷与 server/drpy 源码一致。

为什么需要：node-payload-drpy.zip / node-payload-park.zip 是**入库文件**，
APK 构建只断言"zip 在包内"、不比对内容。改了 server/drpy/*.js 不重打载荷，
CI 全绿、TV 用户拿到的还是旧引擎（实测踩过：park-host.js 源码 12-12、
载荷里还是 12-11）。

用法：
    python3 client/apps/tv/check-payload.py          # 不一致时 exit 1
    python3 client/apps/tv/check-payload.py -q       # 只报错
"""
import hashlib
import sys
import zipfile
from pathlib import Path

TV = Path(__file__).resolve().parent
ROOT = TV.parent.parent.parent
DRPY = ROOT / 'server' / 'drpy'
ASSETS = TV / 'app' / 'src' / 'main' / 'assets'

# 与两个 build-*-payload.ps1 的清单保持一致；改清单时三处一起改
SETS = {
    'node-payload-drpy.zip': [
        'server.js', 'host.js', 'worker.js',
        'sync-http.js', 'sync-http-worker.js',
        'park-engine.js', 'park-host.js', 'hgx-engine.js', 'hgx-host.js',
        'package.json', 'package-lock.json',
    ],
    'node-payload-park.zip': [
        'park-server.js', 'park-engine.js', 'park-host.js',
        'hgx-engine.js', 'hgx-host.js',
        'sync-http.js', 'sync-http-worker.js',
    ],
}


def main() -> int:
    bad = []
    for zip_name, files in SETS.items():
        files = list(files)
        # drpy 载荷还递归复制 server/drpy/lib/（compat.js、gbk.js…），
        # 不纳入校验的话 lib 改了不会触发重打。
        if zip_name == 'node-payload-drpy.zip':
            lib_dir = DRPY / 'lib'
            if lib_dir.is_dir():
                for f in sorted(lib_dir.rglob('*')):
                    if f.is_file() and f.name != '.gitkeep':
                        files.append('lib/' + f.relative_to(lib_dir).as_posix())
        zp = ASSETS / zip_name
        if not zp.exists():
            bad.append(f'缺 {zip_name}')
            continue
        with zipfile.ZipFile(zp) as z:
            names = set(z.namelist())
            for f in files:
                src = DRPY / f
                if not src.exists():
                    bad.append(f'源码缺 server/drpy/{f}')
                    continue
                if f not in names:
                    bad.append(f'{zip_name} 缺 {f}')
                    continue
                h1 = hashlib.sha256(src.read_bytes()).hexdigest()
                h2 = hashlib.sha256(z.read(f)).hexdigest()
                if h1 != h2:
                    bad.append(f'{zip_name}/{f} 与源码不一致')

    if bad:
        print('TV 载荷与 server/drpy 不一致：', file=sys.stderr)
        for b in bad:
            print('  - ' + b, file=sys.stderr)
        print(
            '先重打：pwsh -File client/apps/tv/build-drpy-payload.ps1; '
            'pwsh -File client/apps/tv/build-park-payload.ps1',
            file=sys.stderr,
        )
        return 1

    if '-q' not in sys.argv:
        print('TV 载荷校验通过（与 server/drpy 一致）')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

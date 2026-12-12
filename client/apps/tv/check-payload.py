#!/usr/bin/env python3
"""校验 TV 两个 node 载荷与 deploy/payloads 契约一致。

为什么需要：node-payload-drpy.zip / node-payload-park.zip 是**入库文件**，
APK 构建只断言"zip 在包内"、不比对内容。改了 server/drpy/*.js 不重打载荷，
CI 全绿、TV 用户拿到的还是旧引擎（实测踩过：park-host.js 源码 12-12、
载荷里还是 12-11）。

2026-12-12 起不再手写文件清单：直接读 `deploy/payloads/drpy.json` /
`park.json`，源码新增文件如果没被契约覆盖，这里会和 verify.ps1 一样报错。

用法：
    python3 client/apps/tv/check-payload.py          # 不一致时 exit 1
    python3 client/apps/tv/check-payload.py -q       # 只报错
"""
import fnmatch
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

TV = Path(__file__).resolve().parent
ROOT = TV.parent.parent.parent
ASSETS = TV / "app" / "src" / "main" / "assets"
CONTRACTS = ROOT / "deploy" / "payloads"


def matches(rel: str, patterns) -> bool:
    return any(fnmatch.fnmatch(rel, p) for p in patterns or [] if p)


def contract_files(contract):
    """返回 (include 命中且未 exclude 的文件, 未归属文件)。"""
    source = ROOT / contract["source"]
    if not source.is_dir():
        raise SystemExit(f"源目录不存在：{contract['source']}")
    include = contract.get("include") or []
    exclude = contract.get("exclude") or []
    files, unclaimed = [], []
    for dirpath, dirnames, filenames in os.walk(source):
        rel_dir = Path(dirpath).relative_to(source).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir + "/"
        # 目录命中 exclude 就整棵剪掉，避免走进 node_modules
        dirnames[:] = [
            d for d in dirnames
            if not matches(rel_dir + d + "/", exclude)
        ]
        for name in filenames:
            rel = rel_dir + name
            if matches(rel, exclude):
                continue
            if matches(rel, include):
                files.append(rel)
            else:
                unclaimed.append(rel)
    return sorted(files), sorted(unclaimed)


def main() -> int:
    quiet = "-q" in sys.argv
    sets = {
        "node-payload-drpy.zip": "drpy",
        "node-payload-park.zip": "park",
    }
    bad = []
    for zip_name, contract_id in sets.items():
        cpath = CONTRACTS / f"{contract_id}.json"
        contract = json.loads(cpath.read_text(encoding="utf-8"))
        files, unclaimed = contract_files(contract)
        if unclaimed:
            bad.append(
                f"{contract_id} 有未归属文件（先补 deploy/payloads/{contract_id}.json）："
                + ", ".join(unclaimed)
            )

        # TV 是“上游 + 补丁”包：默认全量比；显式 tvCompare 时只比核心
        # 引擎、lib/*、package*.json，README/park-server 不参与。
        compare = contract.get("tvCompare") or contract.get("compare") or files
        compare = [f for f in files if matches(f, compare)]
        compare_exclude = contract.get("compareExclude") or []
        compare = [f for f in compare if not matches(f, compare_exclude)]
        required = contract.get("tvRequired") or contract.get("required") or []

        zp = ASSETS / zip_name
        if not zp.exists():
            bad.append(f"缺 {zip_name}")
            continue
        with zipfile.ZipFile(zp) as z:
            names = set(z.namelist())
            for f in required:
                if f not in names:
                    bad.append(f"{zip_name} 缺必需文件 {f}")
            for f in compare:
                src = ROOT / contract["source"] / f
                if not src.exists():
                    bad.append(f"源码缺 {contract['source']}/{f}")
                    continue
                if f not in names:
                    bad.append(f"{zip_name} 缺 {f}")
                    continue
                h1 = hashlib.sha256(src.read_bytes()).hexdigest()
                h2 = hashlib.sha256(z.read(f)).hexdigest()
                if h1 != h2:
                    bad.append(f"{zip_name}/{f} 与源码不一致")

    if bad:
        print("TV 载荷与 deploy/payloads 契约不一致：", file=sys.stderr)
        for b in bad:
            print("  - " + b, file=sys.stderr)
        print(
            "先重打：pwsh -File client/apps/tv/build-drpy-payload.ps1; "
            "pwsh -File client/apps/tv/build-park-payload.ps1",
            file=sys.stderr,
        )
        return 1

    if not quiet:
        print("TV 载荷校验通过（与 deploy/payloads 契约一致）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

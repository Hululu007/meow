# -*- coding: utf-8 -*-
"""验证 iOS 壳生成的 node 入口脚本真的能自愈（监听被回收 → 自动重绑）。

为什么要这个测试（2026-11-30）：iOS 切后台会收走 node 的监听 socket，而
nodejs-mobile 一进程只能 node_start 一次 —— 壳不能再起一个 node，只能在
入口脚本（`NodeBridge.writeEntryWrapper` 生成的 meow-entry.cjs）里，于同一
事件循环中 close + listen 重绑。

这个脚本直接**从 Swift 源码里抽出那段 JS**（不是抄一份），因此它同时覆盖：
  1. 生成的 JS 本身逻辑正确（三态探活 / 连续 down 才动手 / close+listen）；
  2. Swift 多行字符串的转义没写坏（`\\r\\n` 之类一旦写错，抽出来就跑不通）。

跑法：
    python client/apps/ios/scripts/test-node-entry-heal.py
"""
import http.client
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SWIFT = os.path.join(HERE, "..", "Meow", "NodeBridge.swift")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def extract_entry_js(rel_path):
    """从 NodeBridge.swift 里抽出 writeEntryWrapper 生成的那段 JS。

    Swift 多行字符串会剥掉与结束引号同宽的缩进（这里 8 个空格），
    抽的时候按同样规则 dedent；`\\(rel)` 是唯一一处插值，替换成桩路径。
    """
    src = open(SWIFT, encoding="utf-8").read()
    m = re.search(r'let js = """\n(.*?)\n        """\n', src, re.S)
    if not m:
        raise SystemExit("没找到 writeEntryWrapper 的 JS 模板（Swift 结构变了？）")
    body = m.group(1)
    lines = []
    for ln in body.split("\n"):
        lines.append(ln[8:] if ln.startswith("        ") else ln)
    js = "\n".join(lines)
    if js.count("\\(rel)") != 1:
        raise SystemExit("Swift 插值点数量不对（找到 %d 处，预期 1）" % js.count("\\(rel)"))
    # Swift 多行字符串还会处理转义：源码里的 \\ 到运行期是 \。
    # 做同一件事，保证测的是 App 真正写出去的那份 JS（而不是带双反斜杠的原文）。
    js = js.replace("\\\\", "\\")
    return js.replace("\\(rel)", rel_path)


def wait_http(port, timeout, want=True):
    """轮询端口：want=True 等 200，False 等"连不上/非 200"。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        ok = False
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
            c.request("GET", "/health")
            r = c.getresponse()
            ok = r.status == 200
            r.read()
            c.close()
        except Exception:
            ok = False
        if ok == want:
            return True
        time.sleep(0.2)
    return False


def main():
    if not os.path.exists(SWIFT):
        raise SystemExit("找不到 %s" % SWIFT)
    if not shutil.which("node"):
        raise SystemExit("PATH 里没有 node，无法运行入口脚本测试")

    port = free_port()
    tmp = tempfile.mkdtemp(prefix="meow-node-heal-")
    try:
        os.makedirs(os.path.join(tmp, "stub"))
        js = extract_entry_js("stub/server.js")
        open(os.path.join(tmp, "wrapper.cjs"), "w", encoding="utf-8", newline="\n").write(js)
        open(os.path.join(tmp, "stub", "server.js"), "w", encoding="utf-8", newline="\n").write("""
const http = require('http');
const port = Number(process.env.STUB_PORT);
const server = http.createServer((req, res) => {
  if (req.url === '/health') { res.writeHead(200, {'Content-Type': 'application/json'}); res.end('{"ok":true}'); return; }
  res.writeHead(404); res.end('nope');
});
server.listen(port, '127.0.0.1', () => console.log('[stub] listening ' + port));
// 模拟 iOS 挂起把监听收走：只 close，不自己重绑
setTimeout(() => {
  console.log('[stub] closing listener (simulate suspend)');
  server.close(() => console.log('[stub] closed'));
}, Number(process.env.STUB_CLOSE_MS || 1500));
""".strip() + "\n")

        env = dict(os.environ)
        env.update({
            "STUB_PORT": str(port),
            "STUB_CLOSE_MS": "1200",
            "MEOW_NODE_HEAL_MS": "250",
            "MEOW_NODE_HEAL_FAILS": "2",
        })
        proc = subprocess.Popen(["node", "wrapper.cjs"], cwd=tmp, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace")
        try:
            if not wait_http(port, 8, want=True):
                raise SystemExit("FAIL: 入口脚本起的服务没通（初始 up 阶段）")
            # 桩会在 ~1.2s 后关掉监听：先等它真的 down（证明"挂起回收"发生了），
            # 再等 supervisor 重绑回 up。不能直接等 up —— 那一刻它本来就还 up。
            if not wait_http(port, 6, want=False):
                raise SystemExit("FAIL: 桩关掉监听后探活仍然是 up（探针判据有问题）")
            if not wait_http(port, 15, want=True):
                raise SystemExit("FAIL: 监听被关掉后没有恢复")
            time.sleep(0.5)
            try:
                out = proc.stdout.read(0) or ""
            except Exception:
                out = ""
        finally:
            proc.terminate()
            try:
                out, _ = proc.communicate(timeout=5)
            except Exception:
                proc.kill()
                out = ""
        print(out.strip())
        if "rebound" not in out:
            raise SystemExit("FAIL: 恢复成功但日志里没有 'rebound'（判据不可信）")
        print("OK: node 入口脚本自愈通过（downgrade → rebind）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()

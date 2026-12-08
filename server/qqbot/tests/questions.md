# 检索评测集

每行一个真实问法，`期望命中文档` 可写多个（用 `|` 分隔），命中任一即算通过。
改检索/同义词/权重后先跑 `python tests/eval.py`，命中率低于 80% 不要上线。

| 问题 | 期望命中文档 |
|---|---|
| 播放一直转圈怎么办 | guide/faq.md \| guide/playback.md |
| 换了线路还是播不了 | guide/playback.md \| guide/faq.md |
| 弹幕不显示怎么弄 | guide/playback.md \| guide/faq.md |
| 怎么导入源包 | guide/source-pack.md |
| 源包导入后没有站点 | guide/source-pack.md \| guide/faq.md |
| Docker 怎么部署 | guide/web-docker.md |
| 飞牛 fnOS 怎么升级 | guide/fnos.md |
| 端口被占用怎么办 | guide/faq.md \| guide/web-docker.md |
| 片库怎么添加 | guide/library.md |
| 片库转码很卡 | guide/library.md \| reference/limits.md |
| 怎么备份数据 | guide/backup.md |
| 换机器怎么迁移 | guide/backup.md |
| 怎么更新版本 | guide/upgrade.md |
| 设置页连不上后端 | guide/faq.md |
| AI 助手怎么配模型 | guide/ai.md |
| TV 遥控器返回键怎么用 | guide/playback.md \| guide/tv.md |
| iOS 怎么安装 | guide/ios.md |
| macOS 提示已损坏打不开 | guide/macos.md \| guide/faq.md |
| 有诊断日志吗 | reference/diagnostics.md \| guide/faq.md |
| 支持哪些平台 | reference/compatibility.md \| guide/what-is-meow.md |

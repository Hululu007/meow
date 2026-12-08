# 语义检索评测集（10 题）

刻意用口语、避开文档里的关键词，用来判断“向量重排”有没有边际收益：
BM25 在这类问法上会掉分，纯向量/混合应该更高。期望命中可写多个，命中任一即算通过。

| 问题 | 期望命中文档 |
|---|---|
| 手机上看着看着就卡住要等半天 | guide/playback.md \| guide/faq.md |
| 换了个网还是一样慢 | guide/playback.md \| guide/faq.md |
| 装好点图标闪一下就没了 | guide/faq.md \| guide/quick-start.md |
| 遥控器按了没反应 | guide/playback.md |
| 人物说话和嘴型对不上 | guide/playback.md |
| 怎么把追的剧搬到新机器上 | guide/backup.md |
| 网页打开一片白 | guide/web-docker.md \| guide/faq.md |
| 安装时提示证书不对 | guide/faq.md \| guide/ios.md |
| 想让机器人帮我找片 | guide/ai.md |
| 日志在哪导出 | reference/diagnostics.md |

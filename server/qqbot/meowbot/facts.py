"""固定事实直答：版本、群号、官网、下载页、许可。

这些答案和文档无关，变化频率低，直接命中比走检索+LLM 更快也更稳。
新增条目时注意顺序：先放“许可/收费”，再放“下载”，避免“开源怎么下载”
被下载条目抢走。
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Facts:
    group_no: str
    site_base: str
    version: str

    @property
    def site(self) -> str:
        return self.site_base.rstrip("/") + "/"

    @property
    def downloads(self) -> str:
        return self.site + "reference/downloads.html"

    @property
    def changelog(self) -> str:
        return self.site + "reference/changelog.html"

    @property
    def faq(self) -> str:
        return self.site + "guide/faq.html"

    @property
    def license_page(self) -> str:
        return self.site + "reference/license.html"

    def answer(self, question: str) -> str | None:
        q = question.strip()
        patterns = (
            (
                r"你是什么模型|底层模型|用的什么(ai|模型)|什么大模型|模型是什么|模型是哪个",
                "我只按猫窝官方文档答疑，不讨论底层模型、供应商或实现细节。",
            ),
            (
                r"你是谁|你叫什么|你是哪个|介绍一下你|你是什么(?!模型)",
                "我是 MeowBot，猫窝 Meow 官方群答疑助手。只回答猫窝安装、播放、源包、片库、TV/PC 等使用问题。",
            ),
            (
                r"你能做什么|你会什么|怎么用你|你能干嘛|你有什么用",
                "在群里 @ 我，直接问猫窝的使用问题；我会按官方文档回答，并给出对应文档链接。",
            ),
            (
                r"^(你好|在吗|hello|hi)[!！。？? ]*$",
                "我在，直接问猫窝相关问题就行。",
            ),
            (
                r"^(谢谢|感谢|多谢)[!！。 ]*$",
                "不客气，有问题继续 @ 我。",
            ),
            (
                r"收费|免费|多少钱|价格|开源|许可证|许可|license|gpl|mit",
                f"猫窝 Meow 是开源免费项目，许可证 GPL-3.0-only，不收费。\n"
                f"许可证说明：{self.license_page}",
            ),
            (
                r"群号|qq群|交流群|加群|进群|怎么.*群|群在哪",
                f"猫窝官方 QQ 群：{self.group_no}\n一键加群：https://qm.qq.com/q/jSIVeE6uAw",
            ),
            (
                r"什么版本|最新版|最新版本|当前版本|版本号|更新到|更新了吗|怎么更新|如何更新",
                f"当前文档对应版本：v{self.version}\n"
                f"更新说明：{self.changelog}\n"
                f"下载页：{self.downloads}",
            ),
            (
                r"下载|安装包|在哪下|哪里下|安装程序",
                f"下载页：{self.downloads}\n"
                "按平台选一个包（Windows / macOS / 安卓 / iOS / TV / 飞牛 / Docker），"
                "同一平台不要重复装。",
            ),
            (
                r"官网|文档站|网址|官方地址|github|仓库|源码",
                f"官网与文档：{self.site}\n源码仓库：https://github.com/upchr/meow",
            ),
        )
        for pattern, answer in patterns:
            if re.search(pattern, q, re.I):
                return answer
        return None

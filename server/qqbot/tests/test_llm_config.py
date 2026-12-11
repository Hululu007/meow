"""面板 LLM 配置展开成降级链的纯逻辑测试（不发网络）。"""

import json
import unittest
from types import SimpleNamespace

from meowbot import llm


def _config(**kw):
    base = dict(
        llm_api_key="env-key",
        llm_base_url="https://env.example/v1",
        llm_model="env-model",
        llm_max_tokens=1200,
        llm_timeout=30,
    )
    base.update(kw)
    return SimpleNamespace(**base)


class _Settings:
    def __init__(self, raw=""):
        self.raw = raw

    def value(self, key):
        assert key == "llm_config"
        return self.raw


def _raw(strategy, providers):
    return json.dumps({"strategy": strategy, "providers": providers}, ensure_ascii=False)


PROVIDERS = [
    {
        "name": "主站",
        "base_url": "https://a.example/v1/",
        "api_key": "ka",
        "timeout": 20,
        "models": [
            {"name": "a-large", "max_tokens": 3000, "enabled": True},
            {"name": "a-mini", "max_tokens": 1000, "enabled": True},
            {"name": "a-off", "max_tokens": 1000, "enabled": False},
        ],
    },
    {
        "name": "备用",
        "base_url": "https://b.example/v1",
        "api_key": "kb",
        "models": [{"name": "b-large", "max_tokens": 2000, "enabled": True}],
    },
    {"name": "缺 key", "base_url": "https://c.example/v1", "models": [{"name": "c"}]},
]


class DeploymentsTest(unittest.TestCase):
    def test_empty_falls_back_to_env(self):
        chain = llm.deployments(_config(), _Settings(""))
        self.assertEqual([(c["provider"], c["model"]) for c in chain], [("env", "env-model")])
        self.assertEqual(chain[0]["base_url"], "https://env.example/v1")

    def test_no_env_key_means_empty(self):
        self.assertEqual(llm.deployments(_config(llm_api_key=""), _Settings("")), [])

    def test_provider_first_expands_models_in_order(self):
        chain = llm.deployments(_config(), _Settings(_raw("provider_first", PROVIDERS)))
        self.assertEqual(
            [(c["provider"], c["model"]) for c in chain],
            [("主站", "a-large"), ("主站", "a-mini"), ("备用", "b-large")],
        )
        # base_url 去尾斜杠；max_tokens 用模型级配置
        self.assertEqual(chain[0]["base_url"], "https://a.example/v1")
        self.assertEqual(chain[0]["max_tokens"], 3000)
        self.assertEqual(chain[2]["timeout"], 30)  # 未填时继承 .env 超时

    def test_model_first_rotates_across_providers(self):
        chain = llm.deployments(_config(), _Settings(_raw("model_first", PROVIDERS)))
        self.assertEqual(
            [(c["provider"], c["model"]) for c in chain],
            [("主站", "a-large"), ("备用", "b-large"), ("主站", "a-mini")],
        )

    def test_model_filter(self):
        chain = llm.deployments(
            _config(), _Settings(_raw("provider_first", PROVIDERS)), model="b-large"
        )
        self.assertEqual([c["model"] for c in chain], ["b-large"])

    def test_invalid_json_falls_back_to_env(self):
        chain = llm.deployments(_config(), _Settings("{not json"))
        self.assertEqual([c["provider"] for c in chain], ["env"])

    def test_all_empty_providers_fall_back_to_env(self):
        raw = _raw("provider_first", [{"name": "x", "base_url": "", "api_key": ""}])
        self.assertEqual([c["provider"] for c in llm.deployments(_config(), _Settings(raw))], ["env"])


if __name__ == "__main__":
    unittest.main()

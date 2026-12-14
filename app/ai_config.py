"""AI 配置：所有模型与密钥只从环境变量读取，代码中不写死任何模型名。

支持任意 OpenAI 兼容接口（商汤 SenseNova、智谱 GLM、DeepSeek 等），
模型名与地址由 `.env` / 部署环境 Secret 提供，避免绑定付费模型。
"""

import os
from dataclasses import dataclass


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name) or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class AIConfig:
    api_key: str
    base_url: str
    model: str
    timeout: float
    daily_limit: int
    per_minute_limit: int
    max_input_chars: int
    max_output_tokens: int

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.model)

    @property
    def missing_reason(self) -> str:
        if not self.api_key:
            return "未配置 LLM_API_KEY"
        if not self.model:
            return "未配置 LLM_MODEL（需填写所选免费模型的名称）"
        return ""


def load_config() -> AIConfig:
    """每次调用时读取环境变量，便于本地改 .env 后立即生效。"""
    return AIConfig(
        api_key=(os.getenv("LLM_API_KEY") or "").strip(),
        base_url=(os.getenv("LLM_BASE_URL") or "").strip().rstrip("/"),
        model=(os.getenv("LLM_MODEL") or "").strip(),
        timeout=float(_int_env("LLM_TIMEOUT", 90)),
        daily_limit=_int_env("AI_DAILY_REQUEST_LIMIT", 30),
        per_minute_limit=_int_env("AI_PER_MINUTE_LIMIT", 6),
        max_input_chars=_int_env("AI_MAX_INPUT_LENGTH", 2000),
        max_output_tokens=_int_env("AI_MAX_OUTPUT_TOKENS", 1600),
    )

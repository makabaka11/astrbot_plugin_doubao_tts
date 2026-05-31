import json
import re
from dataclasses import dataclass

from astrbot.api import logger
from astrbot.core.platform.astr_message_event import AstrMessageEvent

from .config import PluginConfig


# 豆包中文音色支持的情感枚举，及对应中文标签
# 文档参考：火山引擎豆包语音合成大模型 - 多情感音色
_EMOTION_TABLE: list[tuple[str, str]] = [
    ("happy", "开心"),
    ("sad", "悲伤"),
    ("angry", "生气"),
    ("surprised", "惊讶"),
    ("fear", "恐惧"),
    ("hate", "厌恶"),
    ("excited", "激动"),
    ("coldness", "冷漠"),
    ("neutral", "中性"),
    ("depressed", "沮丧"),
    ("lovey-dovey", "撒娇"),
    ("shy", "害羞"),
    ("comfort", "安慰鼓励"),
    ("tension", "咆哮/焦急"),
    ("tender", "温柔"),
]

_VALID_EMOTIONS = {code for code, _ in _EMOTION_TABLE}


@dataclass
class EmotionResult:
    """LLM 情感判断结果"""

    emotion: str  # 豆包 emotion 枚举值，如 "happy"
    emotion_scale: int  # 1~5

    def to_params(self) -> dict[str, object]:
        return {"emotion": self.emotion, "emotion_scale": self.emotion_scale}


class EmotionJudger:
    """调用 LLM 根据文本判断豆包 TTS 情感参数 (emotion + emotion_scale)。

    返回值约定：
    - 成功 -> EmotionResult
    - 失败（LLM 异常、JSON 解析失败、emotion 不在枚举内）-> None
    - 命中事件级缓存时直接复用
    """

    _EXTRA_KEY = "doubao_emotion"

    def __init__(self, config: PluginConfig):
        self.cfg = config

    async def judge(
        self,
        event: AstrMessageEvent,
        *,
        text: str,
    ) -> EmotionResult | None:
        if not text.strip():
            return None

        # 复用本次事件已有的判断结果，避免一条消息多次调 LLM
        cached = event.get_extra(self._EXTRA_KEY)
        if isinstance(cached, EmotionResult):
            logger.debug(f"复用情感判断: {cached}")
            return cached

        try:
            provider = self.cfg.get_emotion_provider(event.unified_msg_origin)
            system_prompt, prompt = self._build_prompt(text)

            resp = await provider.text_chat(
                system_prompt=system_prompt,
                prompt=prompt,
            )

            result = self._parse_response(resp.completion_text)
            logger.debug(f"情感判断结果: {result}")

            event.set_extra(self._EXTRA_KEY, result)
            return result

        except Exception as e:
            logger.warning(f"情感判断失败: {e}")
            return None

    @staticmethod
    def _build_prompt(text: str) -> tuple[str, str]:
        table_lines = [f"- {code} ({zh})" for code, zh in _EMOTION_TABLE]
        emotion_list = "\n".join(table_lines)

        system_prompt = (
            "你是一个面向语音合成 (TTS) 的情感分析专家。\n"
            "给定一段角色台词文本，你需要判断该台词在朗读时最适合使用哪一种情感。\n"
            "\n"
            "只能从以下情感枚举中选择**一个**，必须严格使用左侧英文 code，不要返回中文：\n"
            f"{emotion_list}\n"
            "\n"
            "同时根据情感的浓烈程度，给出一个 1~5 的整数 emotion_scale：\n"
            "- 1 表示情感非常微弱，几乎听不出来\n"
            "- 3 表示中等强度，比较自然\n"
            "- 5 表示情感非常强烈、夸张\n"
            "实际使用中 1~5 为非线性，建议默认在 3~4 之间，仅在文本明显需要时使用 1 或 5。\n"
            "\n"
            "严格按照以下 JSON 输出，不要包含任何多余内容（不要 ```、不要解释）：\n"
            '{"emotion": "happy", "emotion_scale": 4}'
        )

        prompt = f"待分析文本：{text}"
        return system_prompt, prompt

    @staticmethod
    def _parse_response(text: str) -> EmotionResult:
        if not text:
            raise ValueError("LLM 返回为空")

        # 容忍 ```json ... ``` 包裹
        cleaned = text.strip()
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"```\s*$", "", cleaned)

        # 容忍模型在 JSON 前后写了说明文字：抓第一个 { ... }
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if match:
            cleaned = match.group(0)

        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as e:
            raise ValueError(f"LLM 返回非 JSON: {text!r}") from e

        emotion = data.get("emotion")
        if not isinstance(emotion, str) or emotion not in _VALID_EMOTIONS:
            raise ValueError(f"LLM 返回非法 emotion: {emotion!r}")

        scale_raw = data.get("emotion_scale", 4)
        try:
            scale = int(scale_raw)
        except (TypeError, ValueError) as e:
            raise ValueError(f"LLM 返回非法 emotion_scale: {scale_raw!r}") from e
        scale = max(1, min(5, scale))

        return EmotionResult(emotion=emotion, emotion_scale=scale)

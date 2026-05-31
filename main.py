import base64
import random

from astrbot.api import logger
from astrbot.api.event import filter
from astrbot.api.star import Context, Star
from astrbot.core import AstrBotConfig
from astrbot.core.message.components import Plain, Record
from astrbot.core.platform import AstrMessageEvent

from .core.client import DoubaoTTSClient, TTSRequestResult
from .core.config import PluginConfig
from .core.emotion import EmotionJudger
from .core.local_data import LocalDataManager
from .core.service import DoubaoTTSService


class DoubaoTTSPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.cfg = PluginConfig(config, context)
        self.local_data = LocalDataManager(self.cfg)
        self.client = DoubaoTTSClient(self.cfg)
        self.judger = EmotionJudger(self.cfg)
        self.service = DoubaoTTSService(self.cfg, self.client, self.local_data)

    async def terminate(self):
        await self.client.close()

    @staticmethod
    def _to_record(res: TTSRequestResult) -> Record:
        if res.file_path:
            try:
                return Record.fromFileSystem(res.file_path)
            except Exception:
                logger.warning(f"无法读取文件：{res.file_path}, 已忽略")
                pass

        if not res.data:
            raise ValueError("无法获取结果数据")

        b64 = base64.urlsafe_b64encode(res.data).decode()
        return Record.fromBase64(b64)


    async def _get_emotion_params(
        self, event: AstrMessageEvent, text: str
    ) -> dict | None:
        """根据文本调用情感 LLM，返回豆包 emotion + emotion_scale。

        关闭情感模型或调用失败时返回 None，由 service 层兜底使用 default_params 里的设置。
        """
        if not self.cfg.emotion_llm_enabled:
            return None

        result = await self.judger.judge(event, text=text)
        if result is None:
            return None
        return result.to_params()

    @filter.on_decorating_result(priority=14)
    async def on_decorating_result(self, event: AstrMessageEvent):
        """消息入口"""
        if not self.cfg.enabled:
            return
        cfg = self.cfg.auto

        result = event.get_result()
        if not result:
            return
        chain = result.chain
        if not chain:
            return
        if cfg.only_llm_result and not result.is_llm_result():
            return
        if random.random() > cfg.tts_prob:
            return

        # 收集所有Plain文本片段
        plain_texts = []
        for seg in chain:
            if isinstance(seg, Plain):
                plain_texts.append(seg.text)

        # 仅允许只含有Plain的消息链通过
        if len(plain_texts) != len(chain):
            return

        # 合并所有Plain文本
        combined_text = "\n".join(plain_texts)

        # 仅允许一定长度以下的文本通过
        if len(combined_text) > cfg.max_msg_len:
            return

        params = await self._get_emotion_params(event, combined_text)
        res = await self.service.inference(combined_text, extra_params=params)
        if not bool(res):
            return
        chain.clear()
        chain.append(self._to_record(res))

    @filter.command("说", alias={"tts", "doubao"})
    async def on_command(self, event: AstrMessageEvent):
        """说 <内容>, 直接调用豆包 TTS 合成语音"""
        if not self.cfg.enabled:
            return

        text = event.message_str.partition(" ")[2]
        params = await self._get_emotion_params(event, text)
        res = await self.service.inference(text, extra_params=params)

        if not bool(res):
            yield event.plain_result(res.error)
            return

        yield event.chain_result([self._to_record(res)])

    @filter.llm_tool()
    async def doubao_tts(self, event: AstrMessageEvent, message: str = ""):
        """
        用语音输出要讲的话（豆包 Seed TTS）
        Args:
            message(string): 要讲的话
        """
        try:
            params = await self._get_emotion_params(event, message)
            res = await self.service.inference(message, extra_params=params)
            if not bool(res):
                return res.error
            seg = self._to_record(res)
            await event.send(event.chain_result([seg]))
        except Exception as e:
            return str(e)

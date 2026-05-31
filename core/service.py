from typing import Any

from astrbot.api import logger

from .audio_merge import FFmpegNotFoundError, concat_audio, resolve_ffmpeg
from .client import DoubaoTTSClient, TTSRequestResult
from .config import PluginConfig
from .lang_split import split_by_language
from .local_data import LocalDataManager


class DoubaoTTSService:
    def __init__(
        self,
        config: PluginConfig,
        client: DoubaoTTSClient,
        local_data: LocalDataManager,
    ):
        self.cfg = config
        self.default_params = config.default_params
        self.client = client
        self.local_data = local_data

    def _speaker_for(self, lang: str) -> str:
        """根据语种取对应 speaker，未配置时回退到中文音色。"""
        if lang == "ja":
            ja = (self.default_params.get("speaker_ja") or "").strip()
            if ja:
                return ja
            logger.warning("文本含日文但未配置 speaker_ja，回退使用 speaker_zh")
        return (self.default_params.get("speaker_zh") or "").strip()

    @staticmethod
    def _base_params(defaults: dict[str, Any], text: str) -> dict[str, Any]:
        """构造单次合成的基础参数（不含 speaker / language）。"""
        params = {k: v for k, v in defaults.items() if k not in ("speaker_zh", "speaker_ja")}
        params["text"] = text
        return params

    async def inference(
        self,
        text: str,
        extra_params: dict[str, Any] | None = None,
    ) -> TTSRequestResult:
        """TTS 推理：按文本语种自动切段，多语种段调用 ffmpeg 拼接。"""
        if not text:
            return TTSRequestResult(ok=False, error="空文本", text=text)

        # 1. 合并 extra_params（只接受 default_params 已有的键 + emotion/emotion_scale）
        merged_defaults = dict(self.default_params)
        if extra_params:
            allowed_extra_keys = set(merged_defaults.keys()) | {
                "emotion", "emotion_scale"
            }
            filtered = {k: v for k, v in extra_params.items() if k in allowed_extra_keys}
            merged_defaults.update(filtered)
            logger.debug(f"已合并额外参数: {filtered}")

        # 2. 按语种切段
        segments = split_by_language(text)
        if not segments:
            return TTSRequestResult(ok=False, error="文本切分后为空", text=text)

        ext = str(merged_defaults.get("format", "mp3")).lower()

        # 3. 准备缓存键（整段语义级，含所有段的文本+各自 speaker+其他参数）
        cache_key_params = {
            **{k: v for k, v in merged_defaults.items() if k != "text"},
            "text": text,
            "_segments": [(l, s, self._speaker_for(l)) for l, s in segments],
        }
        cached = self.local_data.get_cached_audio(cache_key_params)
        if cached:
            cache_path, cached_data = cached
            logger.debug("命中缓存，跳过 TTS 请求")
            return TTSRequestResult(
                ok=True, data=cached_data, text=text, file_path=str(cache_path)
            )

        # 4. 逐段合成
        # 是否为多语种文本（同时含 zh-cn 和 ja 段）
        langs_in_text = {lang for lang, _ in segments}
        is_multilingual = len(langs_in_text) > 1

        logger.debug(f"文本切分为 {len(segments)} 段: "
                     + ", ".join(f"[{l}]{s[:10]}..." for l, s in segments))
        audio_parts: list[bytes] = []
        for lang, seg_text in segments:
            speaker = self._speaker_for(lang)
            if not speaker:
                cfg_key = "speaker_ja" if lang == "ja" else "speaker_zh"
                return TTSRequestResult(
                    ok=False,
                    error=f"未配置 {lang} 对应的音色 ({cfg_key})",
                    text=text,
                )

            seg_params = self._base_params(merged_defaults, seg_text)
            seg_params["speaker"] = speaker

            # explicit_language 策略：
            # - ja 段：永远传 ja（豆包文档要求，否则日文复刻音色返回空音频）
            # - zh-cn 段：仅在多语种文本中才传，单语种时让豆包自己走中英混前端
            if lang == "ja" or is_multilingual:
                seg_params["explicit_language"] = lang

            logger.debug(f"向豆包发起请求 [{lang}|{speaker}]: {seg_text[:30]}...")
            result = await self.client.tts(seg_params)
            if not bool(result):
                logger.error(f"段合成失败 [{lang}]: {result.error}")
                return TTSRequestResult(
                    ok=False,
                    error=f"[{lang}段] {result.error}",
                    text=text,
                )
            audio_parts.append(result.data)

        # 5. 拼接（单段直接用，多段调 ffmpeg）
        if len(audio_parts) == 1:
            final_audio = audio_parts[0]
        else:
            try:
                ffmpeg_bin = resolve_ffmpeg(self.cfg.ffmpeg_path)
            except FFmpegNotFoundError as e:
                return TTSRequestResult(ok=False, error=str(e), text=text)
            try:
                final_audio = await concat_audio(
                    audio_parts, ext=ext, ffmpeg_bin=ffmpeg_bin
                )
            except Exception as e:
                logger.exception("ffmpeg 拼接失败")
                return TTSRequestResult(ok=False, error=f"音频拼接失败: {e}", text=text)

        # 6. 落盘缓存
        final_result = TTSRequestResult(ok=True, data=final_audio, text=text)
        cache_path = self.local_data.save_audio(final_audio, cache_key_params)
        if cache_path:
            final_result.file_path = str(cache_path)
        return final_result

import base64
import json
import uuid
from dataclasses import dataclass
from typing import Any

import aiohttp

from astrbot.api import logger

from .config import PluginConfig


@dataclass
class TTSRequestResult:
    ok: bool
    data: bytes | None = None
    error: str = ""
    text: str = ""
    file_path: str = ""

    @property
    def size(self) -> int:
        return len(self.data) if self.data else 0

    @property
    def is_empty(self) -> bool:
        return self.size == 0

    def __bool__(self) -> bool:
        return self.ok and not self.is_empty


# 成功状态码：音频合成结束
_SUCCESS_CODE = 20000000


class DoubaoTTSClient:
    """豆包 Seed TTS HTTP Chunked 单向流式 API 客户端

    接口文档: https://openspeech.bytedance.com/api/v3/tts/unidirectional
    """

    _DEFAULT_ENDPOINT = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"

    def __init__(self, config: PluginConfig):
        self.cfg = config.client
        self._session: aiohttp.ClientSession | None = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self.cfg.timeout)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    def _build_endpoint(self) -> str:
        base = (self.cfg.base_url or "").strip()
        if not base:
            return self._DEFAULT_ENDPOINT
        return base

    def _build_headers(self) -> dict[str, str]:
        api_key = (self.cfg.api_key or "").strip()
        resource_id = (getattr(self.cfg, "resource_id", "") or "seed-tts-2.0").strip()
        return {
            "X-Api-Key": api_key,
            "X-Api-Resource-Id": resource_id,
            "X-Api-Request-Id": str(uuid.uuid4()),
            "Content-Type": "application/json",
        }

    @staticmethod
    def _build_payload(params: dict[str, Any]) -> dict[str, Any]:
        text = params.get("text", "")
        speaker = params.get("speaker") or params.get("voice") or ""
        audio_format = (params.get("format") or "mp3").lower()
        sample_rate = int(params.get("sample_rate") or 24000)

        audio_params: dict[str, Any] = {
            "format": audio_format,
            "sample_rate": sample_rate,
        }

        # 可选音频参数
        if (rate := params.get("speech_rate")) is not None:
            audio_params["speech_rate"] = int(rate)
        if (loud := params.get("loudness_rate")) is not None:
            audio_params["loudness_rate"] = int(loud)
        if emotion := params.get("emotion"):
            audio_params["emotion"] = str(emotion)
            if (scale := params.get("emotion_scale")) is not None:
                audio_params["emotion_scale"] = int(scale)

        req_params: dict[str, Any] = {
            "text": text,
            "speaker": speaker,
            "audio_params": audio_params,
        }

        if model := params.get("model"):
            req_params["model"] = str(model)

        # explicit_language 走 additions（JSON 字符串）
        if lang := params.get("explicit_language"):
            req_params["additions"] = json.dumps(
                {"explicit_language": str(lang)}, ensure_ascii=False
            )

        return {
            "user": {"uid": str(params.get("uid") or "astrbot")},
            "req_params": req_params,
        }

    @staticmethod
    def _parse_event_line(line: str) -> dict[str, Any] | None:
        """解析单条响应行：
        - HTTP Chunked: 每行就是一段 JSON
        - SSE: 形如 `data: {...}` / `event: 352`
        统一返回解析后的 JSON dict，非 data 行返回 None
        """
        if not line:
            return None
        if line.startswith("data:"):
            line = line[5:].strip()
        elif line.startswith("event:") or line.startswith(":"):
            return None
        if not line:
            return None
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            return None

    async def _tts_async(self, params: dict[str, Any]) -> TTSRequestResult:
        text = params.get("text", "")
        speaker = params.get("speaker") or params.get("voice") or ""

        if not speaker:
            return TTSRequestResult(ok=False, error="未指定 speaker 音色ID", text=text)
        if not text:
            return TTSRequestResult(ok=False, error="未指定要合成的文本", text=text)
        if not (self.cfg.api_key or "").strip():
            return TTSRequestResult(
                ok=False, error="未配置豆包 API Key (X-Api-Key)", text=text
            )

        endpoint = self._build_endpoint()
        headers = self._build_headers()
        payload = self._build_payload(params)
        explicit_lang = params.get("explicit_language") or ""

        audio_chunks: list[bytes] = []
        finished = False
        err_msg = ""
        logid = ""

        try:
            session = await self._ensure_session()
            async with session.post(endpoint, headers=headers, json=payload) as resp:
                logid = resp.headers.get("X-Tt-Logid", "")
                if resp.status != 200:
                    body = await resp.text(errors="ignore")
                    return TTSRequestResult(
                        ok=False,
                        error=(
                            f"HTTP {resp.status}, logid={logid}, body={body[:500]}"
                        ),
                        text=text,
                    )

                # 流式读取每一行 JSON
                async for raw in resp.content:
                    line = raw.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    obj = self._parse_event_line(line)
                    if obj is None:
                        continue

                    code = obj.get("code", -1)
                    if code == _SUCCESS_CODE:
                        finished = True
                        continue
                    if code != 0:
                        err_msg = (
                            f"code={code}, message={obj.get('message', '')}"
                        )
                        logger.error(
                            f"[Doubao TTS] 返回错误: {err_msg}, "
                            f"logid={logid}, speaker={speaker}, lang={explicit_lang}"
                        )
                        break

                    data_field = obj.get("data")
                    if not data_field:
                        # 时间戳/句子事件等，无音频数据
                        continue

                    try:
                        audio_chunks.append(base64.b64decode(data_field))
                    except Exception as e:
                        logger.warning(f"[Doubao TTS] base64 解码失败: {e}")

        except aiohttp.ClientError as e:
            return TTSRequestResult(ok=False, error=f"网络错误: {e}", text=text)
        except Exception as e:
            logger.exception("[Doubao TTS] 请求异常")
            return TTSRequestResult(ok=False, error=str(e), text=text)

        if err_msg:
            return TTSRequestResult(
                ok=False, error=f"{err_msg} (logid={logid})", text=text
            )

        audio_bytes = b"".join(audio_chunks)
        if not audio_bytes:
            # 服务端返回成功但没有音频，常见原因：speaker 与 resource_id 不匹配、
            # 跨语种但 explicit_language 未设置、复刻音色未训练完成等
            logger.error(
                f"[Doubao TTS] code=20000000 但无音频帧: "
                f"logid={logid}, speaker={speaker}, lang={explicit_lang}, "
                f"text={text[:50]!r}"
            )
            return TTSRequestResult(
                ok=False,
                error=(
                    f"豆包返回成功但无音频数据 (logid={logid}, "
                    f"speaker={speaker}, lang={explicit_lang})。"
                    f"常见原因：1) speaker 与 resource_id 不匹配；"
                    f"2) explicit_language 与音色训练语种不一致；"
                    f"3) 复刻音色未训练完成"
                    + ("" if finished else "（且未收到结束帧）")
                ),
                text=text,
            )

        return TTSRequestResult(ok=True, data=audio_bytes, text=text)

    async def tts(self, params: dict[str, Any]) -> TTSRequestResult:
        return await self._tts_async(params)

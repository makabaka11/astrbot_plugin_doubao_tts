"""使用 ffmpeg 按顺序拼接多段同格式音频。

策略：
- 把每段音频写入临时文件
- 用 ffmpeg concat demuxer (-f concat -safe 0 -i list.txt -c copy)
  无损直接拼接（要求所有片段编码/采样率一致，由 TTS 同套 audio_params 保证）
- 全程异步，避免阻塞事件循环
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from pathlib import Path

from astrbot.api import logger


class FFmpegNotFoundError(RuntimeError):
    pass


def resolve_ffmpeg(configured: str | None = None) -> str:
    """定位 ffmpeg 可执行文件。

    优先级：
        1. configured 非空：直接用，不检查（用户责任）
        2. PATH 中能找到 ffmpeg：用 shutil.which 解析
        3. 抛 FFmpegNotFoundError
    """
    if configured:
        configured = configured.strip()
    if configured:
        return configured
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise FFmpegNotFoundError(
        "未找到 ffmpeg，请将 ffmpeg 加入 PATH 或在插件配置 ffmpeg_path 中填写绝对路径"
    )


async def concat_audio(
    parts: list[bytes],
    *,
    ext: str,
    ffmpeg_bin: str,
) -> bytes:
    """按顺序无损拼接同格式音频。

    Args:
        parts: 已经合成好的音频字节列表，按播放顺序排列
        ext: 文件后缀（如 "mp3" / "wav"），不含点
        ffmpeg_bin: ffmpeg 可执行文件路径

    Returns:
        拼接后的音频字节
    """
    if not parts:
        return b""
    if len(parts) == 1:
        return parts[0]

    work_dir = Path(tempfile.mkdtemp(prefix="doubao_tts_concat_"))
    try:
        # 1. 写入每段为临时文件
        part_paths: list[Path] = []
        for idx, data in enumerate(parts):
            p = work_dir / f"part_{idx:03d}.{ext}"
            p.write_bytes(data)
            part_paths.append(p)

        # 2. 写 concat list 文件
        list_path = work_dir / "list.txt"
        # ffmpeg concat demuxer 要求每行 file '<path>'，注意路径里的单引号需要转义
        list_lines = []
        for p in part_paths:
            # Windows 路径里的反斜杠在 ffmpeg list 里不需要转义，但单引号要 '\'' 处理
            posix = str(p).replace("'", r"'\''")
            list_lines.append(f"file '{posix}'")
        list_path.write_text("\n".join(list_lines), encoding="utf-8")

        out_path = work_dir / f"out.{ext}"

        # 3. 调 ffmpeg
        cmd = [
            ffmpeg_bin,
            "-y",                  # 覆盖已存在文件
            "-f", "concat",
            "-safe", "0",
            "-i", str(list_path),
            "-c", "copy",
            str(out_path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()

        if proc.returncode != 0 or not out_path.exists():
            err = stderr.decode("utf-8", errors="ignore")[-1000:]
            raise RuntimeError(f"ffmpeg 拼接失败 (exit={proc.returncode}): {err}")

        return out_path.read_bytes()

    finally:
        # 4. 清理临时目录
        try:
            for f in work_dir.iterdir():
                try:
                    f.unlink()
                except OSError:
                    pass
            os.rmdir(work_dir)
        except OSError as e:
            logger.warning(f"清理 ffmpeg 临时目录失败: {e}")

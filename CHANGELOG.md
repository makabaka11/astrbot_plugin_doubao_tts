# 更新日志

## v1.0.0

### 功能

- 对接火山引擎**豆包 Seed TTS HTTP Chunked 单向流式接口**，支持语音合成（TTS）和声音复刻（ICL）
- 按语种自动切分文本（中文 / 日文），分别用对应音色合成，ffmpeg 无损拼接
- 注册 LLM 工具 `doubao_tts`，大模型可自主决定何时用语音回复
- 提供 `/说`、`/tts`、`/doubao` 手动合成命令
- 可选启用 LLM 情感判断，自动从 15 种中文情感枚举中选择 `emotion` + `emotion_scale`
- 支持自动转语音：LLM 回复的文本有概率自动转成语音发送
- 本地缓存：相同参数的合成结果自动缓存，减少重复请求

### 配置

- `client`：豆包接口配置（API Key、Resource ID、超时）
- `default_params`：音色配置（`speaker_zh` / `speaker_ja`）、格式、采样率、语速、默认情感
- `emotion_llm_enabled` + `emotion_llm_provider_id`：情感判断 LLM
- `ffmpeg_path`：ffmpeg 路径（仅多语种场景需要）
- `cache`：本地缓存
- `auto`：自动转语音的触发概率与长度限制

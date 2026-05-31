# astrbot_plugin_doubao_tts

对接火山引擎**豆包 Seed TTS**（含声音复刻 ICL）接口，为 [AstrBot](https://github.com/Soulter/AstrBot) 提供文本转语音服务。

## ✨ 功能

- 🗣️ **文本转语音** — 调用豆包 Seed TTS HTTP Chunked 单向流式接口，支持语音合成（TTS）和声音复刻（ICL）
- 🌏 **多语种自动切分** — 自动识别文本中的中文/日文段落，按语种调用对应音色合成，ffmpeg 无损拼接
- 🎭 **LLM 情感判断** — 可选启用小模型自动分析文本情感（开心/生气/温柔等 15 种），动态调整语音情绪与强度
- 💾 **本地缓存** — 相同参数的合成结果自动缓存，减少重复请求
- 🤖 **LLM 工具调用** — 注册 `doubao_tts` 工具，大模型可自主决定何时用语音回复
- 📝 **手动命令** — `/说 <内容>` 或 `/tts <内容>` 直接合成

## 📋 前置要求

| 依赖 | 说明 |
|------|------|
| 火山引擎账号 | 开通「豆包语音合成」或「声音复刻」服务 |
| API Key | 火山引擎控制台 → 语音合成 → API Key 管理 |
| ffmpeg | **仅多语种场景需要**（文本同时含中文和日文时用于拼接音频）。纯单语种不需要 |

## 🚀 安装

在 AstrBot 插件市场搜索 `doubao_tts` 安装，或手动克隆：

```bash
git clone https://github.com/makabaka11/astrbot_plugin_doubao_tts.git
```

## ⚙️ 配置

安装后在 AstrBot 管理面板 → 插件配置中填写：

### 必填

| 配置项 | 说明 |
|--------|------|
| `client.api_key` | 火山引擎控制台的 API Key |
| `client.resource_id` | 资源 ID，决定模型版本和计费方式 |

`resource_id` 可选值：

| 值 | 说明 |
|----|------|
| `seed-tts-2.0` | 语音合成 2.0（默认，使用公共音色） |
| `seed-tts-1.0` | 语音合成 1.0 |
| `seed-icl-2.0` | **声音复刻 2.0**（使用自训练复刻音色） |
| `seed-icl-1.0` | 声音复刻 1.0 |
| `seed-tts-1.0-concurr` | 语音合成 1.0 并发版 |
| `seed-icl-1.0-concurr` | 声音复刻 1.0 并发版 |

> ⚠️ **resource_id 必须和 speaker 匹配**：公共音色配 `seed-tts-*`，复刻音色配 `seed-icl-*`，混搭会导致"成功但无音频"。

### 音色配置

| 配置项 | 说明 |
|--------|------|
| `default_params.speaker_zh` | 中文音色 ID（支持中英混），**必填** |
| `default_params.speaker_ja` | 日文音色 ID，**选填**（留空则禁用日文切换） |

**音色 ID 格式**：

| 来源 | ID 格式 | 示例 |
|------|---------|------|
| 公共音色 | `zh_female_xxx_bigtts` 等 | `zh_female_shuangkuaisisi_moon_bigtts` |
| 声音复刻 | `S_` 开头 | `S_Tzpl47S12` |
| 声音复刻 | `icl_` 开头 | `icl_xxxxxxxx` |

> 💡 复刻音色 ID 在火山引擎控制台 → 声音复刻 → 音色列表中查看。

### 音频参数

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `default_params.format` | `mp3` | 输出格式：`mp3` / `wav` / `pcm` / `ogg_opus` |
| `default_params.sample_rate` | `24000` | 采样率 |
| `default_params.speech_rate` | `0` | 语速 [-50, 100]，0 正常 |
| `default_params.emotion` | 空 | 默认情感（兜底用，可选值见下方） |
| `default_params.emotion_scale` | `4` | 情感强度 1~5 |

### 情感 LLM（可选）

启用后，每次合成前自动调用 LLM 分析文本情感，动态设置 `emotion` 和 `emotion_scale`。

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `emotion_llm_enabled` | `false` | 是否启用 |
| `emotion_llm_provider_id` | 空 | 情感模型 Provider ID，留空用当前对话模型 |

支持的中文情感枚举（LLM 自动选择）：

```
happy(开心) / sad(悲伤) / angry(生气) / surprised(惊讶) /
fear(恐惧) / hate(厌恶) / excited(激动) / coldness(冷漠) /
neutral(中性) / depressed(沮丧) / lovey-dovey(撒娇) / shy(害羞) /
comfort(安慰鼓励) / tension(咆哮/焦急) / tender(温柔)
```

> ⚠️ 并非所有音色都支持情感参数，详见豆包文档「多情感音色」章节。

### ffmpeg（仅多语种场景需要）

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `ffmpeg_path` | 空 | ffmpeg 路径，留空从系统 PATH 查找 |

- 纯中文 / 纯日文 → 不需要 ffmpeg
- 文本同时含中文和日文 → 自动分段合成 + ffmpeg 拼接

### 自动语音（可选）

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `auto.only_llm_result` | `true` | 只处理 LLM 返回的消息 |
| `auto.tts_prob` | `0.15` | 主动转语音的概率 |
| `auto.max_msg_len` | `50` | 超过此长度的文本不自动转语音 |

## 🌏 多语种工作原理

1. 文本按**句末标点**（`。！？!?～\n` 等）切分
2. 每句按是否含日文假名判定语种（含假名 → `ja`，否则 → `zh-cn`）
3. 相邻同语种句子合并为一段
4. 每段用对应语种的 speaker 调用豆包 TTS
5. 单语种直接返回，多语种用 ffmpeg concat 无损拼接

**示例**：

```
输入: "大家好～こんにちは～今天天气真好呢。"

切分:
  [zh-cn] "大家好～"
  [ja]    "こんにちは～"
  [zh-cn] "今天天气真好呢。"

合成: speaker_zh → 音频A,  speaker_ja → 音频B,  speaker_zh → 音频C
拼接: ffmpeg concat(A, B, C) → 最终音频
```

## 🎮 使用方式

### LLM 工具调用

插件注册了 `doubao_tts` 工具，LLM 可自主调用：

```
用户: 用语音跟我打招呼
LLM: (调用 doubao_tts 工具, message="你好呀！很高兴见到你～")
```

### 手动命令

```
/说 你好世界
/tts Hello, world!
/doubao 今日はいい天気ですね
```

### 自动触发

开启 `auto` 配置后，LLM 回复的文本有一定概率自动转为语音发送。

## 🔧 故障排查

### "豆包返回成功但无音频数据"

最常见原因：

| 原因 | 解决方案 |
|------|---------|
| `resource_id` 和 speaker 不匹配 | 公共音色用 `seed-tts-*`，复刻音色用 `seed-icl-*` |
| 日文音色未传 `explicit_language` | 插件已自动处理，确认 `speaker_ja` 已配置 |
| 复刻音色未训练完成 | 控制台检查音色状态 |
| 跨语种不支持 | ICL 2.0 不支持跨语种，确认每个音色的训练语种与 explicit_language 一致 |

日志中会输出 `logid`、`speaker`、`lang` 等关键信息，可据此定位。

### "未找到 ffmpeg"

- 将 ffmpeg 加入系统 PATH
- 或在 `ffmpeg_path` 中填写绝对路径（如 `C:/ffmpeg/bin/ffmpeg.exe`）

### 日文部分读不出来

- 确认 `speaker_ja` 已配置且是日文复刻音色
- 确认 `resource_id` 为 `seed-icl-2.0` 或 `seed-icl-1.0`

## 📁 项目结构

```
astrbot_plugin_doubao_tts/
├── main.py                 # 插件入口，注册命令/工具/事件
├── _conf_schema.json       # 配置 schema
├── metadata.yaml           # 插件元数据
├── core/
│   ├── client.py           # 豆包 TTS HTTP Chunked 客户端
│   ├── config.py           # 配置管理
│   ├── service.py          # 核心调度：语种切分 → 合成 → 拼接
│   ├── lang_split.py       # 文本按语种切分
│   ├── audio_merge.py      # ffmpeg 音频拼接
│   ├── emotion.py          # LLM 情感判断
│   └── local_data.py       # 本地缓存管理
└── test.py                 # 接口可用性测试脚本
```

## 📄 许可证

详见 [LICENSE](LICENSE)。

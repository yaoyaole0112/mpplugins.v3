# MediaInfo命名增强

MoviePilot V3（`>=3.0.0`）插件。在整理重命名时读取容器可访问的本地媒体文件，补充视频、音频和内封字幕信息。不会扫描外挂字幕，也不会修改源文件。

## 安装和配置

1. 在 MoviePilot 的插件市场添加 `https://github.com/yaoyaole0112/mpplugins.v3`，从该仓安装或更新 **MediaInfo命名增强** 至 `1.2.1`。此版本与上游插件使用相同 ID，不需要并装两份。
2. 确认 MoviePilot 运行环境中能执行 `mediainfo --Version`。Docker 或群晖 Container Manager 部署要在 MoviePilot 容器里验证；仅在宿主机安装不起作用。插件设置中启用插件，命令路径可填容器内的 `/usr/bin/mediainfo` 或实际安装路径。
3. 要用中文标记内封字幕，在重命名格式的 `{{fileExt}}` 前使用：

   ```jinja2
   {% if miSubtitleZh %}.{{miSubtitleZh}}{% endif %}{{fileExt}}
   ```

   如果已有 `miSubtitle` 片段，替换掉它即可，不需要再配置字幕代码替换词表。

## 字幕字段

| 内封字幕语言 | `miSubtitle` | `miSubtitleZh` |
|---|---|---|
| 中文 | `ZH` | `中文字幕` |
| 英语 | `EN` | `英文字幕` |
| 中文、英语 | `ZH-EN` | `中-英字幕` |
| 法语原声，含中文、英语和法语字幕 | `ZH-EN-FR` | `中-英字幕-法语字幕` |
| 意大利语原声，含意大利语、中文、英语、西班牙语和法语字幕 | `ZH-EN-IT` | `中-英字幕-意大利语字幕` |
| 以上任一种语言作为原声，且有对应字幕 | 该语言码（以及存在的 `ZH`、`EN`） | 对应的中文字幕名称 |

按语言去重，不按轨道数计数；同一语言的地区变体也会合并。插件以首选音轨（`Default=yes`，否则第一条音轨）的语言作为“原语种”，字幕字段只保留该语种、中文和英文；没有可识别的音轨语言时只保留中文和英文。音轨若是配音或语言标签不准确，插件无法仅凭文件信息判断作品真正的原始语言。中文和英文可来自不同字幕轨，并不表示一定有一条双语字幕。无匹配字幕时不输出字段。修改模板不会自动重命名已经整理完成的文件。

MediaInfo 使用标准 JSON 输出读取媒体头信息，不启用完整详细扫描；单文件探测超时上限为 60 秒。简体/繁体普通话轨道（`cmn-Hans`、`cmn-Hant`）和粤语轨道（`yue-*`）均归并为 `ZH`。

其他模板字段保持不变：`miVideoFormat`、`miHdrFormat`、`miVideoCodec`、`miVideoBit`、`miAudioCodec`、`miAtmos`、`miReleaseGroup`。

## 来源与许可证

基于 annanygy 在 [MoviePilot-Plugins](https://github.com/jxxghp/MoviePilot-Plugins/tree/main/plugins.v3/mediainforenameenhancer) 发布的 `1.0.0` 版本。此仓的修改为多语种字幕输出和中文标签，沿用上游 [GPL-3.0](LICENSE)。

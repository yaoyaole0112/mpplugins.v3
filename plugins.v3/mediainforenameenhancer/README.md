# MediaInfo命名增强

MoviePilot V3（`>=3.0.0`）插件。在整理重命名时读取容器可访问的本地媒体文件，补充视频、音频和内封字幕信息。不会扫描外挂字幕，也不会修改源文件。

## 安装和配置

1. 在 MoviePilot 的插件市场添加 `https://github.com/yaoyaole0112/mpplugins.v3`，从该仓安装或更新 **MediaInfo命名增强** 至 `1.1.0`。此版本与上游插件使用相同 ID，不需要并装两份。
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
| 中文、英语、法语 | `ZH-EN-FR` | `中-英字幕-法语字幕` |
| 英语、印地语、西班牙语、法语、意大利语 | `EN-ES-FR-HI-IT` | `英文字幕-西班牙语字幕-法语字幕-印地语字幕-意大利语字幕` |
| 捷克语、丹麦语、希腊语、芬兰语、希伯来语、克罗地亚语、匈牙利语、马来语、荷兰语、挪威语、波兰语、罗马尼亚语、斯洛伐克语、瑞典语、土耳其语 | `CS-DA-EL-FI-HE-HR-HU-MS-NL-NO-PL-RO-SK-SV-TR` | 各语言对应的中文字幕名称 |

按语言去重，不按轨道数计数；同一语言的地区变体也会合并。中文和英文可来自不同轨道，并不表示一定有一条双语字幕。未配置中文标签的语言保留原始语言码；无可识别语言的文件不输出字幕字段。修改模板不会自动重命名已经整理完成的文件。

其他模板字段保持不变：`miVideoFormat`、`miHdrFormat`、`miVideoCodec`、`miVideoBit`、`miAudioCodec`、`miAtmos`、`miReleaseGroup`。

## 来源与许可证

基于 annanygy 在 [MoviePilot-Plugins](https://github.com/jxxghp/MoviePilot-Plugins/tree/main/plugins.v3/mediainforenameenhancer) 发布的 `1.0.0` 版本。此仓的修改为多语种字幕输出和中文标签，沿用上游 [GPL-3.0](LICENSE)。

# MirrorDeck 1.7.4

这一版集中修投屏刷短视频时的“上一段声音还在放”。

## 修了什么

- **换视频时主动清音频积压**：电脑端发现视频标题/时长变化，或播放进度突然回到开头，会立即重启音频播放，丢掉上一段视频残留的声音。
- **伴侣通道音频缓冲大幅收紧**：Android 采集缓冲从 `minBuf * 2` 降到 `minBuf`；PC 端音频应急队列从 2 MB 收到 8 KB（约 0.5 秒），不会再排十几秒前的旧声音。
- **播放状态 500ms 推一次**：换视频后电脑端最迟半秒就能感知，原来要等 1 秒。
- **ffplay 低延迟解码**：加 `low_delay` / `avioflags direct`，不改设备音频缓冲，避免爆音。
- **USB / ADB 通道同步优化**：scrcpy 音频目标缓冲从默认 50ms 压到 20ms；不录像时改用 raw PCM，省掉 Opus 编解码的帧缓冲。

## 下载

| 平台 | 文件 |
| --- | --- |
| Windows 10/11 | `MirrorDeck-Setup-v1.7.4.exe` |
| Windows 10/11（免安装） | `MirrorDeck-PC-v1.7.4.zip` |
| Android 8.0+ | `MirrorDeck-v1.7.4.apk` |

两端版本号需一致（本次 **1.7.4**，Android `versionCode 37`）。Android 端包名 `com.yingchuang.cast`。

## 升级提示

- 手机端和电脑端都要更新到 1.7.4，音频链路才按新缓冲策略工作。
- 如果声音仍有残留，优先检查手机是否通过伴侣通道（扫码）连接；USB 通道的 scrcpy 音频缓冲也已同步压低。

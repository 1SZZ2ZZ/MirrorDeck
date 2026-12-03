# MirrorDeck 1.6.6

这一版只做一件事：**把 1.6.5 加进来的首次设置引导整个删掉**，两端都删。

起因很直接——这套软件的使用者就是你自己和身边几台设备，装完就知道点哪里，六屏/五屏引导纯属挡路：PC 端第一次启动先盖一层浮层，手机端第一次打开先要你逐条点七个权限，跳过还得先找到右上角那个小字。

---

## 下载

| 平台 | 文件 | 大小 |
| --- | --- | --- |
| Windows 10/11（64 位） | `MirrorDeck-Setup-v1.6.6.exe` | 27.2 MB |
| Android 8.0+ | `MirrorDeck-v1.6.6.apk` | 6.8 MB |

两端版本号要一致（1.6.6，`versionCode 29`）。

---

## 删掉的东西

**PC 端**

- 删除 `app/ui/onboarding.py`（六页浮层、蜂窝插画、五颗自绘按钮，约 700 行）；
- `app/main.py` 启动时不再判断引导开关，`MainWindow.open_onboarding()` 一并移除；
- 配置里的 `onboarded` 字段从 `app/settings.py` 删掉（老配置里残留这个键也不会报错，读的时候直接忽略）；
- 「设置 → 关于」里的「重新查看首次设置」按钮去掉。

**手机端**

- 删除 `Onboarding.kt`（五屏引导、权限逐条授予、局域网发现、权限级别，约 800 行）；
- `MainActivity` 恢复成原来的启动流程：建壳 → 申请通知权限 → 申请短信/相册权限，不再先盖引导；
- `PhonePrefs.onboarded` 删掉；
- 「我的 → 帮助与支持」里的「首次设置」入口去掉（「新手引导」那四步说明保留，那是另一套使用说明，不是首启流程）；
- 返回键恢复系统默认行为，不再"先退一步再关"。

**保留的**

- 配对弹窗（首页那颗「+」）没动，它是有事才点的，不属于挡路的引导；
- 手机端壁纸仍然没有，纯色底；
- 「设置 → 关于」的版本号、配置文件路径说明照旧。

---

## 升级说明

- PC：覆盖安装即可。如果 1.6.5 已经写过 `onboarded: true`，1.6.6 读配置时会忽略这个键，不影响其他设置。
- 手机：`versionCode` 29，可直接覆盖安装，配对记录和设置都在。
- 回滚：装回 1.6.5 会重新出现引导（配置文件里没有开关就按"没看过"处理）。

---

## 构建

```
build_pc.bat          # dist\pc\MirrorDeck\ + dist\MirrorDeck-PC-v1.6.6.zip
build_installer.bat   # dist\MirrorDeck-Setup-v1.6.6.exe
android\build-apk.bat # dist\MirrorDeck-v1.6.6.apk
publish_release.bat   # 提交 + tag + Release
```

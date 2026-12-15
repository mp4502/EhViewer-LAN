# EhViewer LAN

在 Linux 桌面上浏览和阅读画册，用 Android 手机管理下载、本地收藏、图片保存和阅读进度。手机保留站点登录状态，Linux 端只需输入手机显示的地址和配对令牌。

## 下载安装包

在 [GitHub Releases](https://github.com/mp4502/EhViewer-LAN/releases) 下载 Android 0.2.0 预览版。Linux 阅读器 0.3.0 兼容这版手机端，在本仓库根目录运行 `sh linux/build-deb.sh` 即可生成新版安装包。大多数 64 位安卓手机选择第一项。

| 设备 | 安装包 |
| --- | --- |
| Android 8.0 及以上，ARM64 手机 | `EhViewer-LAN-0.2.0-arm64-v8a-debug.apk` |
| Android 8.0 及以上，x86-64 设备或模拟器 | `EhViewer-LAN-0.2.0-x86_64-debug.apk` |
| Debian / Ubuntu，ARM64 或 x86-64 | `ehviewer-lan_0.3.0_all.deb` |

Android 预览版使用调试签名，包名为 `moe.tarsin.ehviewer.debug`。它有独立的应用数据。安装后请在这个版本中配置站点、登录状态和下载目录。

在 Linux 安装包所在目录运行以下命令。APT 会安装当前架构的 Python 3、Qt 5 和图片解码依赖。

```sh
sudo apt install ./ehviewer-lan_0.3.0_all.deb
ehviewer-lan
```

## 配对和阅读

共享使用局域网 HTTP，传输内容未经加密。请只在可信网络中开启共享，妥善保管配对令牌。配对设备可以使用手机当前的账号浏览画册，也可以在手机上发起下载、管理本地收藏和保存图片。

1. 两台设备接入同一个局域网。在手机「下载」页点顶部的局域网图标，开启「通过局域网共享画册」，保持应用在前台并解锁。
2. 在 Linux 窗口输入手机显示的地址和配对令牌。省略端口时使用 `8347`。连接后可在「手机下载」「在线浏览」「手机收藏」中搜索画册，点封面阅读。在线浏览使用手机当前的站点和登录状态。旧版共享端仅显示下载列表。
3. 在阅读器顶部点「下载到手机」将整本加入手机下载队列，点「收藏到手机」加入手机本地收藏，点「保存此页到手机」把当前页保存到手机相册。阅读器在图片显示成功后向手机同步进度，再次打开会从手机记录的页码继续。

### 阅读模式和预载

在阅读器顶部选择模式。切换时保留当前页。

| 模式 | 向后阅读 | 往回看 |
| --- | --- | --- |
| 单页正向 | → 或向左滑 | ← 或向右滑 |
| 单页反向 | ← 或向右滑 | → 或向左滑 |
| 连续滚动 | 向上拖动、滚轮向下或 ↓ | 向下拖动、滚轮向上或 ↑ |

- 按空格或 Page Down 前进，Shift + 空格或 Page Up 后退。单页模式每次翻一页，连续模式每次移动约九成屏幕。连续模式下还可以用 ← / → 跳到上一页或下一页。
- 输入页码跳页，Home / End 到首尾页。Ctrl + 滚轮缩放，放大后拖动查看。F11 切换全屏，Esc 退出全屏或返回画册列表。
- 在左下角选预载 1、3、5 页或关闭预载。默认沿阅读方向预载 3 页。在线阅读时预载会消耗手机流量，关闭预载仍会加载屏幕内的页面。
- 连续模式以窗口中央的页面为当前页。只有当前页成功显示后才同步进度或允许保存。加载失败时按 R 重试，也可以先往下读。

阅读器只在内存中暂存最近的图片，最多 10 页，目标上限为 128 MiB。如果可见图片本身超过该值，会优先保留可见页并暂停预载。离开画册或断开连接时清空页面缓存，断开连接后清除令牌。手机退到后台时，在手机上重新打开 EhViewer，再点「重试」或「刷新」。已归档的 CBZ / ZIP 暂不支持逐页阅读。

## 从源码构建

### Linux

在仓库根目录运行 `sh linux/build-deb.sh`，产物在 `build/`。已安装运行依赖时，也可以运行 `python3 linux/main.py`，或进入 `linux/` 后执行 `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests` 验证配对和阅读流程。

### Android

Android 代码以 [EhViewer 上游](https://codeberg.org/EhViewer/EhViewer) 子模块和本仓库的补丁维护。构建 0.2.0 预览版时，请使用包含子模块的干净检出，并准备好 JDK 25、Android SDK / NDK 和 Rust 工具链。

```sh
git clone --recurse-submodules --branch lan/v0.2.0 https://github.com/mp4502/EhViewer-LAN.git
cd EhViewer-LAN/EhViewer
sh ../patches/apply-lan.sh
./gradlew :app:assembleDefaultDebug
```

补丁只需应用一次。APK 位于 `app/build/outputs/apk/default/debug/`。原分叉的 `patches/apply.sh` 也会应用 LAN 补丁，并额外启用[直连相关修改](https://github.com/FooIbar/EhViewer/issues/12#issuecomment-1713695222)、调整超时和应用包名。此预览版使用 `apply-lan.sh`。

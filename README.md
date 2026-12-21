# GameMic DJ · 游戏麦音乐播放器

[下载 Windows 版](https://github.com/enboyang2005/GameMicDJ/releases/latest) · [Code signing policy（代码签名政策）](#code-signing-policy) · [隐私](#隐私--privacy) · [English](#english)

开源、免费的 Windows 小工具：在游戏语音里给队友放歌。

- **分离某个软件的声音**：网易云音乐 / QQ音乐 / 酷狗 / 浏览器等，每个软件可以选三种模式，游戏声音和其他软件不受影响：
  - **只自己听**：和平时一样，队友听不到
  - **一起听**：你和队友都能听到（按进程单独录下这个软件的声音，需要 Win10 2004+）
  - **只给队友**：只有队友能听到，你自己听不到（把这个软件的输出改到虚拟声卡）
- **播放本地音乐**：mp3 / flac / wav / ogg / opus，播放列表、列表循环 / 单曲循环 / 随机 / 顺序播放、拖动进度。
- **通过游戏麦克风传出去**：你的人声 + 音乐混在一起，经虚拟麦克风送进游戏、Discord、YY、KOOK 等任何语音软件。
- **自己听不到**：送进麦克风的音乐不从你的耳机出声（需要时可以打开「耳机监听」）。
- 全局热键，在游戏里也能切歌、暂停、开关人声、调音量。

## 原理

```
 网易云 / QQ音乐 …  ──(按应用改输出设备)──┐
                                          ├─► CABLE Input ══ VB-CABLE ══► CABLE Output ──► 游戏里的「麦克风」
 你的真实麦克风 ──► GameMic DJ 混音 ──────┘                                              （队友听到）
 本地音乐文件  ──►      ↑
                        └─(可选)─► 你的耳机监听
```

- 虚拟麦克风用的是免费的 [VB-CABLE](https://vb-audio.com/Cable/)。
- 「分离某个软件」调用的是 Windows 自带的「按应用选择输出设备」功能（设置 → 系统 → 声音 → 应用音量和设备首选项），把那个软件的输出改成 CABLE Input。所以它的声音只进麦克风，你自己听不到。退出本软件或点「恢复」会改回默认。

## 使用

1. 双击 `start.bat`（或打包好的 `GameMicDJ.exe`）。第一次运行会自动安装需要的组件。
2. 没装虚拟声卡时，顶部会提示，点 **一键安装**，在弹出的官方安装窗口点 *Install Driver*，装完重启电脑。
3. 游戏 / Discord / YY / KOOK 的语音设置里，**麦克风选「CABLE Output」**。
4. 放歌：
   - 网易云 / QQ音乐 / 浏览器里的歌：放起来后，它会自动出现在左边「正在出声的软件」，选 **一起听** 或 **只给队友**。
   - 本地歌曲：右边添加歌曲或文件夹，双击播放。

麦克风、虚拟声卡、耳机都是自动选的，打开就自动运行；要改的话点右上角「设置」。
每个软件选过的模式会被记住，下次自动应用。

### 默认热键

| 功能 | 热键 |
| --- | --- |
| 播放 / 暂停 | Ctrl + Alt + P |
| 下一首 / 上一首 | Ctrl + Alt + → / ← |
| 停止 | Ctrl + Alt + S |
| 开关人声 | Ctrl + Alt + M |
| 本地音乐音量 +/- | Ctrl + Alt + ↑ / ↓ |

热键可以在 `%APPDATA%\GameMicDJ\config.json` 的 `hotkeys` 里改（[pynput 格式](https://pynput.readthedocs.io/en/latest/keyboard.html#global-hotkeys)）。

### 常见问题

- **队友听不到**：确认游戏麦克风选的是 `CABLE Output`，本软件已点「启动」，「送出」音量条在跳。
- **我自己能听到音乐**：确认「耳机监听」是「不监听」；Windows 声音设置 → 录制 → CABLE Output → 属性 → 侦听，**不要**勾选「侦听此设备」。
- **软件分离不生效**：有些软件要暂停再播放一次才会切换；也可以在 Windows「应用音量和设备首选项」里手动把它的输出改成 CABLE Input。要求 Windows 10 1803 或更新版本。
- **音乐断断续续**：把「音频驱动」从 WASAPI 换成 MME 试试。
- **热键在游戏里没反应**：游戏以管理员身份运行时，本软件也要以管理员身份运行。
- **音乐被游戏的降噪吃掉了**：关掉游戏 / Discord 的噪音抑制、回声消除、自动增益。

## 从源码运行 / 打包

需要 Python 3.10+（Windows）。

```bat
start.bat        :: 安装依赖并直接运行
build.bat        :: 跑测试并打包成 dist\GameMicDJ\GameMicDJ.exe
```

或手动：

```bat
pip install -r requirements.txt
python -m gamemicdj
```

推送 `v*` 标签时，GitHub Actions 会自动打包并发布 Release。

## 项目结构

| 文件 | 作用 |
| --- | --- |
| `gamemicdj/mixer.py` | 混音核心（纯 numpy，可单测）：音乐 + 人声、环形缓冲、重采样 |
| `gamemicdj/engine.py` | 声卡输入输出（sounddevice / PortAudio） |
| `gamemicdj/approuting.py` | 「只给队友」：按应用切换输出设备 |
| `gamemicdj/appcapture.py` | 「一起听」：按进程录音（proc-tap） |
| `gamemicdj/playlist.py` | 播放列表与播放模式 |
| `gamemicdj/hotkeys.py` | 全局热键（pynput） |
| `gamemicdj/app.py` | 图形界面（customtkinter） |
| `gamemicdj/winaudio.py` | 列出正在出声的软件、播放设备 |
| `gamemicdj/vbcable.py` | 一键下载安装 VB-CABLE |
| `gamemicdj/bootstrap.py` | 首次运行自动安装依赖 |
| `tests/` | 单元测试（`python -m pytest`） |

## 对系统的改动与卸载

GameMic DJ 是免安装的绿色软件，它对系统做的改动只有这些：

| 改动 | 什么时候 | 怎么还原 |
| --- | --- | --- |
| 安装 VB-CABLE 虚拟声卡驱动 | 只在你点「一键安装」并确认、在管理员授权窗口同意后 | 再次运行 VB-CABLE 安装程序，点「Remove Driver」 |
| 把某个软件的输出设备改成 CABLE Input（「只给队友」模式） | 只在你选择「只给队友」时 | 切回其他模式、退出本软件，或设置里点「恢复所有软件的默认输出」都会自动还原 |
| 保存设置到 `%APPDATA%\GameMicDJ\config.json` | 每次退出时 | 删除这个文件夹 |

**卸载**：退出软件 → 删除软件所在的文件夹 → 删除 `%APPDATA%\GameMicDJ`。如果不再需要虚拟声卡，按上表卸载 VB-CABLE。

## 隐私 / Privacy

This program will not transfer any information to other networked systems unless specifically requested by the user.

本软件不会收集或上传任何信息。只有在你主动点「一键安装」时，才会从 VB-Audio 官网（vb-audio.com）下载 VB-CABLE 安装包；从源码运行（非 exe）且缺少依赖时，会从 PyPI 下载 Python 组件。

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

- Committers and reviewers: [Members](https://github.com/enboyang2005/GameMicDJ/graphs/contributors)
- Approvers: [Owners](https://github.com/enboyang2005)

只有本仓库源码通过 GitHub Actions 自动构建出的 `GameMicDJ.exe` 会被签名；每次签名都需要维护者在 SignPath 上人工批准。

## English

**GameMic DJ** is a free, open-source Windows tool for playing music into game voice chat.

- Pick any app that is playing audio (NetEase Cloud Music, QQ Music, Spotify, a browser…) and choose per app: **only me** (normal), **both** (you and your teammates hear it, captured per process via WASAPI process loopback), or **teammates only** (the app's output is switched to the virtual cable, so you don't hear it).
- Play local music files (mp3/flac/wav/ogg/opus) with a playlist.
- Your voice and the music are mixed into a virtual microphone ([VB-CABLE](https://vb-audio.com/Cable/)); select "CABLE Output" as the microphone in your game / Discord.
- Global hotkeys, automatic device selection, one-click VB-CABLE installer.

Download: [Releases](https://github.com/enboyang2005/GameMicDJ/releases/latest). License: MIT. Built from this repository by GitHub Actions.

## 许可证

[MIT](LICENSE)。欢迎提 Issue 和 PR。

本软件与 VB-Audio 无关；VB-CABLE 是 VB-Audio 的捐赠软件，请按其许可使用。请遵守游戏和语音平台的规则，别在不欢迎放歌的场合放歌，也请注意音乐版权。

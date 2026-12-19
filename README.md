# 神形情兼具的自主交互数字人 · 大脑

**数字人**是一个带有记忆、情绪和日常活动的单人数字伙伴。这个仓库有两部分。

- **大脑服务**负责听懂对话、记住事情、决定此刻想做什么，并根据执行结果更新下一步。
- **浏览器画室**负责呈现表情、动作和声音。电脑上就能体验，调试大脑不需要启动虚幻引擎。

做 MetaHuman、VR 和混合现实的同学，请同时看 [数字人前端 · UE 5.8](https://github.com/zangyegui/digital-human)。

| 你想做什么 | 从这里开始 |
|---|---|
| 先看大脑的整体结构，再按链路读源码 | [Agent Harness 总体架构](docs/00-Agent-Harness-总体架构.md) |
| 第一次把数字人跑起来 | [环境配置指南](docs/04-环境配置.md) |
| 把新界面、传感器或执行器连上大脑 | [大脑控制接口](docs/01-大脑控制接口.md) |
| 看懂一次说话、思考、行动和学习的过程 | [心智与行动](docs/02-心智与行动.md) |
| 对照前端的控制接口，准备 UE 或混合现实联调 | [UE 与混合现实接入](docs/03-UE与混合现实接入.md) |
| 接手开发、定位故障、跑测试或打包 | [交接操作手册](docs/05-交接操作手册.md) |

## 现在的状态（2026-12-18）

![数字人在浏览器画室里，右侧可以查看心境、房间和行为轨迹](docs/img/studio.jpg)

当前版本 **3.25.2**。在 Windows 上可以独立运行浏览器画室。

- **对话和情绪**由 DeepSeek 决定。项目默认请求 `deepseek-flash`，推理强度为 `max`。心境面板能看到同一时刻并存的感受和意愿。
- **全双工通话**可选用千问 Audio 实时输入。你可以一边听一边插话，语音合成和播放分开处理。被打断后，播放端会回报进度。[通话说明](docs/全双工语音试用.md)
- **记忆和学习**保存在本机。数字人可以回查原文、做练习、记录出错的地方，再换一道题验证。这里的学习更新记忆和行为策略，不在本地训练大模型。
- **主动联系**会考虑上一次交流、时间和当前状态。几小时没聊天时，她可以重新问候。没有回复时不会隔几分钟继续问。
- **专用安卓**能打开支持的公开页面。她说要去看手机时，播放回执会触发已经选好的动作。画面来自模拟器，遇到登录或支付页面会隐藏。[这版修了什么](docs/云端3252主动问候与手机.md)

| 日常活动 | 心境与动机 | 学习记录 |
|---|---|---|
| ![画室日常与活动位置](docs/img/room.jpg) | ![同一时刻的多种情绪](docs/img/mood.jpg) | ![处理空序列的练习和反馈](docs/img/study.jpg) |

图片来自隔离演示环境。心情和练习是示例数据，没有使用个人对话、摄像头或手机截图。

## Agent Harness 总体架构

从上往下看一轮对话如何变成行动。沿橙色箭头往回看，播放进度、安卓页面和练习结果会怎样影响下一轮。

[![数字人大脑的总体架构，含推理路由、工具权限、动作回执与记忆学习](docs/img/digitalhuman-agent-harness.svg)](docs/img/digitalhuman-agent-harness.svg)

[打开原尺寸 SVG](https://raw.githubusercontent.com/shank000/digital-human-brain/main/docs/img/digitalhuman-agent-harness.svg) · [按图查源码，追踪一次手机操作](docs/00-Agent-Harness-总体架构.md)

## 仓库里有什么

| 路径 | 内容 |
|---|---|
| [run.py](run.py) · [digitalhuman/server.py](digitalhuman/server.py) | 本机服务、接口和 WebSocket |
| [digitalhuman/agent.py](digitalhuman/agent.py) · [digitalhuman/cognition.py](digitalhuman/cognition.py) | 主循环、模型决策、动作与回执 |
| [digitalhuman/](digitalhuman/) | 感知、情绪、记忆、声音、学习和工具 |
| [harness/](harness/) · [skills/](skills/) | DeepSeek Harness 运行时清单、角色设定和技能 |
| [web/](web/) | 电脑与手机界面、立绘、语音播放和口型 |
| [mobile/](mobile/) · [deploy/](deploy/) | 安卓组件源码和可选的手机访问配置 |
| [scripts/](scripts/) · [tests/](tests/) | 配置、构建、联调、回放和回归测试 |
| [docs/](docs/) · [GUIDE.md](GUIDE.md) | 接口、设计记录、功能详解和历次验证 |

## 三分钟上手

准备 Windows、Python 3.13、Node.js 和 npm。首次安装需要联网，依赖下载时间取决于网络。

1. 克隆仓库，进入项目目录。
2. 双击 [启动数字人.bat](启动数字人.bat)，等浏览器打开 [本机画室](http://127.0.0.1:8765/)。
3. 打开 **连接与设置**，在本机填写自己的 DeepSeek 凭据。先试文字交流，再按需配置声音。设置和费用说明见 [环境配置](docs/04-环境配置.md)。

```powershell
git clone https://github.com/shank000/digital-human-brain.git
Set-Location digital-human-brain
.\启动数字人.bat
```

没有密钥也能启动界面、检查本地接口和运行离线测试。**关掉网页后，后台生活仍可能使用云端额度。** 完全退出请双击 [关闭数字人.bat](关闭数字人.bat)。

## 分工

| 组件 | 职责 |
|---|---|
| 本仓库的大脑 | 接收感知事件，决定说什么、看哪里、做什么，等待实际结果 |
| 本仓库的浏览器画室 | 自带的可运行执行端，负责声音、字幕、表情、房间和动作回执 |
| [UE 前端](https://github.com/shank000/digital-human) | MetaHuman、镜头、身体动作、空间舞台和 VR（fork 自 zangyegui/digital-human） |

大脑提供 `/ws/motion` 和 `/api/ack`。UE 前端 0.3.0 使用编辑器 MCP。独立桥接器 [shank000/digital-human-bridge](https://github.com/shank000/digital-human-bridge) 已把两侧接起来：动作回执、中断、语音分块、肢体和表情对齐。浏览器实时画面页 `web/ue-live.html` 通过本机中继显示 UE Simulate 视口，动作仍由桥接器送入 UE。协议细节仍见 [控制协议对照](docs/03-UE与混合现实接入.md) 和 [本机执行器样例](scripts/mr_demo.py)。

## 后续计划

1. 继续补齐桥接器尚未映射的上游限制项（呼吸、注视和更多手势）。
2. 在真实设备上检查坐标、遮挡和空间音频，分别记录编辑器与头显结果。

## 授权与声明

这是研究原型。仓库保留第三方组件的许可与来源，详见 [来源与许可](docs/来源与许可.md)、[依赖许可](licenses/) 和 [网页依赖](web/THIRD-PARTY.txt)。UE 工程和 MetaHuman 素材由前端仓库管理，未复制到这里。

公开版包含源码、内置浏览器资源和测试所需的示例。个人记忆、账号凭据、配对数据、安卓镜像、第三方客户端和仅供本机试验的歌曲片段均不随仓库分发。请勿把本机服务端口直接开放到公网。

# 数字人数字人大脑 · Agent Harness 总体架构

[返回首页](../README.md) · [查看原尺寸 SVG](https://raw.githubusercontent.com/shank000/digital-human-brain/main/docs/img/digitalhuman-agent-harness.svg) · [查看可编辑源文件](img/digitalhuman-agent-harness.svg)

![数字人的输入、主循环、两条模型调用路径、执行回执与学习反馈](img/digitalhuman-agent-harness.svg)

图对应 **3.25.2**，依据[本次发布的实现](https://github.com/shank000/digital-human-brain/tree/f1145b0ce60825bd8d77d6acb01c3ba065b22063)。绿色箭头表示请求与执行，橙色表示回执、记忆和学习反馈，虚线标出仍需实现的 UE 适配器。

## 用一次真实操作读图

假设数字人挑好了一个视频，决定先跟你打个招呼，再去看手机。

1. **选好动作。** [主循环](../digitalhuman/agent.py#L3165) 检查手机、作息、额度等条件，确定主题和应用。[动身前的招呼](../digitalhuman/departure.py) 可以让模型先说一句，也可以直接执行。
2. **等这句话结束。** 选择先说时，用动作编号把招呼和待执行的操作关联起来。[播放回执](../digitalhuman/agent.py#L954) 到达后，确认没有被打断，再启动[已选好的阅读](../digitalhuman/agent.py#L3220)。这条回执只说明上一句话的交付结果。
3. **核对她看到了什么。** [阅读流程](../digitalhuman/agent.py#L3250) 取得资料，[安卓设备层](../digitalhuman/android.py) 重新核对前台与页面标题。只有搜索结果时，不能说手机已经打开了目标页。标题匹配也不能证明看完了视频。
4. **把记录用于下一次。** 有出处的材料进入[阅读档案](../digitalhuman/discovery.py)。在允许保留记忆的前提下，后来聊到相关事物时可以回查。空闲时还可以通过[阅读练习](../digitalhuman/rehearsal.py)验证能否独立答对。

连续操作的入口另见 [Android Use](../digitalhuman/android_agent.py)。它可以在查证过程中反复观察和选择操作。图中的 MCP 工具与右侧专用安卓共用同一台设备。

## 讨论技术细节时从哪里看

| 图中位置 | 核心问题 | 实现 |
|---|---|---|
| 入口与时钟 | 谁触发这一轮，什么时候可以先不开口？ | [服务与接口](../digitalhuman/server.py) · [用户输入](../digitalhuman/agent.py#L1218) · [自主时钟](../digitalhuman/agent.py#L4092) · [问候时机](../digitalhuman/social.py#L178) |
| 01 本轮上下文 | 她此刻知道什么，哪些内容有依据？ | [Harness.prepare](../digitalhuman/harness.py#L159) · [会话记忆](../digitalhuman/session_memory.py) · [目标延续](../digitalhuman/continuity.py) · [心境](../digitalhuman/mind.py) · [情感](../digitalhuman/affect.py) |
| 02 推理路由 | 哪些请求可以直接答，哪些需要多步调用工具？ | [路由条件](../digitalhuman/harness.py#L330) · [Cognition.decide](../digitalhuman/cognition.py#L671) · [云端调用](../digitalhuman/cloud.py) · [官方运行时](../digitalhuman/dsh.py#L176) |
| MCP 工具 | 哪些数据允许看，哪些操作允许做？ | [本轮许可范围](../digitalhuman/harness.py#L58) · [工具定义](../digitalhuman/toolbox.py) · [运行时约束](../digitalhuman/digitalhuman.dsh.yml) · [设备操作](../digitalhuman/navigation.py) |
| 03 校验与执行 | 怎样避免把推测当事实，如何处理迟到的结果？ | [结构化决策](../digitalhuman/cognition.py#L39) · [草稿核对与轮次检查](../digitalhuman/agent.py#L2576) · [动作执行](../digitalhuman/enactment.py) |
| 实时语音 | 输入、说话内容、合成和播放分别由谁负责？ | [双工收音](../digitalhuman/live_voice.py) · [可选语气识别](../digitalhuman/live_hearing.py) · [首句检查](../digitalhuman/first_voice.py) · [合成准备](../digitalhuman/early_audio.py) · [浏览器播放](../web/sound.js) |
| 反馈与学习 | 什么能保留，什么会影响下一次选择？ | [存储结构](../digitalhuman/store.py) · [历史检索](../digitalhuman/semantic.py) · [策略更新](../digitalhuman/adaptation.py#L133) · [措辞复盘](../digitalhuman/style_review.py) · [练习复验](../digitalhuman/practice.py) |
| 外部执行端 | 浏览器、UE、头显分别验证到了哪里？ | [大脑控制接口](01-大脑控制接口.md) · [UE 接口对照](03-UE与混合现实接入.md) |

## 四个容易混淆的边界

- **数字人的 Harness 与官方 DeepSeek Harness。** 本地 [Harness](../digitalhuman/harness.py) 组织本轮情境与能力。日常对话可以直连云端。符合条件的查证、规划和连续安卓操作可启用官方 DSH。两条路径使用相同的 [模型和推理强度配置](../digitalhuman/config.py)。提醒和已确认的本地动作也可以直接执行。
- **双工与推理。** 千问实时通道提供输入和话轮信号，数字人沿用原本的对话决策。已核对的首句可以先送去合成，后续部分仍要过检查。打断时应依据播放端的实际进度恢复上下文。
- **已安装与实际使用。** 102 张[技能卡](../skills/)、8 个[扩展](../digitalhuman/extensions.py)、21 项只读观察和 9 项限定工具是这一版的目录规模。单轮只使用符合情境和权限的子集。可在画室的 **行为轨迹** 核对调用记录。
- **经验更新与模型训练。** SQLite 保存允许保留的事件和证据。反馈会改变上下文范围、技能选择和工具排序。FSRS 用于复习排程，GEPA 的选择器用于比较练习方法。这里没有更新云端模型权重。具体机制见[学习与复验](云端325语音与学习.md)。

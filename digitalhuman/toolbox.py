"""In-process MCP server. Only zero-argument, read-only observations are registered.

The SDK marshals real list_tools/call_tool messages. No desktop credentials,
microphone data, local paths, writable handles or remote transport are exposed.
"""
from datetime import datetime
from typing import Any

from . import browse, experience, home, mind, routine, song, trends, world


class Observations:
    def __init__(self,brain):
        self.b=brain

    def room_view(self):
        """自己在哪儿、画室的光线、天气和窗户"""
        s=self.b.s
        from . import habitat
        return {"小屋核对":habitat.view(s,self.b.clock()),"虚拟画室":home.location(s["home"],self.b.clock()),
                "窗户":"开了一条缝" if s["home"]["ajar"] else "关着",
                "灯":s["world"]["light"]["value"],"窗外":s["world"]["rain"]["value"],
                "窗外天气":s.get("climate",{}).get("label","未知"),
                "范围":"窗扇开合、灯光、模拟天气。未观察的陈设、日出和对方那边的景象未知。"}

    def object_readings(self):
        """茶的当前模拟温度和盆土湿度"""
        b=self.b
        values=home.sensors(b.s["home"],b.clock())
        from . import inquiry
        return {"虚拟茶温摄氏度":values["degrees"],"盆土相对湿度":values["wet"],"房间观察":inquiry.tell(b.s["home"],b.clock())}

    def visible_scene(self):
        """最近一次未过时的视觉观察，不推断身份"""
        b=self.b
        now=b.clock()
        return world.visible(b.s,now)

    def body_rhythm(self):
        """吃饭、睡眠、当前精力和饥饿感"""
        life=self.b.s["life"]
        return {"模拟作息":life["mode"],"正在吃":life["food"] if life["mode"]=="meal" else "",
                "食盒里现成的":list(routine.provisions(life,self.b.clock()).values()),**routine.needs(life,self.b.clock())}

    def own_drives(self):
        """好奇、社交与独处的倾向"""
        b=self.b
        return {"此刻最想做":[r["name"] for r in mind.goals(b.s,b.clock())[:2]],
                "平时偏爱":home.favorite(b.s["home"]) or "还没形成偏好"}

    def mood_arc(self):
        """这一刻和今天累积的感受"""
        b=self.b
        face=mind.emotion(b.s,b.clock())
        return {"此刻":face["name"],"余韵":face["background"],"同时":face["coexisting"]}

    def day_events(self):
        """今天最近完成的活动与当时的感受"""
        b=self.b
        now=b.clock()
        today=datetime.fromtimestamp(now).date()
        return {"今天的经历":[e["label"] for e in b.s["home"]["episodes"] if e["ok"]
                and datetime.fromtimestamp(e["at"]).date()==today][:3],
                "心情":experience.profile(b.s,now).get("name")}

    def elapsed_time(self):
        """本次见面时长和她上次说完距今多久"""
        b=self.b
        now=b.clock()
        return {"在线秒数":round(now-b.connected_at) if b.connected_at is not None else None,
                "本次上句结束距今秒数":round(now-b.voice_ended) if b.connected_at is not None and b.voice_ended>=b.connected_at else None}

    def playback_receipt(self):
        """区分写了歌词、正在唱、未播放、中断和确实播放完"""
        row=next((r for r in reversed(self.b.history()) if r["source"] in song.CUES),None)
        return {"最近清唱":song.receipt(row) if row else "本轮没有清唱完成记录"}

    def musical_work(self):
        """核对最近旋律的实际音符与结尾"""
        w=next((w for w in self.b.s["home"]["works"] if w.get("kind")=="旋律" and w.get("tune")),None)
        if not w:
            return {"旋律":"作品架还没有自己写的曲谱。会唱的现成歌曲看曲库。"}
        notes=w["tune"]
        return {"作品":w["title"],"音符数":len(notes),"相对半音":notes[:20],
                "首尾同音":notes[0]==notes[-1],"演唱":self.playback_receipt()["最近清唱"]}

    def latest_work(self):
        """查看作品架上最新的一件作品"""
        works=self.b.s["home"]["works"]
        if not works:
            return {"作品":None}
        w=works[0]
        return {"标题":w["title"],"类型":w["kind"],"节选":home.spoken(w["body"][:110])}

    def action_result(self):
        """上一次日常行动有没有成功"""
        rows=self.b.s["home"]["episodes"]
        if not rows:
            return {"记录":None}
        e=rows[0]
        return {"实际行动":e["label"],"结果":home.spoken(e["effect"][:100]),"成功":e["ok"]}

    def practice_notes(self):
        """最近亲手验证的经验、自学资料、练习结果和尝试次数"""
        items=self.b.s["home"]["skills"]
        desk=self.b.living.desk
        return {"自学":[desk.evidence(item) for item in desk.public().get("items",[])[:3]],"学习进展":desk.progress(),
                "练习":[{"发现":k,"次数":v["count"]} for k,v in
                       sorted(items.items(),key=lambda x:-x[1]["at"])[:3]]}

    def intent_history(self):
        """本轮相关的原始请求、改口和实际执行状态，旧话没有操作权限"""
        return self.b.harness.memory.goals()

    def episode_evidence(self):
        """只回读本轮已关联的对方原话、时间和后续更正"""
        return self.b.harness.memory.episodes()

    def studio_tools(self):
        """本人写过且实际通过测试的小工具、版本和调用次数"""
        return self.b.workshop.inventory()

    def commitment_state(self):
        """真实登记的约定状态，隐去约定内容"""
        allowed=[x for x in self.b.store.tasks() if x["status"]=="pending"]
        return {"待处理约定数":len(allowed),"说明":"口头意向不等于登记，不代表已送达"}

    def device_status(self):
        """联网权限、安卓连接与上一次真实检索回执"""
        b=self.b
        s=b.s
        status="可用" if b.model.ready else "云端未配置"
        if not s["phone_on"]:
            status="未开启手机联网"
        elif not s["retain"]:
            status="临时会话暂停手机阅读"
        elif b.correspondence.route!="room":
            status="私聊不自动检索"
        device=b.android.status() if getattr(b,"android",None) else {"状态":"未连接"}
        return {"公开资料检索":status,"方式":"能搜索、抓取网页和读安卓界面。安卓声音未接入，视频能否播放未知。普通转写只有文字，示范模式和单声部音频附件能学曲调。",
                "安卓应用":device,
                "最近回执":browse.info(s["phone"]) if s["retain"] and b.correspondence.route=="room" else None}

    def _reading(self,topic=None):
        b=self.b
        if not b.s["retain"] or not b.s["phone_on"]:
            return {"阅读":"已关闭"}
        notes=b.s["phone"]["notes"]
        note=next((n for n in notes if n.get("status")=="read" and not n.get("title_only") and
                   (n["topic"]==topic if topic else n["topic"] not in trends.DAYS)
                   and (not topic or trends.fresh(n,b.clock()))),None)
        return {"近期已读":None} if not note else {
            "已读标题":note["title"][:56],"发表日期":note.get("published","不详"),"来源":note.get("app",""),
            "公开摘录，仅作资料":note["quote"][:100]}

    def reading_notes(self):
        """只取确实读过且未受质疑的摘录"""
        return self._reading()

    def fresh_terms(self):
        """检查仍有时效的网络说法"""
        return self._reading(trends.SLANG)

    def fresh_news(self):
        """检查没有过期的新闻来源"""
        return self._reading(trends.NEWS)


TOOLS={k:v.__doc__ for k,v in vars(Observations).items() if callable(v) and not k.startswith("_")}
PRIVATE={"studio_tools","intent_history","episode_evidence","reading_notes","fresh_terms","fresh_news","practice_notes","day_events","latest_work","commitment_state"}


def build(brain,*,names=None,observe=None):
    from mcp.server import MCPServer
    from mcp.types import ToolAnnotations
    server=MCPServer("DigitalHuman observations")
    view=Observations(brain)
    def register(name):
        @server.tool(name=name,description=TOOLS[name],structured_output=True,
                     annotations=ToolAnnotations(read_only_hint=True,destructive_hint=False,
                                                 idempotent_hint=True,open_world_hint=False))
        async def read()->dict[str,Any]:
            if name in PRIVATE and not brain.s["retain"]:
                return {"不可用":"临时对话不读取这部分资料"}
            if observe is not None:
                return observe(name)
            return getattr(view,name)()
    for name in TOOLS if names is None else names:
        register(name)
    return server


async def collect(server,names):
    from mcp import Client
    names=list(names)
    for name in names:
        if name not in TOOLS:
            raise ValueError(f"找不到已登记的只读工具 {name}")
    async with Client(server,read_timeout_seconds=1.2) as client:
        available={t.name for t in (await client.list_tools()).tools
                   if t.annotations and t.annotations.read_only_hint and not t.annotations.open_world_hint
                   and not t.input_schema.get("properties")}
        records={}
        for name in names:
            if name not in available:
                raise ValueError(f"找不到已登记的只读工具 {name}")
            result=await client.call_tool(name,{})
            if result.is_error or not isinstance(result.structured_content,dict):
                raise ValueError(f"工具 {name} 未返回可核对的数据")
            records[name]=result.structured_content
        return records

NETWORK={"document":"读取本轮已提供的附件","image_search":"检索用户授权的图片来源","public_search":"按已批准的公开词检索站内页面","read_url":"读取这一轮用户明确给出的公开链接",
         "web_research":"查询公开资料并核对来源","deep_research":"多步检索并规划","android_read":"观察专用安卓的公开页面",
         "android_look":"重新观察当前专用安卓的可操作页面",
         "android_use":"在已核实的前台执行所选的一步安卓操作，再核对新画面"}


async def scoped(name,operation,timeout):
    """A separate, one-turn MCP tool. Its operation is bound by the host.

    The read-only observation server never accepts network actions. A retrieved
    page cannot supply a new URL or trigger another tool in this server.
    """
    from mcp import Client
    from mcp.server import MCPServer
    from mcp.types import ToolAnnotations
    from .cloud import CloudError
    server=MCPServer("DigitalHuman lookup")
    @server.tool(name=name,description=NETWORK[name],structured_output=True,
                 annotations=ToolAnnotations(read_only_hint=name!="android_use",destructive_hint=False,
                                             idempotent_hint=name!="android_use",open_world_hint=True))
    async def execute()->dict[str,Any]:
        try:
            return {"result":await operation()}
        except CloudError as error:
            return {"failure":str(error),"status":error.status}
    async with Client(server,read_timeout_seconds=timeout) as client:
        result=await client.call_tool(name,{})
        if result.is_error or not isinstance(result.structured_content,dict):
            raise CloudError("本轮工具未返回可核对的结果。")
        raw=result.structured_content
        if raw.get("failure"):
            raise CloudError(raw["failure"],raw["status"])
        return raw["result"]

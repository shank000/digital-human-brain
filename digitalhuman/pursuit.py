"""Follow up blocked requests with evidence. No speech or device actions from a retry."""
import asyncio
import json
import logging
import re

import httpx

from . import browse, continuity, song, scores, songstudy
from .cloud import CloudError

log=logging.getLogger("digitalhuman")
MOBILE="https://im.qq.com/mobileqq/"
MANIFEST="https://qq-web.cdn-go.cn/im.qq.com_new/latest/rainbow/mobileConfig.json"
APK=re.compile(r"https://downv6\.qq\.com/qqweb/QQ_1/android_apk/([A-Za-z0-9_.-]{1,128})\.apk")
SOFTWARE=re.compile("安装|装没装|装好|装了|下载|商店|应用市场|装上|软件|怎么装|从哪装|有QQ|有[没么]有|入口|官网|能装|装个|装一|手机.{0,5}QQ|QQ.{0,5}装",re.I)
DECLINE=re.compile("不(?:必|许|要|用|准|想|能)|别(?:看|查|去|装|找)|取消|算了|不装|不用管|别管|先停|不需要|别再|别上网|别联网|不联网|线下|离线|假如|原话|如果|比如")
APP="腾讯手机 QQ"
VOICE="带词版本"
LATER=(24,120,600)
# A brief acknowledgment doesn't cancel a read-only check already in progress.
ASSENT=re.compile(r"(?:嗯+|哦+|噢+|好+|行|好的|可以|明白了|知道了|谢谢)[啊呀呢嘛，,。！! ]*")
FRESH=6*3600


async def official_qq(transport=None):
    """Same public manifest linked by the product page. HEAD only for the installer."""
    try:
        async with asyncio.timeout(4.0),httpx.AsyncClient(
                transport=transport,follow_redirects=False,timeout=3.5) as client:
            async with client.stream("GET",MANIFEST) as response:
                response.raise_for_status()
                data=bytearray()
                async for block in response.aiter_bytes(4096):
                    data.extend(block)
                    if len(data)>16384:
                        return ("官网配置比预期大，暂停核对","",False)
            manifest=json.loads(data)
            info=manifest["android"]
            version=info["version"]
            link=info["x64Link"]
            match=APK.fullmatch(link)
            if (not re.fullmatch(r"\d{1,3}(?:\.\d{1,4}){2,3}",version) or not match
                    or not match[1].startswith(version+".")):
                return ("官网版本和文件地址不匹配","",False)
            head=await client.head(link)
            head.raise_for_status()
            if (head.headers.get("content-type","").split(";")[0]!="application/vnd.android.package-archive"
                    or int(head.headers.get("content-length","0"))<=0):
                return ("官网入口没有返回可核对的安装包信息","",False)
            return "官网有安卓下载入口",version,False
    except httpx.HTTPStatusError as exc:
        code=exc.response.status_code
        return f"访问官网返回 HTTP {code}","",code in (408,502,503,504)
    except (TimeoutError,httpx.TimeoutException):
        return "官网核对超时","",True
    except httpx.HTTPError:
        return "官网连接失败","",True
    except (TypeError,KeyError,ValueError,UnicodeError,OverflowError,RecursionError):
        return "官网资料格式已变，无法确认版本","",False


def alternatives(scene):
    """Do not infer a substituted title or a different singing mode as consent."""
    if (not scene.get("可选择清唱") or scene.get("曲库") or not scene.get("点的歌")
            or scene.get("想听的版本")!="带歌词"):
        return
    return "缺少能唱的带词版本" if not scene.get("可换的带词曲目") else "有其他带词曲目，等对方选或让她挑"


class Pursuit:
    def __init__(self,b):
        self.b=b
        self.db=b.store.db
        self.checking=None

    def available(self):
        return self.b.continuity.available() and self.b.correspondence.route=="room"

    def _write(self,origin,area,at,n,result,version="",later=False):
        due=at+LATER[n-1] if later and 1<=n<=len(LATER) else 0
        self.db.execute("""INSERT INTO approach(origin,area,at,attempts,result,version,due)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(origin) DO UPDATE SET at=excluded.at,
            attempts=excluded.attempts,result=excluded.result,version=excluded.version,due=excluded.due""",
            (origin,area,at,n,result,version,due))

    def _active(self,ref):
        b=self.b
        # Removing the originating turn, changing session or withdrawing consent
        # also invalidates already-running requests, even when network I/O finishes.
        row=b.continuity.raw(ref)
        return (self.available() and continuity.allowed(row) and row["session"]==b.s["session"]
                and b.s["phone_on"] and not DECLINE.search(row["text"]))

    def _describe(self,result,version,later,cached=False):
        info={"查到":result,"出处":MOBILE,"范围":"只查过网址，未下载。"}
        if version:
            info["安卓版本号"]=version
            info["能确认的"]="即使手机上没有商店，官网也有入口。"
        if later:info["打算"]="连接暂时没成功，空闲时再核对。"
        if cached:info["时间"]="此前几小时内核对过，本轮没有重新打开。"
        return info

    async def _score(self,scene,text,ref,gen):
        """Network evidence can enable a new option, never act as consent to sing."""
        b=self.b
        titles=scene.get("点的歌",[])
        if len(titles)!=1 or not b.harness.official or not scene.get("可选择清唱") or scene.get("曲库"):return
        title=titles[0]
        artist=scene.get("点的歌手","")
        if (not (browse.safe(title) or (scores.clean(title) in scores.TITLES and re.fullmatch(r"[\u3400-\u9fff]{1,24}",title)))
                or artist and not browse.safe(artist) or browse.DENY.search(text)
                or re.search(r"(?:别|不要|不用|不许|不必|不能|请勿|禁止|不可以|不准).{0,6}(?:上网|联网|查|搜|找|发给|学歌)|(?:离线|不联网|别开手机|取消|算了|不用管|别管|先停|假如|原话|如果|比如)",text)
                or continuity.ended(text)):
            return
        def current():
            row=b.continuity.raw(ref)
            return (gen==b.generation and self.available() and b.s["phone_on"] and ref==b.continuity.current
                    and continuity.allowed(row) and row["session"]==b.s["session"])
        if not current():return
        self.checking=(gen,title)
        with self.db:b.notice("sense","核对《"+title+"》的唱词和旋律")
        b.publish()
        try:
            item=await songstudy.study(title,artist)
        except CloudError as exc:
            if not current():return
            scene["演唱条件"]=str(exc)
            b.notice("failure",str(exc))
            with self.db:self._write(ref,VOICE,b.clock(),1,str(exc))
            return False
        finally:
            if self.checking==(gen,title):
                self.checking=None
                b.publish()
        if not current():return
        with self.db:
            b.music.learn(item,b.clock(),b.s["retain"])
            self.learned(item)
        key=("h-" if scene.get("想听的版本")=="无词哼唱" else "")+item["id"]
        track=b.repertoire()[key]
        scene["曲库"]=song.songs({key:track})
        scene.pop("可换的带词曲目",None)
        scene["演唱条件"]="本轮已核对"+track["version"]+"，可以直接选这段。还未演唱。"
        with self.db:b.notice("sense","《"+title+"》 · "+track["version"]+" · "+str(item["seconds"])+" 秒")
        return True

    async def prepare(self,scene,text,history,gen):
        b=self.b
        lookup=scene.pop("可查词谱",False)
        if not history or not self.available() or scene.get("模式")=="自主":
            return
        ref=history[-1].get("id",0)
        if ref!=b.continuity.current or ref<=0:return
        if lookup:
            found=await self._score(scene,text,ref,gen)
            if found is not None or gen!=b.generation:return
        question=scene.get("安卓软件核实")
        blocked=alternatives(scene)
        if blocked and continuity.allowed(history[-1]):
            with self.db:
                self._write(ref,VOICE,b.clock(),1,blocked)
            return
        if (not question or question.get("软件")!="未检测到" or not SOFTWARE.search(text)
                or not self._active(ref) or not b.harness.official or not b.android.enabled):
            return
        now=b.clock()
        recent=self.db.execute("""SELECT result,version,due,at FROM approach
            WHERE area=? AND at BETWEEN ? AND ? ORDER BY at DESC LIMIT 1""",(APP,now-FRESH,now)).fetchone()
        if recent and (recent[1] or recent[2] or now-recent[3]<120):
            question["另一条途径"]=self._describe(*recent[:3],cached=True)
            question["这次"]="接着聊他关心的那一步，前面说清的部分省略。"
            return
        result,version,later=await official_qq()
        if b.generation!=gen or not self._active(ref):
            return
        question["另一条途径"]=self._describe(result,version,later and b.s["initiative"])
        question["这次"]="按自己的意愿说眼下的情况。不用逐项复述核对过程和限制。"
        with self.db:
            self._write(ref,APP,b.clock(),1,result,version,later and b.s["initiative"])
        b.notice("sense",APP+" · "+result)

    def public(self):
        if not self.available():return
        row=self.db.execute("""SELECT p.* FROM approach p JOIN episode e ON e.id=p.origin
            WHERE e.session=? AND e.active=1 AND p.at BETWEEN ? AND ?
            AND (p.area!='带词版本' OR EXISTS (SELECT 1 FROM intention i WHERE i.latest=p.origin
                AND i.state='条件不足' AND NOT EXISTS (SELECT 1 FROM intention n WHERE
                n.session=i.session AND n.domain='演唱' AND n.latest>i.latest)))
            ORDER BY p.origin DESC LIMIT 1""",
            (self.b.s["session"],self.b.clock()-86400,self.b.clock())).fetchone()
        if not row:return
        return dict(row)

    def _idle(self):
        b=self.b
        now=b.clock()
        return (b.s["initiative"] and b.s["phone_on"] and b.s["life"]["mode"]=="awake" and
                (b.listeners or b.s["background"]) and b.phase=="idle" and not b.speaking and
                not b.thinking and not b.attention.holding and not b.s["busy"] and not b.s["quiet"]
                and now-max(b.s["last_user"],b.s["last_spoke"])>12
                and max(b.floor_until,b.typing_until)<=now and self.available())

    async def revisit(self):
        """Recheck transient conditions only. Success never replays the original action."""
        b=self.b
        if not self._idle():return
        now=b.clock()
        row=self.db.execute("""SELECT p.origin,p.attempts FROM approach p JOIN episode e ON p.origin=e.id
            WHERE p.area=? AND e.active=1 AND e.session=? AND p.due>0 AND p.due<=? AND e.at>?
            ORDER BY p.origin DESC LIMIT 1""",(APP,b.s["session"],now,now-3600)).fetchone()
        if not row or not self._active(row[0]) or not b.harness.official or not b.android.enabled:return
        ref,n=row
        gen=b.generation
        if any(not ASSENT.fullmatch(row[0]) for row in self.db.execute(
                "SELECT text FROM episode WHERE id>? AND role='user' AND active=1 AND session=?",
                (ref,b.s["session"]))):
            with self.db:self.db.execute("UPDATE approach SET due=0 WHERE origin=?",(ref,))
            return
        live=b.android.public()
        if not live["connected"]:return
        if "qq" in live["apps"]:
            result,version,later="设备已检测到 QQ，未核对登录","",False
        else:
            result,version,later=await official_qq()
        if b.generation!=gen or not self._active(ref):return
        with self.db:
            self._write(ref,APP,b.clock(),n+1,result,version,later)
        b.notice("sense",APP+" · "+result)
        b.publish()

    def supersede(self,text):
        if not self.available() or ASSENT.fullmatch(text):return
        if DECLINE.search(text) or continuity.ended(text):
            self.db.execute("""DELETE FROM approach WHERE (due>0 OR area=?) AND origin IN
                (SELECT id FROM episode WHERE session=?)""",(VOICE,self.b.s["session"]))
        else:
            self.db.execute("UPDATE approach SET due=0 WHERE due>0 AND origin IN (SELECT id FROM episode WHERE session=?)", (self.b.s["session"],))

    def learned(self,item):
        if not self.available() or not item.get("words"):return
        for row in self.db.execute("""SELECT a.origin, i.subject FROM approach a
             JOIN intention i ON i.latest=a.origin WHERE a.area=? AND i.state='条件不足'
             AND i.session=? ORDER BY a.origin DESC LIMIT 10""",(VOICE,self.b.s["session"])).fetchall():
            evidence=self.b.continuity.raw(row[1])
            if (continuity.allowed(evidence) and any(scores.clean(title)==scores.clean(item["title"])
                    for title in song.named(evidence["text"]))):
                self._write(row[0],VOICE,self.b.clock(),2,"刚学到了对应唱词，等新的演唱邀请")

    async def run(self):
        while True:
            await asyncio.sleep(6)
            try:
                await self.revisit()
            except Exception as exc:
                log.warning("Read-only lookup paused: %s",type(exc).__name__)
                await asyncio.sleep(45)

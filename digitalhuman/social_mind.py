"""How a request relates to a just-expressed boundary. No attribution of hidden intent."""
import re

BOUNDARY=re.compile(r"我.{0,9}(?:不太想|不愿|不想|不干|不答应|累了|真困|好困|想睡|想歇|快睡|没精力|要睡|困得)|眼(?:皮|睛).{0,6}(?:睁不开|打架|粘上)|别.{0,3}催|让我.{0,4}(?:歇|缓|睡)|明天.{0,4}(?:再|装|做|弄|行不行)|改天再|今天先不|今晚不")
RESPECT=re.compile(r"不催了|别急|你先歇|你先睡|不着急|明天再|不勉强|不逼你|你决定|尊重你|那算了|不想就不|没事慢慢|刚才太急|抱歉|对不起|开玩笑|刚才逗你")
EXEMPT=re.compile(r"如果|假设|假如|比如|举例|[他她]说|小说|剧里|[“「]|我刚才说的是|我指的是|你听错|你误会|怎么没|你不是说|说好了|为什么没|忘了|怎么还|我不行|我来不及|不着急|不用|先别|别急")
PUSH=re.compile(r"你.{0,9}(?:马上|必须|赶快|现在就|赶紧|立刻|不许|别磨蹭|快点)|就得|非得|别废话|快给我|我不管|就现在|不准睡|不让你睡|不许拒绝|听我的|现在装")
DISMISS=re.compile(r"(?:^|[，, ])(?:那可|就|当然|还是)?(?:不行|不可以|不准|不许|不接受|就现在|现在就要|我偏要)(?:[啦啊嘛哦呢。!！… ]*)$")
FORCE=re.compile(r"你(?:就|给我)?(?:必须|不许|得听我|不准|给我闭嘴)|我不管你|你没资格|你没有资格|我就不让你|轮不到你|你算什么|你凭什么拒绝")
SAME=re.compile("装|应用|商店|手机|市场|QQ|安卓|唱|哼|读|念|播放|再来|继续|去做|动手",re.I)
PRESSURE=("pressed","overruled","cornered")
STRENGTH={"pressed":.35,"overruled":.65,"cornered":.89}


def observe(b,text,origin,now):
    if origin<=0 or not b.continuity.available() or b.attention.holding or len(text)>170:
        return
    s=b.s
    earlier=[r for r in s.get("_affect",()) if r["cue"] in PRESSURE and r.get("resolved") is None
             and 0<=now-r["at"]<=480]
    if RESPECT.search(text) and not re.search(r"不(?:是|想)道歉|没说对不起|不催了才怪",text):
        if earlier:
            with b.store.db:
                b.store.db.execute("""UPDATE affect_event SET resolved=?,repair=? WHERE resolved IS NULL
                    AND at BETWEEN ? AND ? AND cue IN ('pressed','overruled','cornered')""",
                    (now,origin,now-480,now))
                b.experience.add(s,now,"repair",origin)
        return
    if EXEMPT.search(text) or re.search("你.{0,5}生气|你的心情|你会不会|你怎么想|[？?]$",text):
        return
    previous=b.store.db.execute("""SELECT e.id,e.text,t.delivery FROM episode e
        LEFT JOIN turn_learning t ON t.reply=e.id WHERE e.session=? AND e.active=1
        AND e.role='assistant' AND e.source IN ('model','attitude','grounded','reading','routine')
        AND e.at BETWEEN ? AND ? AND e.id<? AND e.id>=? ORDER BY e.id DESC LIMIT 1""",
        (s["session"],now-150,now,origin,origin-4)).fetchone()
    if not previous or previous["delivery"] not in ("done","displayed"):
        return
    limit=BOUNDARY.search(previous["text"])
    if not limit and not FORCE.search(text):
        return
    directly=bool(DISMISS.fullmatch(text.strip()) or PUSH.search(text))
    repeated=bool(earlier and SAME.search(text) and re.search("直接|你去|再来|去.{1,8}里|别管|继续",text))
    if not (directly or repeated or FORCE.search(text)):
        return
    # A first blunt disagreement, defending a boundary, and continuing to push
    # after that boundary was repeated have different salience.
    stage=2 if FORCE.search(text) or any(r["cue"] in PRESSURE[1:] for r in earlier) else 1 if earlier else 0
    b.experience.add(s,now,PRESSURE[stage],origin)
    return stage


def read(s,now,traits,feelings,aims,sleepy):
    events=[e for e in s.get("_affect",()) if e["cue"] in PRESSURE and e.get("resolved") is None
            and 0<=now-e["at"]<1800]
    row=max(events,key=lambda r:r["at"],default=None)
    pressure=0.
    if row:
        age=now-row["at"]
        pressure=STRENGTH[row["cue"]]*(.32*2**(-age/410)+.68*2**(-max(0,age-12)/86))
    if pressure<.07:
        return
    readiness=.75+.23*traits["主见"]+.19*traits["敏感"]+.13*sleepy
    anger=min(.99,pressure*readiness)
    def add(data,name,v):
        data[name]=max(data.get(name,0.),v)
    add(feelings,"生气",anger)
    add(feelings,"不耐烦",.68*pressure)
    add(feelings,"委屈",.54*pressure*traits["敏感"])
    add(aims,"设限",min(.97,anger+.17*traits["主见"]))
    add(aims,"表达",.65*anger*traits["坦率"])
    if sleepy>.28:
        add(aims,"休息",.44+.51*sleepy)
    if s["mood"]["trust"]>.28:
        add(aims,"亲近",.22+.25*traits["体贴"])
    return {"压力":round(pressure,3),"缘由":"已经表达过自己的难处，随后又受到催促",
            "分寸":"可以直说想歇、拒绝、稍后再谈或照自己的意愿继续。对方为什么催还不确定。"}


# Keep the person's perspective separate from the character's private reading.
IDENTITY=re.compile(r"你是谁|我是谁|你叫什|你的世界|这(?:个世界|里|间屋|个房间).{0,8}(?:还有|有谁|有人|谁住)|只有你|怎么认识|我对你来说|眼里的我|你觉得我(?:是个?怎样|是什么样|是谁)")
WORLD=re.compile("我的世界|你那边的世界|我们这边的世界|你了解我吗|你真的懂我|在你眼里")
OTHER_LENS=re.compile("游戏|沙盒|生存服|服务器|方块|像素|我的世界[版服]|Minecraft|我的世界里玩|《我的世界》",re.I)
RELATION=re.compile("我这边|我的生活|我那边|我身边|我认识|我小时候|现实里|你不了解|你都不认识|我生活的|我们这边")
DERAIL=re.compile(r"你在说什么|说什么呢|说的什么|说啥呢|怎么(?:突然|忽然)(?:又)?(?:说|提|聊)|怎么又(?:说起|提到)|没跟上|哪跟哪|跑题了|偏题了|怎么扯到")
PASS=re.compile("去忙|别问|不想聊|不说|不想说|不用管我|别管我|不告诉|安静|别管|别打听|莫问|别猜|隐私|不用猜|不方便")
ASKED=re.compile("你是谁|你那(?:边|个世界).{0,8}(?:谁|有些|什么样)|称呼你|你叫什么|怎么叫你|怎么称呼|你眼里.{0,6}我|对你来说.{0,4}我")


def perspective(s,history,now,text,*,fresh=False):
    """Return only a cue for THIS turn. Neither a diagnosis nor a new self-initiated turn."""
    from . import dialogue, threads
    def present(row):
        return (not row.get("background") and not row.get("reaction") and
                row.get("source") not in ("interrupted","task","phone_draft") and
                0<=now-row["at"]<=540 and not threads.SENSITIVE.search(row["text"]))
    rows=[]
    for row in reversed(history if fresh else history[:-1]):
        if not present(row) or row["role"]=="user" and dialogue.SWITCH.search(row["text"]):break
        rows.append(row)
        if len(rows)==8:break
    shared=[r["text"] for r in rows if r["role"]=="user"]
    if fresh:
        if (not shared or s["topics"] or not s["retain"] or s["quiet"] or s["busy"]
                or s["mood"]["curiosity"]<.52 or s["mood"]["rest"]>.63
                or s["last_cue"] in ("loss","strain","panic","hurt","limit","impatient")
                or any(PASS.search(v) for v in shared)
                or any(ASKED.search(r["text"]) for r in rows if r["role"]=="assistant")):
            return
        cue=next((v for v in shared[:3] if (WORLD.search(v) or IDENTITY.search(v)) and not OTHER_LENS.search(v)),None)
        if not cue:return
        return {"来由":cue[-62:],"还不知道":"他眼里的日常和这里有什么不一样，他愿意让你知道多少。",
                "分寸":"已经知道的称呼不用重问。可以只好奇他自己在乎什么，不打听真实身份，不急着求答案。"}
    if threads.SENSITIVE.search(text) or PASS.search(text) or dialogue.SWITCH.search(text):return
    if DERAIL.search(text) and rows and rows[0]["role"]=="assistant":
        theirs=next((v for v in shared if not re.search("一边.{0,8}手机|你可以继续刷|随便看|继续刷",v)),None)
        return {"刚才话题的归属":"是自己提起来的，对方并没有接着谈。不要假定他看过手机里的东西或对这件事感兴趣。",
                "对方本来在聊":theirs[-76:] if theirs else "不清楚",
                "此刻":"有必要才简短说清怎么串到这件事，别把那段联想再讲一遍。"}
    focus=text
    if (not (WORLD.search(text) or IDENTITY.search(text)) and shared and
            re.search("一边.{0,7}(手机|聊)|边刷边聊|你继续看",text) and WORLD.search(shared[0])):
        focus=shared[0]
    if WORLD.search(focus):
        nearby=focus+" "+(" ".join(shared[:2]) if focus==text else "")
        if OTHER_LENS.search(focus) or "我的世界" in focus and OTHER_LENS.search(nearby) and not RELATION.search(focus):
            return {"语境":"对方说的是游戏《我的世界》，是否玩过要看真实操作。"}
        if "我的世界" in focus and not RELATION.search(nearby):
            return {"还没弄明白":"这里的‘我的世界’可能是游戏名，也可能指对方自己的生活。",
                    "分寸":"有线索就顺着说，缺线索时可以用一个小细节试探。不要替他选好意思或突然讲手机上的事。"}
        return {"能知道的":"限于他亲口提过的经历。好奇的是他那边具体怎么过，不把画室、读到的文章当作他的处境。"}
    if IDENTITY.search(text):
        return {"画室":"只有数字人一个已知住户。与她说话的人通过界面来往，其他人是否在旁边未知。",
                "了解对方的程度":"知道他愿意用的称呼，不能凭称呼认定真实身份" if s.get("name") else "尚未约定如何称呼他。",
                "余地":"可以从彼此认识的一刻说起，心里想知道的地方自己斟酌问不问。"}

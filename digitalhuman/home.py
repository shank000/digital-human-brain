"""DigitalHuman's room. Only observed effects become episodes. Units and time are simulated."""
import colorsys
import math
import random
import re
from datetime import datetime

from . import inquiry

# Anchors are feet in the painted room, as fractions of its width and height.
PLACES = {
    "desk": ("窗边书桌", .552,.577), "kitchen": ("茶水台",.758,.602),
    "window": ("落地窗边",.43,.549), "plant": ("绿植旁",.332,.578),
    "shelf": ("书架前",.247,.569), "sofa": ("单人沙发",.836,.747),
    "bed": ("小床",.13,.601), "rug": ("地毯上",.51,.842)
}
# title, station, interaction seconds following arrival
ACTIONS = {
    **inquiry.ACTIONS,
    "tea": ("泡一杯茶","kitchen",4.1), "fan": ("给热茶扇扇风","kitchen",3.6),
    "taste": ("试试茶温","kitchen",3.2), "plant": ("看看盆土","plant",2.9),
    "water": ("给绿植浇水","plant",4.1), "window": ("到窗边看看","window",4.4),
    "mix": ("调两种颜色","desk",4.7), "draw": ("画一张小画","desk",5.1),
    "read": ("翻翻书架","shelf",4.4), "listen": ("听一会儿雨声","sofa",6.1),
    "music": ("试一段旋律","rug",4.8), "write": ("写几行字","desk",5.1),
    "open": ("推开一条窗缝","window",2.8), "shut": ("合上窗户","window",2.6),
}
PAINTS={"杏黄":"#f4b74f","孔雀蓝":"#237a9c","胭脂":"#b4325f","月白":"#e4eddb","松绿":"#317a67"}
PAGES=["看窗外的画时，试着只留下最亮和最暗的两块。","留一点空白，像两句话中间的停顿。",
       "画雨的时候，先找水洼里颠倒的灯。","远处的景物试试少画几笔，让近处先被看见。"]
# The physics below is intentionally simple, time accelerated, no real sensor values.
def initial(now):
    return dict(place="desk",path=None,job=None,plan=None,episodes=[],skills={},works=[],requests=[],
                tea=None,ajar=False,soil=.33,soil_at=now,page=0,swatch="",colors=[],motif=[],
                next_move=now+random.randint(26,45),next_plan=now+random.randint(65,132),
                day="",plans=0,last_error="",pending="",paused_until=0,check_in=0)


def sensors(h,now):
    tea=h["tea"]
    temp=round(23+(tea["temp"]-23)*math.exp(-max(0,now-tea["at"])/155),1) if tea else None
    soil=round(max(0,h["soil"]-max(0,now-h["soil_at"])/86400*.58),3)
    return dict(degrees=temp,wet=soil,ajar=h.get("ajar",False))


def position(h,now):
    path=h["path"]
    if not path:
        return list(PLACES[h["place"]][1:])
    k=min(1,max(0,(now-path["start"])/path["duration"]))
    a,b=path["start_xy"],PLACES[path["to"]][1:]
    return [round(x+k*(y-x),4) for x,y in zip(a,b)]


def move(h,place,now):
    pos=position(h,now)
    dest=PLACES[place][1:]
    distance=math.hypot((pos[0]-dest[0])*1.78,pos[1]-dest[1])
    duration=round(max(.01,distance*2.5),3)
    h.update(place=place,path=dict(start_xy=pos,end_xy=list(dest),to=place,start=now,duration=duration))
    return duration


def location(h,now):
    dest=PLACES[h["place"]][0]
    return "正在走向"+dest if walking(h,now) else dest


def walking(h,now):
    path=h["path"]
    return bool(path and now<path["start"]+path["duration"])


def begin(h,op,now,origin="self"):
    label,place,duration=ACTIONS[op]
    arrive=now+move(h,place,now)
    finish=arrive+duration
    h["job"]=dict(op=op,origin=origin,label=label,start=now,until=finish)
    inquiry.start(h,h["job"],arrive,sensors(h,now))
    return h["job"]


def choose(h,now,rain,rng=random,*,aims=None,practice=None):
    """Desire depends on affordances and recency. A previous result changes later choices."""
    seen=sensors(h,now)
    temp=seen["degrees"]
    dry=seen["wet"]<.36
    weight={"window":1.7,"mix":1.9,"draw":2.4 if h["swatch"] else .53,"plant":1.2,"read":1.7,
            "listen":1.7 if rain else .35,"water":3.7 if dry else 0,"music":1.15,
            "open":0 if seen["ajar"] else .58,"shut":.72 if seen["ajar"] else 0,
            "write":1.4,"tea":1.55 if temp is None and now-h.get("last_tea",-86400)>2.5*3600 else 0,
            "taste":2.95 if temp and temp<58 else 0,"fan":3.1 if temp and temp>=58 else 0}
    weight.update(inquiry.weights(h,now))
    if test:=inquiry.next_test(h,now):
        weight[test]*=6.
    # A preference can bias a choice, never override a physical precondition.
    likes=inclinations(h)
    for op in weight:
        weight[op]*=1+min(2.0,likes.get(op,0))
        weight[op]*=(practice or {}).get(op,1.)
    # A mixed motive biases several ordinary options at once. Multiplying
    # a zero weight keeps an impossible action impossible.
    if aims:
        for desire,ops in (("照料",("plant","water")),("创作",("music","mix","draw","write")),
                           ("探索",("read","mix","open","pendulum","longswing","sand","chime")),("独处",("listen","write","window")),
                           ("休息",("tea","taste","listen")),("玩闹",("music","mix"))):
            for op in ops:
                weight[op]*=1+aims.get(desire,0)
    for i,event in enumerate(h["episodes"][:4]):
        if event["op"] in weight:
            weight[event["op"]]*=(0,.12,.34,.65)[i]
    return rng.choices(list(weight),list(weight.values()))[0]


def inclinations(h):
    lately=[w for w in h["works"] if w.get("origin")=="plan"][:6]
    likes={}
    for i,w in enumerate(lately):
        op=w.get("revisit")
        if op in ACTIONS:
            likes[op]=likes.get(op,0)+.81**i
    return likes


def favorite(h):
    likes=inclinations(h)
    return ACTIONS[max(likes,key=likes.get)][0] if likes else ""


def describe(h,now):
    obs=sensors(h,now)
    return {"位置":location(h,now),"窗户":"留了一条缝" if obs["ajar"] else "合着","杯中茶温":obs["degrees"] if obs["degrees"] is not None else "没有茶",
            "盆土湿度":f"{round(100*obs['wet'])}%","最近颜色":h["colors"],"色值":h["swatch"],
            "桌边与窗边":inquiry.tell(h,now),"最近行动":[e["effect"] for e in h["episodes"][:4]],
            "最近想再做":favorite(h),"已经试过":list(h["skills"])[-5:]}


SWATCH=re.compile(r"#[0-9a-fA-F]{6}(?![a-fA-F0-9])")
PRECISE=re.compile(r"色号|色值|色码|颜色代码|十六进制|配色参数|原文|照着念|HEX|RGB|#[a-f0-9]{6}",re.I)
ABOUT_TASTE=re.compile(r"你(?:自己|这阵子|最近|平时|现在)?(?:最|比较|更|有什么)?(?:喜欢做什么|喜欢干什么|爱好|爱做什么|喜欢什么活动|还想再做什么)(?:呢|吗|呀|啊)?")
ABOUT_PLAN=re.compile(r"你[^我他她？]{0,8}(在忙什么|打算做什么|有什么打算|有啥打算|有什么计划|在做哪件事|有自己的计划|想做什么)")
ABOUT_WORK=re.compile(r"你(?:刚才|刚|最近|今天|刚刚|这两天|这几天|新|的|还|有|又|有什么|有没有|做的|上次|写的){0,4}(?:做了什么|作品|写的诗|画了什么|小画|新曲子|新作品|创作了什么)")


def color_name(code):
    for name,paint in PAINTS.items():
        if code.lower()==paint:
            return name
    r,g,b=(int(code[i:i+2],16)/255 for i in (1,3,5))
    hue,light,sat=colorsys.rgb_to_hls(r,g,b)
    if light<.08 or light>.94:
        return "近乎黑色" if light<.08 else "近乎白色"
    if sat<.09:
        return "浅灰色" if light>.6 else "深灰色" if light<.35 else "灰色"
    color=("红","橙","黄","黄绿","草绿","绿","青绿","青","蓝","靛蓝","紫","粉紫","玫红","红")[sum(
        hue*360>=k for k in (14,44,68,87,110,148,167,193,230,258,285,320,343))]
    return ("浅" if light>.72 else "深" if light<.3 else "灰" if sat<.32 else "")+color+"色"


def spoken(text):
    # Older room entries used literal drawing parameters. Keep the original in
    # the portfolio and project a conversational view only for casual speech.
    return SWATCH.sub(lambda m:color_name(m[0]),text)


def palette_changes(h,work):
    # Only successful mixes in the same drawing session, before the card was made.
    count=0
    for e in h["episodes"]:
        elapsed=work["at"]-e["at"]
        if elapsed<0 or (elapsed==0 and e["op"]=="draw"):
            continue
        if elapsed>900 or e["op"]=="draw":
            break
        if e["op"]=="mix" and e.get("ok"):
            count+=1
    return count


def colors(a,b):
    # Equal additive sRGB channel values on the digital sketchpad, not pigment physics.
    return "#"+"".join(f"{(int(PAINTS[a][i:i+2],16)+int(PAINTS[b][i:i+2],16))//2:02x}" for i in [1,3,5])


def apply(h,now,weather,light,rng=random):
    """Commit one action from the actual precondition, not from the proposed result."""
    action=h["job"]
    if not action or now<action["until"]:
        return None
    op=action["op"]
    old=sensors(h,now)
    temp,wet=old["degrees"],old["wet"]
    idea=""
    ok=True
    if op in inquiry.ACTIONS:
        effect,ok,idea=inquiry.execute(h,action,now)
    elif op=="tea":
        h["tea"]=dict(temp=78.,at=now)
        h["last_tea"]=now
        effect="我在茶水台泡了茶，刚倒进杯里是 78 度。"
    elif op in ("fan","taste"):
        if temp is None:
            effect="拿起杯子才发现是空的，还得先泡一杯。"
            ok=False
        elif op=="fan":
            h["tea"]=dict(temp=round(23+(temp-23)*.54,1),at=now)
            after=h["tea"]["temp"]
            effect=f"给茶扇了扇风，杯里的读数从 {temp} 变成了 {after} 度。"
            if temp-after>1:
                idea="扇风能让这里的热茶降温"
        elif temp>=58:
            effect=f"这杯茶还有 {temp} 度，我想等一会儿再喝。"
            ok=False
            idea="新泡的茶可以先放一会儿"
        else:
            effect=f"茶放到 {temp} 度，我才喝了。这杯喝完了。"
            h["tea"]=None
            idea="杯子空了得重新泡"
    elif op=="plant":
        effect=f"看了眼花盆，土壤湿度 {wet:.0%}。"+("有些干了。" if wet<.36 else "暂时不用浇。")
    elif op=="water":
        if wet>=.68:
            effect=f"盆土还很湿，读数 {wet:.0%}，我把水壶放回去了。"
            idea="这盆绿植不能连续浇水"
            ok=False
        else:
            h.update(soil=min(.95,wet+.46),soil_at=now)
            effect=f"浇过水，盆土湿度从 {wet:.0%} 到了 {h['soil']:.0%}。"
            idea="浇水后盆土变湿"
    elif op=="mix":
        pair=rng.sample(list(PAINTS),2)
        # Prefer an unseen pair while there is one left.
        unknown=[(a,b) for a in PAINTS for b in PAINTS if a<b and a+"和"+b not in h["skills"]]
        a,b=sorted(rng.choice(unknown) if unknown else pair)
        idea=a+"和"+b
        h.update(colors=[a,b],swatch=colors(a,b))
        effect="我在数码画板把"+idea+"各取一半，得到 "+h["swatch"]+"。"
    elif op=="draw":
        color=h["swatch"] or PAINTS["孔雀蓝"]
        effect="画了一幅"+("雨里的桥" if weather else "雨停后的桥")+"，用的是"+color_name(color)+"。"
    elif op=="read":
        effect="从旧速写本上读到一句话。"+PAGES[h["page"]%len(PAGES)]
        h["page"]+=1
    elif op=="music":
        h["motif"]=[rng.choice([0,2,4,7,9,12]) for _ in range(7)]+[0]
        effect="我在地毯上试出一个八音小片段，最后回到开头的调上。"
    elif op=="write":
        effect="我把刚才的观察写进了自己的小本子。"
    elif op=="window":
        effect=("窗玻璃还挂着雨水。" if weather else "雨已经停了。")+"房间里的台灯"+{"bright":"亮着。","dim":"调暗了。","off":"关了。"}[light]
    elif op in ("open","shut"):
        opening=op=="open"
        if opening==old["ajar"]:
            ok=False
            effect="窗户原本就留着一条缝。" if opening else "窗户原本就合着。"
        else:
            h["ajar"]=opening
            effect="把窗户推开了一条缝。" if opening else "把窗户合上了。"
            if weather:
                effect+=("雨声比刚才清楚了些。" if opening else "雨声比刚才闷了些。")
                idea="画室的窗户开合会改变雨声的清晰度"
            else:
                effect+="这会儿没下雨，听不出雨声的变化。"
    elif op=="listen":
        effect="坐在沙发上听了一阵。"+("雨声穿过窗缝，听得清楚。" if old["ajar"] else "雨声隔着玻璃，有点闷。")
        if not weather:
            effect="坐在沙发上听了一阵，房间外已经没雨声了。"
    else:
        raise ValueError("没有这样的房间活动")
    row=dict(at=now,op=op,label=action["label"],position=h["place"],origin=action["origin"],ok=ok,
             before=old,after=sensors(h,now),effect=effect,lesson=idea)
    inquiry.revise(h,action,row)
    if row.get("test",{}).get("comparison"):
        row["effect"]+=row["test"]["comparison"]
    idea=row["lesson"]
    if idea:
        previous=h["skills"].get(idea,{}).get("count",0)
        h["skills"][idea]=dict(count=previous+1,at=now,observation=effect)
    h["episodes"]=[row]+h["episodes"][:31]
    h.update(job=None,next_move=now+rng.randint(42,117))
    return row


def public(h,now):
    plan=h["plan"]
    # The room view only needs the current activity and short, checkable evidence.
    return {**h,**sensors(h,now),"instruments":inquiry.instruments(h,now),"favorite":favorite(h),"location":location(h,now),"xy":position(h,now),
            "stations":{k:list(v) for k,v in PLACES.items()},"actions":{k:v[0] for k,v in ACTIONS.items()},
            "plan":{k:v for k,v in plan.items() if k!="findings"} if plan else None,
            "episodes":h["episodes"][:8]}

def create(h,now,kind,title,body,*,tune=None,source="自己动手",evidence=None,origin="plan"):
    """A new digital work is material, even if no one is present to hear the news."""
    work=dict(id=f"w{int(now*1000)}",at=now,kind=kind,title=title,body=body,origin=origin,
              color=h["swatch"] or PAINTS["孔雀蓝"],colors=[PAINTS[k] for k in h["colors"]],
              tune=tune or [],source=source,evidence=list(evidence or []))
    # Routine sketches should not evict her longer projects while the page is closed.
    keep={"plan":24,"request":10,"self":3}
    shelf=[]
    practice=set()
    for w in [work,*h["works"]]:
        group=w.get("origin","plan" if w.get("evidence") else "request")
        if group=="self":
            if w["kind"] in practice:
                continue
            practice.add(w["kind"])
        if keep[group]:
            shelf.append(w)
            keep[group]-=1
    h["works"]=shelf
    return work


def keepsake(h,event):
    op=event["op"]
    if op not in ("write","music","draw"):
        return None
    kind,title={"write":("随笔","窗边小记"),"music":("旋律","八个音符"),"draw":("明信片","窗前那座桥")}[op]
    prev=next((e for e in h["episodes"][1:] if e["op"]!="write"),None)
    body=event["effect"] if op!="write" else prev["effect"] if prev else "把今天留给纸上的一点空白。"
    return create(h,event["at"],kind,title,body,tune=h["motif"] if op=="music" else [],origin=event["origin"])


def answer(h,text,now):
    if ABOUT_TASTE.fullmatch(text):
        thing=favorite(h)
        return "最近我挺想再"+thing+"。" if thing else "我喜欢画画，也喜欢听雨。最近还没想好最想做什么。"
    if re.fullmatch(r"(?:数字人[，,]?)?你(?:现在|这会儿|人|现在人|这会|此刻)?(?:在房间的?|在屋里的?|在)(?:哪儿|哪|哪里|什么地方|哪个位置)(?:呢|呀|啊)?",text):
        spot=location(h,now)
        if h["job"]:
            return ("我"+spot if walking(h,now) else "我在"+spot)+"，正想"+h["job"]["label"]+"。"
        return ("我"+spot if walking(h,now) else "我在"+spot)+"。"
    if ABOUT_PLAN.search(text):
        return h["plan"]["purpose"].rstrip("。")+"。" if h["plan"] else (
            "我正打算"+h["job"]["label"]+"。" if h["job"] else "还没决定呢。让我自己琢磨一会儿吧。")
    if h["works"] and re.search("色号|色值|色码|颜色代码|十六进制|HEX|RGB",text,re.I) and re.search("那幅|这幅|刚才画|你的画|用的|画里|作品|明信片|那张|这张",text):
        work=next((w for w in h["works"] if w["kind"]=="明信片" and w.get("color")),None)
        if work:
            return "《"+work["title"]+"》用的是 "+work["color"]+"。"
    if ABOUT_WORK.search(text):
        if re.search("做了什么|干了什么",text) and h["episodes"] and (
                not h["works"] or h["episodes"][0]["at"]>h["works"][0]["at"]):
            return spoken(h["episodes"][0]["effect"])
        if h["works"]:
            work=h["works"][0]
            body=work["body"][:128]
            if work["kind"]=="明信片":
                return body if PRECISE.search(text) else spoken(body)
            return "《"+work["title"]+"》。"+(body if PRECISE.search(text) else spoken(body))
        if h["episodes"]:
            return spoken(h["episodes"][0]["effect"])
        return "还没留下作品呢。"
    if re.fullmatch(r"(?:你那里|你的|你那边的|画室的|你房间的|房间的|你|你把)?窗(?:户|子)?(?:现在|是|还|开|关|合|着|了|上|没|没有|打开)+(?:呢|吗|呀|啊|没|没有|着|了)",text):
        return "我这儿窗户留着一条缝。" if h.get("ajar") else "我这儿的窗户合着。"
    if re.search("你.{0,8}(房间|屋里|自己动手|试出来).{0,6}(学到|发现|学会|试出)", text):
        row=next((e for e in h["episodes"] if e["lesson"]),None)
        if row:
            return row["effect"] if row["op"]=="mix" else "在我屋里，"+row["lesson"]+"。"+row["effect"]
        return "我还没亲手试出什么来。"
    if not re.search("我(?:家|手|的|这|刚)|现实|应该|泡茶水温",text) and re.search("茶.{0,5}(几度|多少度|凉了|凉没|烫不烫|能喝|温度|还烫|放凉)",text):
        t=sensors(h,now)["degrees"]
        return ("我这杯茶现在是 "+str(t)+" 度。"+("先放一会儿吧。" if t>=58 else "已经没那么热了。")) if t else "我的杯子现在是空的。"
    if re.search("(?:盆土|花盆|绿植|盆栽).{0,8}(?:浇过|湿|干|浇水|水分|浇了)",text) and re.search("吗|多少|怎样|怎么样|如何|需不需要|要不要|还用|多湿|干不干",text):
        soil=sensors(h,now)["wet"]
        return f"这盆土的湿度是 {soil:.0%}，"+("差不多该浇了。" if soil<.36 else "先不用浇水。")
    pair=sorted(k for k in PAINTS if k in text)
    if len(pair)==2 and re.search("调|配|混|颜色|色值",text):
        fact=h["skills"].get("和".join(pair))
        return fact["observation"] if fact else "这两种颜色我还没在自己的画板上试过。"
    return ""


def request(text):
    if re.search("别|不要|没让|拒绝|取消|刚|如果|假设|有没有|能不能不要|为什么|提醒|不是|昨天|已经|以前|想不想|了没",text):
        return ""
    lead=r"(?:数字人[，, ]*)?(?:请|可以|能不能|你自己|你也|要不你|你先|你|先|现在|去|自己|在房间里|到厨房|在你房间里|在你的房间里|到窗边)*"
    end=r"(?:给我看看|给我听|给我看|给自己|一下|试试|吧|好不好|好吗|可以吗|怎么样|呀|啊|啦|吗)*"
    patterns={
        "self":r"做(?:一点|点|一些|一件)?(?:你|自己|你自己)?想做的事(?:情)?|随便做点什么|自己决定做什么|安排一下自己的生活|给自己定个计划|随心做点什么|自由活动",
        "pendulum":r"(?:数|数数|试试|看看|测|测测|拨一下|拨动)(?:一下|三十次|三十下|小|那个|一下那个)*(?:短摆|钟摆|摆锤|摆长|单摆|短线|短绳|小铜坠)(?:摆动|的?|摆)?(?:三十个来回|三十次|三十下|摆动|往返)?",
        "longswing":r"(?:数|数数|试试|看看|测|测测|拨一下|拨动|换)(?:一?下|三十次|三十下|那个|成|用)*(?:长摆|长线|长绳)(?:的|摆)?(?:三十个来回|三十次|三十下|摆动|往返)?|(?:把)?(?:摆线|绳子|线)放长(?:一点)?(?:再试试)?",
        "sand":r"(?:把)?(?:那个|小)?沙漏(?:翻过来|翻一下|倒过来|翻个面)|(?:翻|翻转|转一下|翻一下|倒一下)(?:那个|小)?沙漏",
        "chime":r"(?:听|听听|听一下|听一听)(?:那个|窗边的|窗边)?风铃(?:的声音|声)?",
        "tea":r"(?:给自己)?泡(?:一?杯|一?壶|点)?(?:热|绿|红)?茶",
        "fan":r"(?:给|帮)?(?:那杯|这杯|热)?茶扇(?:扇|一下)?风|给茶降降温",
        "taste":r"(?:尝尝|试试|喝|喝口|喝点|试)(?:那杯|这杯|一口)?茶(?:温)?|试试水温",
        "plant":r"看看(?:花盆|绿植|土|盆土|花)|检查盆土",
        "water":r"(?:给(?:花|绿植|盆栽|那盆花|植物))?浇(?:浇|点|一下)?(?:花|水)",
        "mix":r"调(?:调|两种|个|一下|一调)?颜?色|混色","window":r"走到窗边|到窗边去|站到窗前",
        "draw":r"画(?:张|一张|个|一幅|幅)?(?:小画|明信片|画|风景|窗外的桥)",
        "read":r"翻翻(?:书|书架|速写本)|看(?:看|会儿)?书","listen":r"坐在沙发上|听(?:会儿|听|一会儿)?雨(?:声)?",
        "open":r"(?:开(?:一?条)缝|(?:推|打)?开(?:一下)?窗(?:户|子)?|把窗(?:户|子)?(?:推|打)?开)(?:一条缝|条缝|一点)?",
        "shut":r"(?:关(?:上)?|合上)(?:一下)?窗(?:户|子)?|把窗(?:户|子)?(?:关上?|合上)",
        "music":r"弹(?:一?段|首|一首)(?:曲子|旋律|音乐|小曲)|试(?:试|一段)?旋律|编个小曲",
        "write":r"写几行字|记一笔|写篇随笔","browse":r"刷(?:刷|会|一会儿?|一下)?(?:你的|自己的)?手机|玩(?:会儿?|一会儿?)?手机",
    }
    for key,pattern in patterns.items():
        if re.fullmatch(lead+"(?:"+pattern+")"+end,text):
            return key
    return ""

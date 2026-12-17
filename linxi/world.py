"""A small, inspectable belief state, with source, visibility, time and causal effects."""
import math
import re

LABELS = {
    "motion": {"left":"画面左侧有动静","right":"画面右侧有动静","center":"画面中间有动静"},
    "marker": {"left":"关注卡在画面中位于我的左侧","right":"关注卡在画面中位于我的右侧",
               "center":"关注卡和我在画面中大致对齐","lost":"关注卡已离开视野"},
    "rain": {"on": "窗外开始下雨", "off": "雨停了"},
    "presence": {"here": "你回到房间", "away": "你暂时离开"},
    "light": {"dim": "台灯调暗了", "bright": "台灯亮了", "off": "台灯关了"},
    "busy": {"on": "你正在专注", "off": "你忙完了"},
    "quiet": {"on": "保持安静", "off": "可以继续聊天了"},
    "knock": {"door": "听到敲门声"}, "noise": {"loud": "声音突然变大", "calm": "周围安静下来"},
}
TARGETS = {"rain": "window", "knock": "door", "light": "lamp", "presence": "user",
           "scene": "object", "object": "object", "noise": "door", "busy": "desk", "quiet": "window"}
FOCUS = {"motion":"画面里的变化","marker":"关注卡","window": "窗外", "door": "门口", "lamp": "桌边的灯", "user": "你", "desk": "书桌", "object": "眼前的物件"}
COORDS = {"window": [1.3, 1.6, 1.7], "door": [-1.6, 1.5, .35], "lamp": [-1.2, .8, .75],
          "user": [0, 1.56, 1.65], "desk": [-.6, .74, .8], "object": [.28, .95, .91]}
TTL = {"motion":2.5,"marker":5, "scene": 45, "object": 90, "noise": 12, "knock": 10}
TRIGGERS = {("rain", "on"): "rain", ("presence", "here"): "return", ("busy", "off"): "free",
            ("knock", "door"): "knock"}


def stale(item, kind, now):
    return kind in TTL and not -3<=now - item["at"]<=TTL[kind]


def same_observation(item,event):
    """Image annotations may reorder or jitter between samples without a scene change."""
    if item.get("source") != event.source:
        return False
    old, new = item.get("value",""), event.value
    a, b = item.get("position"), list(event.position) if event.position else None
    if event.kind=="scene" and event.source=="camera":
        match = sorted(old.replace("，可能有","、").split("、"))==sorted(new.replace("，可能有","、").split("、"))
        return match and (a==b or bool(a and b and math.dist(a,b)<.11))
    return old==new and a==b


def change_label(old,label,event,now):
    """Only compare commensurable observations within their lifetimes."""
    if not old or stale(old,event.kind,now) or old["source"]!=event.source:
        return label
    if event.kind=="scene" and event.source=="camera":
        def parts(value):
            light, _, things=value.partition("，可能有")
            return light.split("，")[0],set(filter(None,things.split("、")))
        before,seen=parts(old["value"])
        after,current=parts(event.value)
        change=[]
        if before!=after:
            change.append("光线从"+before+"变成"+after)
        if current-seen:
            change.append("这次好像多看到"+"、".join(sorted(current-seen)[:3]))
        if seen-current:
            change.append("这次没看清之前的"+"、".join(sorted(seen-current)[:3]))
        return "，".join(change) or "画面中物件的位置好像有变化，不能推断谁动了它"
    if (event.kind=="object" and event.entity and old.get("visible") and old.get("position") and event.position
            and event.visible and old.get("value")==event.value and event.source in ("mr","room")):
        dx=event.position[0]-old["position"][0]
        if abs(dx)>.06:
            return event.value+("向右" if dx>0 else "向左")+"挪了一点"
    return label


def event_prompt(event,label):
    first = f"刚发生「{label}」，来源 {event.source}。"
    if event.kind in ("light","noise","knock","busy"):
        return first+"先给一个简短、现场感的口语反应，几个字就好。不要猜原因、身份或指挥对方。"
    if event.kind in ("object","scene"):
        return first+"若清楚且有新意，提一个眼前细节或你自己的小疑问。拿不准时用试探的语气，没把握就只看。"
    if event.kind=="presence":
        return first+"人刚回来。如果有真正在等着聊的事，可以多说一句。别猜对方做了什么。"
    return first+"只说此刻你真正注意到的一点变化，可以是半句话，也可以多一句自己的感受。不必每次都提问。"


def current(state, event, now):
    """Recheck the piece of evidence that motivated a spontaneous utterance."""
    item = (state.get("objects", {}).get(event.entity) if event.entity
            else state["world"].get(event.kind))
    return bool(item and not stale(item, event.kind, now) and item.get("visible", True)
                and same_observation(item,event))


def observe(state, event, now):
    """Reject stale/out-of-order inputs; weak detections remain hypotheses, not facts."""
    t = event.observed_at if event.observed_at is not None else now
    k, v = event.kind, event.value
    label = LABELS.get(k, {}).get(v, v)
    old = state["world"].get(k, {})
    tracks = state.setdefault("objects", {})
    if event.entity:
        old = tracks.get(event.entity, {})
    if t < old.get("at", 0) or t > now + 3 or now-t > TTL.get(k, 180):
        return "迟到或时钟异常的观察已忽略", False
    if event.confidence < .55:
        return "线索不足，暂不判断", False
    same = same_observation(old,event) and not stale(old,k,now)
    if not same:
        label=change_label(old,label,event,now)
    item = {"value": v, "at": t, "confidence": event.confidence,
            "source": event.source, "position": list(event.position) if event.position else None}
    if k=="marker":
        item["visible"]=v!="lost"
    if event.entity:
        item.update(entity=event.entity, visible=event.visible)
        same = same and old.get("visible") == event.visible
        if (old.get("position") and event.position and t > old["at"] and event.visible and old.get("visible")
                and old["source"]==event.source and old["value"]==v and not stale(old,k,now)
                and event.source in ("mr","room")):
            item["previous"] = old["position"]
            item["moved"] = round(math.dist(event.position, old["position"]), 3)
        if not event.visible:
            item["position"] = None
            label = "失去对" + v + "的跟踪"
        tracks[event.entity] = item
        if len(tracks) > 64:
            oldest = min(tracks, key=lambda key: tracks[key]["at"])
            del tracks[oldest]
    if k in ("scene","object"):
        state.pop("gaze_entity", None)
    if not event.entity or t>=state["world"].get(k,{}).get("at",0):
        state["world"][k] = item
    if k in ("quiet", "busy"):
        same = state[k] == (v == "on")
        state[k] = v == "on"
    if k == "presence":
        same = state[k] == v
        state[k] = v
    return label, not same or k == "knock"


def position(state, target, now):
    if target == "object":
        selected = state.get("objects", {}).get(state.get("gaze_entity"))
        if selected and selected.get("position") and selected["visible"] and not stale(selected,"object",now):
            return selected["position"]
        for k in sorted(("object", "scene"), key=lambda key: -state["world"].get(key, {}).get("at", 0)):
            item = state["world"].get(k)
            if item and item.get("position") and not stale(item, k, now):
                return item["position"]
    return COORDS[target]


def look(state, target, now):
    if target in ("marker","motion"):
        card=state["world"].get(target)
        if card and card.get("visible",True) and not stale(card,target,now):
            # The image offers bearing only. A visual acknowledgement is not a range measurement.
            return {"target":target,"yaw":{"left":-34,"center":0,"right":34}[card["value"]],
                    "pitch":-6,"duration":.46,"frame":"screen"}
        target="user"
    xyz = position(state, target, now)
    x, y, z = xyz
    yaw = math.degrees(math.atan2(x, z))
    pitch = math.degrees(math.atan2(y - 1.56, math.hypot(x,z)))
    return {"target": target, "xyz": xyz, "yaw": round(max(-65, min(65, yaw)), 1),
            "pitch": round(max(-34, min(34, pitch)), 1), "duration": .46}


def spatial_answer(state, text, now):
    """Ground position and relative motion in measured room coordinates, never in a photo ray."""
    if "关注卡" in text and re.search("哪|位置|距离|多远|米|左|右|看到|看见|看向|看看|看一眼|挪|移动",text):
        item=state["world"].get("marker")
        if not item or not item.get("visible") or stale(item,"marker",now):
            return "我现在没定位到关注卡，不能确认它在哪儿。","user"
        if re.search("多远|距离|米|几厘米|多少|更近|更远",text):
            return "我只知道关注卡在画面里的方向，量不出真实距离。","marker"
        if re.search("看向|看看|看一眼",text):
            return "","marker"
        return LABELS["marker"][item["value"]]+"。","marker"
    if not re.search("在哪|位置|移动|挪|离你|看向|看一眼|看看|望向|左边|右边|多远|哪边|看它", text):
        return None
    tracks = state.get("objects", {})
    named = [v for k,v in tracks.items() if k in text or v["value"] in text]
    if not named and "它" in text and state["world"].get("object",{}).get("entity"):
        named = [state["world"]["object"]]
    if not named:
        return None
    if len(named)>1 and not re.search("最近|更近|更远|最远", text):
        return "有好几个可能的目标，你指的是哪一个？", "user"
    visible = [e for e in named if e.get("visible") and e.get("position")
               and e["source"] in ("mr", "room") and not stale(e,"object",now)]
    if len(visible) != len(named):
        return "现在没有足够的定位信息，我不能确定它在哪儿。", "user"
    eye = (0,1.56,0)
    closest = min if "远" not in text else max
    item = closest(visible, key=lambda e: math.dist(eye, e["position"]))
    state["gaze_entity"] = item["entity"]
    name = item["value"]
    x, _, z = item["position"]
    side = "左" if x < -.14 else "右" if x > .14 else "正"
    direction = side + ("前方" if z >= 0 else "后方")
    if "移动" in text or "挪" in text:
        if "moved" not in item:
            return "我只知道它这一次的位置，没法比较。", "object"
        return f"两次定位之间，{name}挪了大约 {item['moved']:.2f} 米。", "object"
    if re.search("看向|看一眼|看看|望向|看它", text):
        if z <= 0:
            return "目标在我身后，我现在转不过去。", "user"
        return "", "object"
    relation = ("更近的是" if closest == min else "更远的是") if len(visible)>1 else ""
    return f"{relation}{name}在我{direction}，离我的视点大约 {math.dist(eye,item['position']):.1f} 米。", "object" if z>0 else "user"


def predict(state, action, value):
    """One-step counterfactuals. A planned change does not modify observed state."""
    if action == "lamp":
        if state["world"]["light"]["value"] == value:
            return {"feasible": False, "reason": "灯已经是这个亮度了"}
        return {"feasible": True, "effect": "light", "value": value,
                "reason": "虚拟台灯可调，等待渲染端回执"}
    if action == "look":
        return {"feasible": value in COORDS, "effect": "target", "value": value,
                "reason": "视线转向" + FOCUS.get(value, "未知目标")}
    if action == "speak":
        can = state["presence"] == "here" and not (state["busy"] or state["quiet"])
        return {"feasible": can, "reason": "可以开口" if can else "会打扰对方"}
    return {"feasible": False, "reason": "没有对应的执行器"}


def hypothetical(state,text):
    """Evaluate a voiced hypothetical against a shadow state. Never dispatch an action."""
    if not re.search("如果|假如|假设|要是|的话",text):
        return ""
    if re.search("提醒|打扰|找我|主动|到点|打断",text):
        shadow=state.copy()
        if re.search("开会|忙着|在忙|专注|工作中",text):
            shadow["busy"],reason=True,"在开会" if "开会" in text else "在忙"
        elif re.search("离开|出门|不在|走了",text):
            shadow["presence"],reason="away","不在"
        elif re.search("安静|静音|独处",text):
            shadow["quiet"],reason=True,"想安静一会儿"
        else:
            return ""
        if not predict(shadow,"speak","")["feasible"]:
            return f"要是你{reason}，我会先等着。到点的提醒会留到你方便的时候。"
    if "灯" in text and re.search("调暗|调亮|关掉|关灯",text):
        effect="dim" if "调暗" in text else "bright" if "调亮" in text else "off"
        result=predict(state,"lamp",effect)
        if not result["feasible"]:
            return "虚拟房间里的灯已经是这个亮度了。"
        return "虚拟房间里的台灯会"+{"dim":"变暗","bright":"变亮","off":"熄灭"}[effect]+"。现在灯光还保持原样。"
    return ""


# Local weather belongs to the imaginary room. An explicit sensor observation
# is authoritative. Changes affect the window and the day but do not take a turn.
SKY={"细雨":(.46,("雨歇","阵雨","雨歇")),
     "阵雨":(.98,("细雨","雨歇")),
     "雨歇":(0.,("云散","阴天","细雨")),
     "阴天":(0.,("细雨","阵雨","云散")),
     "云散":(0.,("阴天","细雨"))}


def set_sky(s,now,label=None):
    from random import Random
    rain=s["world"]["rain"]
    external=rain["source"]!="room"
    label=label or ("细雨" if rain["value"]=="on" else "雨歇")
    intensity=SKY[label][0]
    # A repeatable dwell for this transition, independent of the agent's RNG.
    delay=Random(int(now)).uniform(21,68)*60
    s["climate"]=dict(label=label,strength=intensity,at=now,
                      source="空间引擎" if external else "画室 · 模拟天气",
                      until=0 if external else now+delay)


def weather_step(s,now):
    from random import Random
    from .protocol import Observation
    rain=s["world"]["rain"]
    if "climate" not in s:
        set_sky(s,now)
        return ""
    current=s["climate"]
    if rain["source"]!="room" or not current["until"] or now<current["until"]:
        return ""
    new=Random(int(current["until"])).choice(SKY[current["label"]][1])
    value="on" if SKY[new][0] else "off"
    if value!=rain["value"]:
        _,changed=observe(s,Observation(kind="rain",source="room",value=value),now)
        if not changed:
            return ""
    set_sky(s,now,new)
    if value==rain["value"]:
        return "change"
    return "shower" if value=="on" else "clearing"



def visible(state,now,*,camera=True):
    """Compact, source-scoped evidence. An object spotted outside is not a room prop."""
    def valid(kind,item):
        return (item.get("visible",True) and item.get("confidence",0)>=.55 and
                (camera or item["source"]!="camera") and not stale(item,kind,now))
    latest={k:str(v["value"])[:110] for k,v in state["world"].items()
            if k in ("marker","motion","scene","object") and valid(k,v)}
    objects=sorted((v for v in state.get("objects",{}).values() if valid("object",v)),
                   key=lambda v:v["at"],reverse=True)
    result={"当前可见":latest}
    if latest or objects:
        result["来源"]={k:v["source"] for k,v in state["world"].items() if k in latest}
        result["范围"]="画面、上传图片和外部定位都不能增加小屋的物品。看不见不能证明不存在，无法据此判断谁在场或对方看到了什么。"
    if objects:
        result["各自的观察"]=[dict(物体=x["value"][:42],来源=x["source"],置信=round(x["confidence"],2),
            秒前=max(0,round(now-x["at"])),有空间定位=bool(x.get("position") and x["source"] in ("mr","room")))
            for x in objects[:8]]
    return result

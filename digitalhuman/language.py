"""High-precision Chinese speech acts. Ambiguous turns still go to the language model."""
from .timing import parse_task
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Fact:
    kind: str
    slot: str
    value: str


def clean(text):
    return text.strip(" \t\n。！？?!，、,：:「」“”\"'")


EVENT_NAMES = {"rain": "开始下雨", "return": "你回来", "knock": "有人敲门", "free": "你结束专注"}


def event_lesson(text):
    """Only explicit, repeatable conditions and a single supported local effect."""
    match = re.fullmatch(
        r"(?:(?:请)?记住[，,：: ]*)?(?:以后|今后|每次|每当)(?:遇到|每次|每当|如果|只要|当)?"
        r"((?:窗外|外面)?(?:开始)?下雨|我(?:回来|回家|到家)|有人敲门|我(?:忙完|结束专注))"
        r"(?:了|的时候|时|后)?[，, ]*(?:你就|就帮我|就请你)(.+)", clean(text))
    if not match or re.search(r"[?？]|会不会|能不能|可以吗", text):
        return None
    condition, action = map(clean, match.groups())
    key = ("rain" if "雨" in condition else "knock" if "敲门" in condition else
           "free" if re.search("忙完|专注", condition) else "return")
    effect = lamp_request(action) if "灯" in action and not re.search(
        r"现实|实际|家里|手机|微信|然后|顺便|并且|和|再|同时|接着|[，,、。]", action) else None
    return key, effect


def extract(text):
    if re.search(r"[?？]|(?:什么|吗|呢|是谁|好不好|你觉得|是不是|假如|假设|如果|要是|比如|举个例|为什么)", text):
        return []
    rule = re.search(r"(?:以后)?(?:如果|每当|当)?我说[「“]?(.{1,24}?)[」”]?(?:的时候|时)?[，, ]*你就(.{1,90})", text)
    if rule:
        cue, action = map(clean, rule.groups())
        if cue and action:
            return [Fact("约定", "cue:" + cue, action)]
    result = {}
    for segment in re.split(r"[，,。！!；;\n]", text):
        part = re.sub(r"^(?:请你|帮我|请|麻烦你)?(?:一定要|要)?(?:记住|记一下|记下|记着|记得)[：: ]*", "", segment.strip())
        part = re.sub(r"^(?:以后|现在|其实|对了|另外|改一下|更正一下|还是|请你|你可以|你就|请|我现在|那就)+", "", part)
        m = re.fullmatch(r"(?:我的名字是|名字改成|我叫|我的昵称是|你叫我|叫我|喊我|称呼我(?:为)?|改叫我|改口叫我)([\w·\- ]{1,18}?)(?:就好|好了|就行|吧|哦|呀|啦)?", part)
        if (m and clean(m[1]) not in {"你", "你了", "醒", "一下", "我"}
                and not re.match("你|她|他|大家|别人|你们|朋友|爸爸|妈妈|.{1,4}(?:出去|出门|帮忙|帮我|来做|给我)",m[1])):
            result["name"] = Fact("称呼", "name", clean(m[1]))
            continue
        pet = re.search(r"我(?:家)?(?:养了|养着|有)一只叫([\w·]{1,10}?)的.{0,3}?([猫狗])", part)
        if pet:
            slot = pet[2] + "的名字"
            result[slot] = Fact("档案", slot, pet[1])
            continue
        m = re.fullmatch(r"(?:我(?:的)?|我的小)?(家乡|生日|职业|家乡城市|家乡的名字|专业|故乡|工作|猫的名字|狗的名字|宠物的名字|猫|狗|爱好|梦想)(?:是|叫|在|改成)(.{1,55})", part)
        if m:
            slot=m[1]+"的名字" if m[1] in ("猫","狗") and "叫" in part else m[1]
            result[slot] = Fact("档案", slot, clean(m[2]))
            continue
        m = re.fullmatch(r"(?:我)?(?:不再|不|很|特别|更|最|比较|一直|也|还是|有点|挺|最近|超|真的|非常|很是)*(喜欢|爱喝|爱吃|爱听|偏爱|讨厌|害怕|不吃|不喝|过敏)(.{1,70})", part)
        if m and not re.search(r"(?:喜欢你|喜欢我|不喜欢说|喜欢什么|帮我|不要记|加上|我忘)", part):
            if m[1]=="害怕" and re.search("明天|后天|失败|万一|会|可能|怎么办|今天|这次",m[2]):
                continue
            value = clean(m[2].rstrip("啊呀啦呢了"))
            if not value:
                continue
            category = re.match(r"(?:的)?(颜色|饮料|季节|音乐|歌手|电影|食物|花|城市|运动)(?:是|叫)(.+)", value)
            if category:
                value, slot = clean(category[2]), "fav:" + category[1]
            else:
                slot = "pref:" + re.sub(r"^(喝|吃|听|看)", "", value)
            polarity = "不喜欢" if re.search(r"(?:不再?喜欢|讨厌|不再?爱)", part) else m[1]
            if category:
                polarity += "的" + category[1] + "是"
            result[slot] = Fact("喜好", slot, polarity + value)
    if not result:
        note = re.match(r"^(?:请你|请|帮我|数字人[，, ]?)?(?:一定要)?(?:记住|记下|记着|记一下)[：:,， ]*(.{1,160})$", text)
        if note and clean(note[1]):
            value = clean(note[1])
            if "提醒我" not in value:
                result["note"] = Fact("记事", "note:" + value, value)
    return [f for f in result.values() if f.value][:5]


def describe(fact):
    slot, value = fact["slot"], fact["value"]
    if slot == "name":
        return "称呼你为" + value
    if slot.startswith("cue:"):
        return f"你说「{slot[4:]}」时，约好{value}"
    if slot.startswith("event:"):
        return f"{EVENT_NAMES[slot[6:]]}时，约好{value}"
    if slot.startswith("idiom:"):
        return f"对方自己说过，平时说「{slot[6:]}」常指「{value}」。这次不一定一样。"
    if slot.startswith("definition:"):
        return f"按你的解释，「{slot[11:]}」是指{value}"
    if slot.startswith("life:"):
        return f"关于{slot[5:]}，你当时说过「{value}」"
    if fact["kind"] == "档案":
        return f"你的{slot}是{value}"
    if fact["kind"] == "喜好":
        return "你" + value
    return value


# A desire for company carries a subject of its own. Only an affirmative
# invitation can resume an existing quiet period. It never consumes a turn.
INVITE=re.compile(r"(?:^|[，,。！？!？；;、\s])(?:数字人[，, ]*)?(?:我(?:现在|还是|有点|好|真|就|只)?想(?:和你|跟你|找你)聊|(?:你|请你?|能不能|可以|要不|麻烦你|来|快|现在|再|就|还是|也)*(?:陪我聊|跟我聊|继续聊|咱们聊|咱俩聊|我们聊))")


def invitation(text):
    return bool(INVITE.search(text) and not re.search(r"比如|假如|要是|假设|如果|[他她你]说|[“「]|别聊|别说|不想聊|不要聊",text))


def direct_mode(text):
    if re.search(r"比如|要是|假设|假如|如果|曾经|昨天|怎么办|给我.{0,6}(?:建议|办法)|帮我想|你觉得|的时候会|不要进入", text):
        return None
    if re.search(r"别再?打扰|安静一会|先别说话|别说话|安静点|我想静静|开启安静|让我静静|想一个人待|先不要说话|(?:^|[，。！, ]+)(?:我(?:今天|现在|暂时)?|(?:今天|现在|暂时)我)不想(?:说话|聊天)(?:[了啦啊呀]|$|[，,。！ ])|我想(?:一个人)?静一静|先安静", text):
        return "quiet", "on"
    if re.search(r"(?:^|[，,。！!；;、\s])(?:数字人[，, ]*)?(?:那|现在|已经|你|请|又)*(?:可以说话了?|不用安静|解除安静|退出安静|可以聊了)(?:模式)?(?:了|啦|吧|啊|哈)*(?:$|[，,。!！\s])",text):
        return "quiet", "off"
    if re.search(r"我(?:还|现在|暂时)?(?:没|没有)(?:忙完|开完会|结束专注|空下来)|我还(?:在忙|在开会|没空)",text):
        return "busy","on"
    if re.search(r"等我忙完|等我开完会|忙完再|没忙完|没开完会|没结束专注|有空了再",text):
        return None
    if re.search(r"我(?:要|正在|现在要|现在在|在|先|得|去)(?:开会|工作|专注|忙一会)(?:了|中|一下|儿|[，。！, ]|$)|我(?:现在)?(?:有点忙|很忙|正忙|要忙|在忙)|开启专注", text):
        return "busy", "on"
    if re.search(r"(?:^|[，,。！!；;、\s])(?:我|现在|这会儿?|刚刚?|已经|可算|终于|总算)*(?:忙完|开完会|结束专注|退出专注|有空了)(?:模式)?(?:了|啦|咯|啊|呀|呢|哦)*(?:$|[，,。!！\s]|但|可是|好累|累死)",text):
        return "busy", "off"
    if re.search(r"我(先|得|要)?(走了|得走|离开一下|出门了)|我不在了|等会儿见", text):
        return "presence", "away"
    if re.search(r"我回来[了啦咯]|我到家了|我回来了|我来了", text):
        return "presence", "here"
    return None


def lamp_request(text):
    if re.search("不要|别|不用|不想|不许|假如|假设|如果|要是|已经|谁|为什么|什么时候|了吗|能不能不|不关", text):
        return None
    if re.search("调暗|灯光暗一|灯暗一|暗一点|太亮了|灯光柔", text):
        return "dim"
    if re.search(r"关(?:掉|一下|了)?(?:这盏|台|虚拟|房间的)?灯|把(?:台|这盏)?灯关|熄灯", text):
        return "off"
    if re.search(r"开(?:一下|下|个|盏)?(?:台|虚拟)?灯|打开(?:台|这盏)?灯|把(?:台|这盏)?灯打开|调亮|亮一点", text):
        return "bright"
    return None


RECALL_ADDRESSEE=re.compile(r"(?:^|[，。,！!?？、\s])(?:那|所以|数字人|林夕|诶|哎|喂|请问)*(?:你(?:现在|到底|还|也|可|能|会|是不是)*)?(?:还?记得|记不记得|想不想得起)")


def personal_question(text):
    """Only a request addressed to DigitalHuman may take the extractive recall route."""
    # In a story someone else can remember or forget the narrator, even in a
    # question or a quote. Keep that speaker and the next part of the story.
    addressed=RECALL_ADDRESSEE.search(text)
    if not addressed and re.search(
        r"记得我|[“「『].{0,38}(?:我是谁|我叫(?:什么|啥))|"
        r"我(?:们)?(?:也|都|还|已经|居然|竟然)?(?:不知道|不清楚|没听清|没看清|不明白|没弄懂|不想说|没想到|没告诉|没想好|没想清楚|还在想|在犹豫).{0,24}(?:谁|什么|哪|怎么)",text):
        return False
    if (re.search(r"说回|聊回|上次提到|我跟你说过|咱们聊过",text) and
            re.search(r"(?:什么|哪|谁|怎么|多少).{0,10}(?:来着|记得)",text)):
        return True
    if not re.search(r"[?？]|吗|哪|什么|怎么|几(?:点|时|号|岁|月|分)|是否|谁|啥|有没有|记不记得|想不想得起|多少|多大|多久|来着|还记得不",text):
        return False
    if re.search(r"建议|你觉得|应该|怎么办|能不能|如果|你会|帮我|愿意|你知道我(?:住|在)|什么心情|你现在|天气|镜头", text):
        return False
    if re.search(r"(?:我|我们).{0,40}(?:来着|还记得吗|记不记得|还记得不)|(?:你还记得|想起来了吗|说到哪了).{0,22}(?:吗|哪|什么|谁|多久|几号|怎么)",text):
        return True
    if re.search(r"我.{0,18}(?:一般|平时|通常|从前|的时候|以前|曾经|的.{1,6}叫).{0,12}(?:什么|哪|谁|几岁|多少|几点|怎么)",text):
        return True
    if re.search(r"(?:我(?:家|爸|妈|哥|弟|姐|妹|老家|平时|通常|前阵子|想学|上个月|刚学|替|小时候|最近)|家里|那次|童年|我的).{0,25}(?:叫什么|什么|怎么|为什么|哪|谁|几岁|多大|多少|几月|几号|是否|有效期|结果)", text):
        return True
    if re.search(r"我(?:之前|上次|上回|刚才|的)?[^。！？，,!?]{0,12}(?:结果怎么样|发生了什么|考得如何|通过了吗|说过什么|还记得吗)",text):
        return True
    return bool(addressed and "我" in text or
                re.search(r"我叫(什么|啥)|我是谁|我的(名字|昵称|生日|家乡|职业|专业)|我(最|更|以前)?喜欢(吃|喝|的|听|看)?(什么|啥|哪)|我(家|养)的(猫|狗|宠物).{0,5}(什么|叫啥)",text) or
                re.search(r"(?:上次我|我上次|我之前|我昨天|昨天我|上回我)[^。！？，,!?]{0,36}(?:何时|什么|多少|怎么|哪|谁|几点|几岁|多久|几号|是否|了吗|有没有|啥)",text))


KIN = ("爸爸|父亲|老爸", "妈妈|母亲|老妈", "哥哥", "姐姐", "妹妹", "弟弟",
       "爷爷|祖父", "奶奶|祖母", "猫", "狗|犬")


def supports_detail(question, passage):
    """Reject mismatched people, requested fields and future plans used as outcomes."""
    for subject in KIN:
        if re.search(subject,question) and not re.search(subject,passage):
            return False
    for field, required in (
        ("几岁|年纪|年龄|多大了", r"岁|个月大|出生|生于|年龄|年纪"),
        ("有效期|到期|过期", r"有效期|到期|过期|期限"),
        ("号码|座位号|手机号|电话多少", r"\d{2}|号码|电话|座位"),
        ("生日", "生日|出生|生于"),
        ("名字|叫什么|叫啥", "名|叫|称呼"),
        ("吃什么|爱吃啥|食物", "吃|饭|食物|粮|喂"),
        ("喝什么|饮料", "喝|饮|茶|咖啡|水|奶"),
    ):
        if re.search(field,question) and not re.search(required,passage):
            return False
    if (re.search("结果|通过了吗|考得如何",question) and
            re.search("准备|打算|计划|明天|后天|下周",passage) and
            not re.search("过了|通过|结果|没过|落榜|成功|失败|录取",passage)):
        return False
    return True


def fact_answer(text, memories):
    if re.search("宠物|猫|狗", text) and re.search("名字|叫什么|叫啥", text):
        pets = [m for m in memories if m["slot"] in ("猫的名字", "狗的名字", "宠物的名字", "猫", "狗")
                and ("宠物" in text or m["slot"][0] in text)]
        if pets:
            return "记得呀，" + "，".join(describe(p) for p in pets[:3]) + "。"
    if re.search("我叫|我的名字|我的昵称|我是谁", text) and not re.search("猫|狗|宠物", text):
        name = next((m["value"] for m in memories if m["slot"] == "name"), "")
        return f"我记得，你让我叫你{name}。" if name else "我还不知道该怎么称呼你。你想让我怎么叫你？"
    if re.search("|".join(KIN)+"|宠物", text):
        return ""
    for m in memories:
        if m["kind"] == "档案" and m["slot"] in text:
            return "你说过，" + describe(m) + "。"
    if "喜欢" in text:
        prefs = [m for m in memories if m["kind"] == "喜好" and not m["value"].startswith(("不", "讨厌", "害怕"))]
        action=re.search(r"喜欢(吃|喝|听|看)",text)
        if action:
            aliases={"吃":"吃|食物","喝":"喝|饮料|茶|咖啡|果汁|白水|牛奶|汽水|可乐","听":"听|音乐|歌手","看":"看|电影"}
            prefs=[m for m in prefs if re.search(aliases[action[1]],m["value"])]
        category = re.search("颜色|饮料|季节|音乐|歌手|电影|食物|花|城市|运动", text)
        if category:
            prefs = [m for m in prefs if category[0] in m["value"]]
        if prefs:
            return "你跟我说过，" + "，".join(map(describe, prefs[:3])) + "。"
    return ""

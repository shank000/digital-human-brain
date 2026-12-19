"""Short-lived social pressure. A repeated signal can change DigitalHuman's willingness
to keep guessing. This is her reaction, not a judgement of the sender's intent."""
from difflib import SequenceMatcher
import math
import unicodedata
import re

MARKS=re.compile(r"(?=[\s?？!！⁉❓❔❗‼]*[?？⁉❓❔])[\s?？!！⁉❓❔❗‼]+")
CALL=re.compile(r"(?:数字人[，, ]*)?(?:在吗|在不在|人呢|喂+|还在吗|在嘛|在不在啊|在么|你在吗|在不|你人呢|理我|数字人)[呢呀啊嘛吗喂?？!！。… ]*")
RUSH=re.compile(r"(?:你)?(?:快点|快说|快回|快回答|说话|回我|回答我|怎么还没回|怎么不说话)[啊呀呢吧吗!！?？。… ]*")
REPAIR=re.compile("对不起|抱歉|不好意思|别生气|别气了|没听清|没听懂|没看懂|不明白|没明白|没懂|没看见|没收到|没声音|听不见|没听见|没听到|没显示|卡了|卡住|网络|网卡|手滑|误触|不小心|没注意|逗你|开玩笑|闹着玩|不是催|不是故意|只是好奇")
PERMISSION=re.compile(r"(?:请|帮我|麻烦|能不能|可以|再|^)重复(?:一下|一遍|那句|你刚才的|这句)?|复述|再(?:说|讲|念)(?:一遍|一次|一下|给我听)|照着|原话|原样|没听清|没听见|没看到|听不清")
LABEL={"marks":"问号","call":"叫我","rush":"催我回应","echo":"重复刚才那句话","worry":"又谈到同一件难受的事","fond":"反复示好"}


def signal(text):
    if MARKS.fullmatch(text):
        return "marks"
    if CALL.fullmatch(text):
        return "call"
    if RUSH.fullmatch(text):
        return "rush"
    return ""


def recent(s,now):
    item=s.get("exchange")
    return item if item and 0<=now-item["at"]<95 else None


def key(text):
    return re.sub(r"[\W_]+","",unicodedata.normalize("NFKC",text).casefold())


# Repeated commands must still reach their actual handlers. A correction, an
# explicit request for repetition or an ASR repair is not pressure to respond.
PROTECTED=re.compile(r"提醒|叫我记得|记住|忘记|忘掉|安静|先别|别说了|停一下|不要说|别再|别问|不要问|下次|约定|别追问|不想聊|不想说|不用回|还没说完|你继续|接着说|继续说|别打断|手记|你刚才说|手机|帮我|读给我|重复一遍|回复一遍|再来一遍|重新说|换个说法|再解释|解释一下|开灯|关灯|灯光|台灯|看看窗外|救命|求救|想死|自杀|活不下去|出事了")
PAUSE=re.compile(r"(?:先)?(?:等等|等一下|停|停一下|停下|别说了|打住|暂停)")
STOPS=re.compile(r"继续|接着|算了|先不|就这样|不了|晚安|好|行|嗯+|哦+|对|是|不|好啊|没事了|谢谢|没空|回来啦|我回来了|我在忙")


def echoed(text,history,now,cue):
    """Count delivered turns, including ones she interrupted. Never persist the comparison text."""
    prior=next((r for r in reversed(history) if r["role"]=="user"),None)
    if not prior or not 0<=now-prior["at"]<95 or prior["source"] not in ("text","speech"):
        return ""
    if any(r.get("source")=="interrupted" and r["at"]>=prior["at"] for r in history[history.index(prior)+1:]):
        return ""
    normal=key(text)
    if not normal or PAUSE.fullmatch(normal) or STOPS.fullmatch(normal) or PERMISSION.search(text) or REPAIR.search(text) or PROTECTED.search(text):
        return ""
    if normal!=key(prior["text"]):
        # Whitespace, emoji and trailing modal particles are not a new proposition.
        stem=lambda k:re.sub(r"[啊呀呢嘛啦吧哦哈呐哇]+$","",k)
        if len(stem(normal))<2 or stem(normal)!=stem(key(prior["text"])):
            return ""
    return "worry" if cue in ("strain","loss") else "fond" if cue=="praise" else "echo"


def register(s,now,kind):
    """Each message has one impact. A single '???' isn't three turns."""
    old=recent(s,now)
    repeated=kind in ("echo","worry","fond")
    if old and (repeated or old["kind"] in ("echo","worry","fond")) and old["kind"]!=kind:
        old=None
    elapsed=now-old["at"] if old else 0
    residual=old["load"]*math.exp(-elapsed/49) if old else 0
    count=old["count"]+1 if old and (repeated or residual>.44) else 2 if repeated else 1
    load=min(3.6,residual+1+(.11 if kind=="rush" else 0))
    tolerance=.30*(s["mood"]["trust"]-.35)-.30*(s["mood"]["rest"]-.23)
    level=1 if count==1 or load<1.48+tolerance else 2 if load<2.36+tolerance else 3
    if kind in ("worry","fond"):
        level=1
    item=dict(at=now,kind=kind,count=count,load=load,level=level)
    s["exchange"]=item
    return item


def brief(item):
    """Share one perceived event and the felt pressure, not a scripted stance."""
    kind=item["kind"]
    return {"刚收到":"只有标点，没有文字" if kind=="marks" else LABEL[kind],
            "这阵子的感受":("似曾相识","重复开始让我有点累","耐心在消耗")[item["level"]-1]
                            if item["count"]>1 else "还没弄明白",
            "把握":("这也可能表示意外、疑惑或玩笑。自己真实的反应就好。" if kind=="marks" else
                    "对方的原意还不能确定。也可能是我先前理解偏了。")}


# Catch conversational stage directions that can leak from older turns. Leave
# literal uses (catching a ball, taking a call, talking about the verb) alone.
META=re.compile(r"(?:接不接|接不住|接得住|接没接住|(?:不知道|没想好|不清楚)(?:该|要)?从哪(?:儿|里)?接|(?:我|你|这句|没)(?:刚才|也|好像|都)?接(?:没接|得有点|得太|对|得慢|到你的意思)|(?:没接|接不)上(?:话|你)|怎么接(?:这|你|话|下去|[，。！？…]|$)|再?接(?:你|这|那).{0,5}(?:句|话|问号|情绪)|接(?:住|一下)(?:你|这|那|了).{0,5}(?:句|话|情绪|问号)|(?:把|没|得|能|来|没能|想|会|怎么|刚才|好像).{0,6}接住了?[，。！？…]|这[句话]我?.{0,4}接不了|接话|(?:让我|要我|等我|我得|我该|我能|我要|我来|我想|不知道|想听我)(?:怎么|往下|往哪|能不能)?接(?:哪|什么|着说什么|着聊什么|后面|一句|下去|这个|你的|你这|[！？?。…]|$)|接(?:哪一块|哪个话|哪一句|哪句话)|这个问题问得好|你(?:是)?想问(?:这个|什么|哪个|哪句).{0,12}还是|(?:不知道|不晓得|不知|想不出|没想好)(?:该|要|怎么)?(?:回|答|应付)(?:你|什么|这句)|你还有什么想问|你想问的是|感谢你的提问|还有什么(?:问题|可以帮)|(?:回答|解答)你(?:刚才)?的(?:问题|疑问)|你(?:还)?想让我怎么(?:回复|回答|回应)|(?:我|咱们).{0,6}(?:回复|回应|回答)你(?:这|的|刚才这)句话)")


COMPLIMENT=re.compile(r"(?:哈哈+|哎呀|[，, …])*+(?:数字人[，, ]*)?(?:你(?:这人|这样|刚才|今天|怎么|长得|长的|笑起来|唱得|说话)?|数字人)"
                      r"(?:也太|也忒|好|挺|太|有点儿?|特别|真是|真的|真|很|这么|那么|超|蛮|怪|可真){0,3}"
                      r"(?:可爱|招人喜欢|讨人喜欢|好看|漂亮|美|美了|美丽|好听|温柔|贴心|有意思|有趣|好玩|机灵|聪明|有才|厉害)"
                      r"(?:了|的|吧|呀|啊|呢|啦|哎|哈哈+|[。!！~～，, …]){0,9}")

# A teasing description can be clarified by a compliment. Keep actual
# disagreements and unrelated unfinished plans in the active context.
TEASING=re.compile(r"(?:哈哈+|[，, …])*(?:你|数字人)(?:今天|刚才|这样|这人|怎么|也|还|真|有点儿?|蛮|太|怪|挺|这么|那么|好){0,5}"
                   r"(?:好笑|逗|搞笑|有意思|有趣|好玩)(?:的|了|吧|啊|呀|呢|哈哈+|[。！？!?~～，, …]){0,9}")


# In conversation the object is often omitted. Match the end of the verb
# phrase, keeping ordinary words like 接着、接到 and explicit objects intact.
BARE_CATCH=re.compile(r"(?:不(?:太|大)?会|没法|不敢|不知道(?:该|要)?(?:怎么|咋)|不知(?:道)?(?:如何|咋)|不好意思|没能|不太好)接"
                      r"|接(?:不上|不下去|不来|不了|得上吗)|(?:我|你|一个字|半个字|一句话)(?:也|都|倒|竟|真|可|才|就|先|干脆|暂时){0,3}(?:没|不)接")
OBJECT=re.compile(r"接送|接人|接机|接站|接孩子|接你|来接|去接|车站|机场|放学|连线|电线|电路|插头|接口|水管|线头|接龙|对联|下一句诗|订单|工作单|来电|打来|打给|视频通话|铃声")


def bare_catch(own,text):
    for m in BARE_CATCH.finditer(own):
        if not re.match(r"(?:了|上|下去)?[啊呀啦咯嘛呢哦吧诶了]*[ \t]*(?:[，。！？!?；;…—~～]|$)",own[m.end():]):
            continue
        if re.search(r"你这(?:么|一)夸|夸得我|你这么一说",own) or COMPLIMENT.fullmatch(text):
            return True
        if not (LITERAL.search(text+own) or OBJECT.search(text+own)):
            return True
    return False


def backstage(line,text=""):
    line=own_voice(line,text)
    if (re.search(r"(?:往下|接着|顺着|跟着|怎么|怎么往下|该往哪|没法往下)接(?=[了啊呀嘛]*[。！？，…]|$)",line)
            and not (LITERAL.search(text+line) or OBJECT.search(text+line))):
        return True
    if (re.search(r"(?<![衔连对直承拼焊嫁间转交])接得(?:倒|倒是|真|可|也|还|挺|蛮|很|太|这么|那么){0,3}(?:快|巧|顺|自然|漂亮|妙|好|稳|及时)",line)
            and not (LITERAL.search(text+line) or OBJECT.search(text+line))):
        return True
    if bare_catch(line,text) or (re.search(r"(?:好|难|不好|容易|没法|没那么好)接(?:多了|一点|得多|了|啊|呀|呢|嘛)?[！。，…？]",line)
            and re.search("说|这话|那句|夸|随你|口误|听错|叫法|话题|回答",text+line)
            and not (LITERAL.search(text+line) or OBJECT.search(text+line))):
        return True
    if (re.search(r"(?:该|怎么|能|让(?:我|人)|要|够|不知.{0,4})接(?:这句|你这|哪(?:一|个|句)|什么话)",line)
            and not (LITERAL.search(text+line) or OBJECT.search(text+line))):
        return True
    if re.search(r"(?:不知道|没想好|不知)(?:该|要)?(?:怎么|咋|如何)(?:回|应|回答|回应|回复)(?:你|这句|这话)?[了啊呀嘛]?(?=[，。！？…]|$)",line) and not re.search(
            r"消息|邮件|微信|短信|拒绝|通知|同事|老板|私信|家里|回家|回去|路线|地铁|车站|表格|面试",text+line):
        return True
    if not META.search(line) and not re.search(
            r"(?:一|半)句(?:话)?(?:也|都)?不接(?=[，。！？…]|$)|这句.{0,9}我(?:可|才|真|偏)?不接[呀啊哦啦了]?(?=[，。！？…]|$)",line):
        return False
    return not re.search(r"接球|投球|传球|(?:抛|扔).{0,6}(?:球|杯|枕头|物|包|钥匙|玩具)|(?:球|杯|枕头|物|包|钥匙|玩具).{0,4}(?:抛|扔)|棒球|篮球|排球|羽毛球|掉下|接住.{0,5}(?:物|球|杯|猫|手)|电话|接话这个词|[「“]接|接不接是什么意思|逐字|照读",text+line)


# These are reasons to reconsider the wording of an utterance, never substitutions.
# Inspect only the speaker's own prose. A quoted expression or a title can itself
# be the subject of a conversation.
VERBATIM=re.compile(r"逐字|照读|照着[念读说]|原样|一字不(?:差|改)|原封不动|(?:照|念|读|说|复述)(?:我的|你的)?原[话句文]|"
                    r"原[话句文](?:再|重新)?[念读说]|(?:复述|重复)(?:这句|一遍|一下|你刚才)|造句|翻译|台词练习|"
                    r"(?:这个词|这种句式|这个说法|这句话)(?:是?什么意[思义]|怎么用)")
CITED=re.compile(r"《[^》\n]{1,100}》|“[^”\n]{1,120}”|「[^」\n]{1,120}」|『[^』\n]{1,120}』|\"[^\"\n]{1,120}\"")
LITERAL=re.compile(r"抛[给出过向]|扔[给出过向]|砸|掉下|摔|滑落|落下|坠下|飞来|飞过来|跳下来|伸手|双手|球|钥匙|杯子|电话|接力|接单|接客|扑过来")
CATCH=re.compile(r"接(?:得|不)?住(?:了|过)?(?:你|我|他|她|这|那|每|所有|对方|彼此|自己|[的了啊呀吗嘛么呢吧，。！？…]|$)|"
                 r"(?:接(?:得|不)?住|兜住|托住)[^，。！？]{0,9}(?:感受|委屈|情绪|心情|心事|脆弱|难过|疲惫|话茬|玩笑|沉默|问号|句话)")
RETORT=re.compile(r"你(?:可|却|反)?倒好(?![好看了吃像水酒茶奶]|一杯)|(?:别|甭|不要)指望")
# Leave ordinary compounds (认识、认同、认出、认账、认错) intact.
VERDICT=re.compile(r"我(?:倒|就|还|也|可|先|真|更|比较|宁愿|不太|不|才|挺|最){1,4}认"
                   r"(?![识为定错真同可领证输亲得账帐命栽路字知生人养出准清明购赔罚祖家门])"
                   r"(?=[，。！？；…、 ]|$|这|那|你|他|她|它|前|后|第|只|更|[一-龥]{2})")


ASSENT=re.compile(r"(?:^|[。！？，；…])[这那][， ]?我(?:倒|也|就|真)?认(?=[，。！？…了]|$)")


def verdict(line,text=""):
    own=own_voice(line,text)
    return bool((VERDICT.search(own) or ASSENT.search(own) or re.search(
        "我认的(?:爱|感情|道理|喜欢|标准|解释|说法)|让我认的[，。]|(?:真|最|更)让(?:我|人)认的|我.{0,4}把.{1,9}认下来",own))
        and not re.search("责任|债|赔偿|罚单|欠款|罪|那笔钱|付款|账|官司|认亲|认人|认字|认领",own+text))


LABEL_REPLY=re.compile(r"[这那](?:个|几|[一两三四五]个)?(?:词儿?|句话?|字|话|评价|说法|形容|称呼|帽子|标签|一点|点)[啊呀嘛么呢，、…— ]{0,5}"
                       r"我[倒也可就不挺真先还蛮算是]{0,4}(?:认(?!为|识|得|真|同|知|错|定|领|可|输)|接着|收下|收着)|"
                       r"(?:^|[，。！？…])(?:(?:那|不过|其实|可)?我(?:只|就)?认(?:一半|一部分)|一半我认)(?=[，。！？…了]|$)|"
                       r"[这那]个[，…— ]{0,3}我(?:也|就|只)?认(?:一半|了|[，。！？…]|$)|"
                       r"[这那](?:个|句|点|一[句点])[^，。！？]{1,6}[，…— ]?我(?:也|就|只)?认(?:了|一半)?(?=[，。！？…]|$)")
WEIGHING=re.compile(r"(?:得看|要看|取决于|我(?:也|还)?分不清)(?:他|她|自己|我)?是[^，,。！？]{1,22}[，,]?还是")
CONTRAST=re.compile(r"(?<!是)(?:并?不是|并非)[^。！？\n]{1,50}(?:[。—]?而是|，(?:你|我)?(?:只|就)?是)|"
                    r"你(?:其实|并)?不是[^。！？，]{1,16}，你是|不是[^，。！？]{1,14}，不是[^，。！？]{1,14}，(?:才)?是")
BARGAIN=re.compile(r"(?:你先|(?:^|[，。！？])先(?:说|讲|答|交代|告诉|给个))[^。！？\n]{0,28}[。！]?\s*我(?:就|才|也|看完|听完|想想|想好|听听)?再")
ORDER=re.compile(r"谁先|按.*顺序|先后顺序|怎么安排|分工|轮流|轮到|先.{1,12}再.{1,8}(?:吗|对吧|行吗)|步骤|次序|流程")


MESSAGE_EXAMPLE=re.compile(
    r"(?:发(?:消息)?的时候|你(?:就|可以|不妨|试着|可以试着)|给(?:他|她|对方)|比如(?:你可以)?)"
    r"(?:直接|只|就|随口|这样|这么|先|试着){0,2}(?:发|写|问|说|提|回)(?:给(?:他|她|对方))?(?:一句|句|条消息|一条)?[：:，, ]*$")


def own_voice(line,text):
    if not line or VERBATIM.search(text):
        return ""
    def quoted(m):
        quote=m[0]
        if (quote[0]=="《" or quote[1:-1] in text or re.search("原话|原文|台词|这个词|这句话|[她他]说",line)
                or MESSAGE_EXAMPLE.search(m.string[:m.start()])):
            return "□"
        return quote
    return CITED.sub(quoted,unicodedata.normalize("NFC",line)).replace(",","，")


NARRATION=re.compile(r"(?:忽然|突然|猛然|猛地|一下子|蓦地)(?:间|又|就|有点|间又|间就)?(?:觉得|想到|想起|意识到|发现|有点想问|冒出)")
SELF_REVIEW=re.compile(r"(?:这(?:个)?问题|你这(?:句|问题)).{0,8}(?:有点突然|来得突然|问得好|问得挺突然|砸下来|问得突然)|"
                       r"怎么[，,]你觉得我(?:跑偏|答错|听岔|没听懂)|刚才那(?:个)?(?:答法|回答).{0,12}漂亮话|(?:你|怎么)(?:怎么)?(?:忽然|突然)(?:想起|想到)?问这|"
                       r"你(?:又|连|都)?问(?:了)?(?:我)?(?:两|第二|好几)(?:遍|次).{0,12}(?:是|觉得)|"
                       r"你这.{0,4}问得.{0,6}(?:像|写|交).{0,6}(?:作文|答卷|论文)|白琢磨了|那我还追着问|行[，,]不追了|这句我就不追问|又问一遍[了啊呀]?[，。…？?]|你这(?:一问|一下问).{0,4}(?:挺突然|有点突然)|这半句就归我接|觉得刚才答得|"
                       r"问得(?:跟|像).{0,8}(?:大题|考题|考试)|(?:这题|这(?:个)?问题)大得我|(?:这题|这(?:个)?问题).{0,5}(?:问得|问的|可真|可太|也太|好|真|太).{0,3}大|(?:你|刚说完).{0,9}又问一遍.{0,8}(?:我答|答得)|这么突然.{0,4}考我|(?:这弯|话题|你这(?:话题)?).{0,6}(?:拐得|转得|跳得).{0,5}(?:急|快|突然|措手不及|没反应过来)|这题.{0,4}(?:太大|好大|突然)|刚才那(?:一?版|两段).{0,8}太顺")


CONDITIONAL_CARE=re.compile(
    r"(?:^|[，。！？ ]|如果|要是)(?:你|数字人)?(?:要是|如果|觉得|真|实在|有点|太|也|今天|现在){0,3}"
    r"(?:累|困|饿|忙|不舒服|难受)(?:了|的话|了的话)?(?:[，, ]*就|[，, ]+(?=先|早点|去|多|别))(?:先|去|早点|赶快|多|别)?(?:去|回去)?(?:休息|睡|吃|忙|歇|躺|硬撑)")

ADDRESSED_TIRED=re.compile(
    r"(?:^|(?<=[，。？！!? ])|^数字人[，, ]*)你(?:今天|现在|是不是|感觉|有点儿?|看起来|好像|也|还|太|好|已经|很){0,4}"
    r"(?:累|困|饿)(?:了|坏了|不累|不困|不饿)?[嘛吗呀吧啊呢啦]*(?=[，,。？！!? …]|$)")


def visitor_feelings(text):
    """Scope emotion cues to the speaker. The actual transcript stays intact."""
    return ADDRESSED_TIRED.sub("",CONDITIONAL_CARE.sub("，",text))


def perspective(text):
    """Highlight the scope of a conditional. It proves neither fatigue nor rejection."""
    if CONDITIONAL_CARE.search(text):
        return "他把选择留给你，条件说的是你自己的状态。对方可能在体贴你，照你现在的感受回应这份心意。"
    if COMPLIMENT.fullmatch(text):
        return ("对方正在表达好感。也许这就是他对你刚才那一问的回答，原先的问题先放下。"
                "你可以露一点真实的心情，不必追问他喜欢你哪里、索要理由或点评他夸人的方式。")
    return ""


UNANSWERED=re.compile(r"你(?:可|就|也|却|连|倒是)?(?:一|半)(?:个字|句话?|声)(?:都|也|还)?(?:没|不)接(?=[了，。！？…]|$)")


def wording(line,text=""):
    """An editing cue for one's own speech, never a word replacement."""
    own=own_voice(line,text)
    if not own:
        return ""
    if UNANSWERED.search(own) and not (OBJECT.search(own+text) or LITERAL.search(own+text)):
        return "原句说他没有回话。保留你自己的态度，也说清他的沉默，别改成自己没想好怎么回，别猜他的原因。省掉‘接’字。"
    if bare_catch(own,text):
        if COMPLIMENT.fullmatch(text) or "夸" in own:
            return "把被夸时那一瞬的感受留在语气里，开心、难为情、想笑或不以为然都可以。省掉关于自己该怎么回话的解释。"
        return "直接说自己此刻真实的感受或具体的疑惑。删掉对能否回话、如何回话的评价。"
    if verdict(line,text):
        if ASSENT.search(own) or "我认的" in own:
            return "保留你赞成的内容和原来的理由，不用‘认’字表态，也别另加一条反对意见。"
        return "直接说哪个解释更可信，另一个哪里说不通。保留不赞成的意思和不确定的程度。两种改法都别用‘认’字表态，略去思考旁白和总结。"
    if PRESS_REVIEW.search(own) and not re.search("问得怎么样|评价.*问题|我.{0,4}话题.{0,5}(?:快|跳)",text):
        return "省去评价他问得怎样、话题转得多快的开头，直接流露这件事对你有什么影响。"
    if NARRATION.search(own) or SELF_REVIEW.search(own):
        return "直接说刚才想到的具体内容，跳过对自己思考过程、回答质量和对方提问方式的评价。说到有意思的地方就够了，别追查他为什么问。"
    if phrase:=RETORT.search(own):
        return f"去掉‘{phrase[0]}’和挤兑对方的铺垫。用第一人称直说你愿不愿意、担心什么或在气什么。"
    if (LABEL_REPLY.search(own) and not re.search(r"赔偿|罚单|责任|欠款|笔钱|罚款|认错|开支|认账|认领|分摊",own+text)
            or COMPLIMENT.fullmatch(text) and re.search("我.{0,5}收(?:着|下)",own)):
        if COMPLIMENT.fullmatch(text):
            return "流露听到夸奖的那一瞬的心情。省掉给评语表态、宣布收下和重提旧事的部分。"
        return ("回到对方刚说的具体事情。用第一人称讲自己当时怎么想或怎么做，"
                "用程度词表达部分同意。别讨论这个词贴不贴切，也别给自己的表现打分，不说‘我认’‘全认’‘一半’。")
    if (CATCH.search(own) and (not LITERAL.search(own+text) or
            re.search(r"接(?:得|不)?住[^。！？，]{0,8}(?:情绪|心情|心事|委屈|这句话|问号|感受)",own))):
        return "想听、怕说错、帮不上忙，原句有哪一层就留哪一层。去掉接东西的比喻，别把对方当作要处理的麻烦。"
    if backstage(own,text) or (not LITERAL.search(own+text) and re.search(
            r"你(?:可|却|倒)?(?:一声不吭|偏偏|一直|刚才)?[不没]接[呀啊嘛了]?[。！？，]|[句段话].{0,8}我.{0,3}接不上[了啦。！？，…]",own)):
        return "少评价聊天过程。直接聊眼前那件事，或讲出你自己的感受。"
    if re.search(r"综上所述|总而言之|总的来说[，,]|在.{1,14}的过程[中里]|由不得你|你敢.{1,9}我就",own):
        return "说清这件事对你有什么影响，去掉公文式的总结和强压对方的口气。"
    if WEIGHING.search(own):
        return "保留自己的判断依据和两种可能，换一种顺口的说法。别删掉其中一种或把它转成追问，也别替对方做选择。"
    if CONTRAST.search(own) or re.search(r"不是(?:那种|说)?[^，。！？]{0,10}(?:害怕|难受|生气|哭|失望|紧张|慌|心酸|伤心)[^，。！？]{0,8}，(?:我)?是",own):
        return "先说自己肯定、喜欢的那一边，另一边的否定也要清楚。不要用“而是”或先否定再转折的句型。"
    if BARGAIN.search(own) and not ORDER.search(text):
        return "保留事情的先后和你还没决定的部分，按你自己的口吻讲。两种说法的语序可以不同，不用“先”和“再”排步骤。"
    return ""


# Names of works, identifiers, links and exact quantities are not stylistic.
EXACT=re.compile(r"《[^》\n]+》|https?://[^\s，。！？]+|[+-]?[0-9]+(?:[.:：/-][0-9]+)*[%％]?|[A-Za-z]+[0-9]+")


def editing_span(line,text):
    """Only revise complete sentences that need it. The rest survives verbatim."""
    # A question inside an example belongs to the quote, not to the next
    # speaker. Keep indices into the original line so the editor never sees
    # a dangling opening quote or leaves a closing one in the audio.
    def mask(m):
        end=(m[0][-2] in "。！？!?" and MESSAGE_EXAMPLE.search(line[:m.start()])
             and not line[m.end():].startswith(("，",",","、","；","：")))
        return "□"*(len(m[0])-1)+("。" if end else "□")
    boundaries=CITED.sub(mask,line)
    parts=re.finditer(r"[^。！？!?]+[。！？!?]*",boundaries)
    hits=[part for part in parts if wording(line[part.start():part.end()],text)]
    if not hits:
        return "",line,""
    start,end=hits[0].start(),hits[-1].end()
    return line[:start],line[start:end],line[end:]


def advice_step(line,text):
    """Keep a concrete step before a separate aside about how the chat may unfold."""
    if VERBATIM.search(text) or re.search(r"接话|然后|之后|后续|再聊|见面|要不要|回我|如果",text):
        return ""
    pre,aside,post=editing_span(line,text)
    if (post or len(key(pre))<8 or generic_ack(pre) or not pre.endswith(("。","！","!"))
            or not re.search("聊|问|提|发|挑|找|翻|选|试|说|讲",pre)
            or not backstage(aside,text) or not keeps_details(line,pre)):
        return ""
    # Omit only the optional next conversational beat. A condition, request,
    # quoted message or concrete constraint stays with the original answer.
    if re.fullmatch(r"(?:再|先|然后|就)?看看?(?:他|她|对方)(?:怎么接话?|愿不愿意接话|接不接话)"
                    r"(?:[，,]再(?:决定|想|看)(?:要不要|是否)(?:多聊(?:几句)?|约见面|继续聊|再聊))?[。！!]?",aside):
        return pre
    return ""


def without_aside(pre,core,post,text):
    """Keep the speaker's own sentence if a separate meta-comment adds nothing.

    Do not discard corrections, substantive questions, concessions about facts,
    or a first clause on which the second depends.
    """
    kept=pre+post
    if (not kept or len(key(kept))<5 or len(core)>24 or pre and post
            or re.search(r"(?:什么|为啥|怎么)(?:呀|嘛|啊|呢|啦|了)?[。！？?!…]*$",kept)
            or not re.fullmatch(r"[^。！？!?]+[。！？!?]*",core)
            or CITED.search(core) or EXACT.search(core)
            or re.search("答应|约好|拒绝|不愿|不想|需要|必须|提醒|确认|取消|别再|委屈|失望|很累|害怕|因为|但是|如果",core)
            or re.match("所以|否则|要不然|不然|可是|才会|就会|因为|从而|然后|前者|后者",kept)
            or UNANSWERED.search(core) or VERBATIM.search(text)):
        return ""
    if ((PRESS_REVIEW.search(core) or SELF_REVIEW.search(core)) and
            (re.search("[，,；;]",core) or not wording(core,text))):
        return ""
    if (LABEL_REPLY.search(core) or PRESS_REVIEW.search(core) or SELF_REVIEW.search(core)
            or COMPLIMENT.fullmatch(text) and bare_catch(core,text)):
        return kept if keeps_details(pre+core+post,kept) else ""
    return ""


def keeps_details(before,after):
    if re.search(r"》(?:并|可)?不是[。！]?$",after) or re.search("应付.{0,7}情绪|情绪.{0,8}应付",after):
        return False
    if UNANSWERED.search(before) and not re.search(r"你[^。！？]{0,12}(?:不|没|沉默|安静|一声|一字)|(?:没|不)(?:回|理|出声|吭|说|搭理|答|讲话)|没(?:了)?(?:动静|声|回音)",after):
        return False
    return sorted(EXACT.findall(before))==sorted(EXACT.findall(after))


def plain_core(line,text,guessing):
    """A conservative fallback for an optional lead-in or trailing poll."""
    if VERBATIM.search(text):
        return ""
    parts=re.findall(r"[^。！？!?]+[。！？!?]*",line)
    # Keep a complete thought between independent comments about answering.
    # The optional rewrite can still fail. Never make the whole thought depend on it.
    for edge in (0,-1):
        if len(parts)<2:break
        piece=own_voice(parts[edge],text)
        if not (SELF_REVIEW.search(piece) or PRESS_REVIEW.search(piece)):continue
        pre,post=("","".join(parts[1:])) if edge==0 else ("".join(parts[:-1]),"")
        if without_aside(pre,parts[edge],post,text) and not generic_ack(pre+post):
            parts.pop(edge)
    if parts and guessing(parts[-1]):
        tail=parts[-1]
        pre=re.match(r"(.{6,}?[，,])(?:你(?:其实|是)?|是|到底是|是不是)[^。！？!?]{1,36}还是",tail)
        if pre and not re.search("假如|如果|要么|会不会|怎么|是想|我的意思|告诉我",pre[1]):
            parts[-1:]=[pre[1][:-1]+"。",tail[len(pre[1]):]]
    if len(parts)>1 and guessing(parts[-1]) and not re.search(
            "约好|答应|拒绝|不愿|不想|需要|务必|确认|提醒|金额|同意|取消",parts[-1]):
        parts.pop()
        while parts and re.search("光顾着说我|怎么.*(?:没声|不说话)|还在吗|人呢|在忙吗",parts[-1]):
            parts.pop()
    if not parts:
        return ""
    core="".join(parts)
    if RETORT.search(own_voice(core,text)):
        core=re.sub(r"(^|[。！？])你(?:可|却|反)?倒好[，,]",r"\1",core)
        core=re.sub(r"(?<=[，,])你(?:可|却|反)?倒好[，,](?=一声|自己|直接|说走|不声|转身|先走|又去)", "你",core)
    # Keep the epistemic qualifier. Leave literal quotes and words such as
    # “突然头疼” intact even when a separate sentence needed attention.
    if NARRATION.search(own_voice(core,text)):
        spans=[m.span() for m in CITED.finditer(core)]
        def plain(m):
            if any(i<=m.start()<j for i,j in spans):
                return m[0]
            # Retain the original degree and uncertainty. Do not re-write
            # sudden physical sensations or a turn the visitor asked us to quote.
            if re.match(r"(?:身体|胸|头|心口|肚子|眼前|呼吸|恶心|疼|痛|冷|热|晕|害怕|心慌)",core[m.end():]):
                return m[0]
            return re.sub(r"^(?:忽然|突然|猛然|猛地|一下子|蓦地)间?","",m[0])
        core=NARRATION.sub(plain,core)
    return core if core!=line and keeps_details(line,core) and key(core) else ""


# Equivalent refusals and conversational filler can share no long literal span.
# Match narrow social acts only; factual words like names are not filler.
ALREADY_SAID=tuple(re.compile(p) for p in (
    r"不(?:太|大|是很)?想(?:现在|再|跟你)?(?:讲|说|聊|谈|提|翻)|不愿(?:意)?(?:说|讲|聊)|(?:先|暂时|现在|还)不(?:太)?(?:说|讲|聊|提)|以后再(?:跟你)?说|等我想说",
    r"不(?:知道|懂|清楚|明白|太明白|太懂).{0,6}(?:你|什么|怎么)|(?:猜不|没猜|没看|没听)(?:懂|到|出你)|(?:想|要)问(?:我)?什么|问哪件事",
    r"(?:你|这句|这话|同一句|刚才|已经).{0,8}(?:说过了|说过一遍|说过好几|说[两三四五六]遍|听过了|说了好几|问过了|又说了一遍|重复了|又问一遍)|(?:又|还是).{0,4}问号",
    r"听(?:了|着|到)?.{0,6}(?:扎|刺耳|刺人)|(?:那句|这句|有点|还是).{0,6}(?:扎人|扎心|扎了|有点扎)",
    r"慢慢(?:说|讲|来)|不(?:用)?着急|我(?:一直|会)?在听|你说我听|我在这儿|想说再说",
))


def repeats(history,line):
    """Compare actual speech, ignoring punctuation, never the user's own question."""
    candidate=key(line)
    if not candidate:
        return True
    previous=[key(r["text"]) for r in history if r["role"]=="assistant"]
    # “没听到” can describe an audio interface, not a repeated request to
    # clarify. Compare whole utterances as usual and keep factual corrections.
    technical=re.compile(r"视频|音轨|音频|原唱|标题|旋律|播放器|媒体|语音转写|手机.{0,4}声音")
    for group in ALREADY_SAID:
        hit=group.search(candidate)
        if not hit:
            continue
        if "没听" in hit[0] and technical.search(candidate):
            continue
        if any(group.search(p) and not ("没听" in group.search(p)[0] and technical.search(p)) for p in previous[-2:]):
            return True
    for other in previous[-5:]:
        if candidate==other:
            return True
        if min(len(candidate),len(other))>=7 and SequenceMatcher(None,candidate,other,autojunk=False).ratio()>=.81:
            return True
    return False


def mismatch(item,history,line):
    """Reject duplicates and incongruous appeasement. The words always come from the speaker."""
    if not line:
        return False
    if repeats(history,line):
        return True
    if item["kind"]=="marks" and re.search("问题|提问|想问|要问|在问|你问|你的疑问|你发个问号|我该怎么|[一二三四五六七八九十两0-9]+个问号",line):
        return True
    if item["kind"] in ("echo","marks") and re.search("你.{0,16}还是",line):
        previous=next((r["text"] for r in reversed(history) if r["role"]=="assistant"),"")
        if re.search("你.{0,16}还是",previous):
            return True
    if item["kind"]=="echo":
        former=next((r["text"] for r in reversed(history) if r["role"]=="assistant"),"")
        if former and ("数字人" in former and "数字人" in line or key(former)[:6]==key(line)[:6]):
            return True
    if item["kind"] in ("worry","fond"):
        return bool(re.search(r"不耐烦|别再|烦了|说够|闭嘴|重复什么",line))
    if re.search("我很乐意|随时为你|想聊点什么|我一直在|怎么帮助|有我在|我陪着你",line):
        return True
    if item["level"]>=2 and re.search(r"没关系|别着急|我在[呀呢啊，。！]|你好[啊呀，。]|很高兴|对不起",line):
        return True
    return False


# Count habits in what was actually said. Never promote dialogue into a prompt.
FILLER=re.compile(r"^(?:[嗯唔呃]+[，,、。！？!?…~～\s]|(?:让我|容我|我先|我)?想一?想[啊呀吧，。…~～\s]|怎么说呢[，。…])")
PRESS_REVIEW=re.compile(r"^(?:你这(?:话|一句|个问题)|这(?:个|道)问题|你这么一问|你这(?:弯|话题)|你这.{0,4}转得|这话题).{0,12}(?:问得|有意思|突然|转得|转得?快|拐得|反转|太快|太急|够急|问住|问到|愣|让我)")
INTERVIEW=re.compile(r"(?:你(?:又|是|呢|自己|怎么|为什么|有没有|到底)|那你|所以你|对吧|是吗|对吗)[^。！？?]{0,28}[?？]$")


def generic_ack(line):
    """A content-free wait or acknowledgement, not a spontaneous exclamation."""
    words=key(line)
    return bool(re.fullmatch(r"(?:[嗯唔呃哦]{1,16}|我想想|让我想想|怎么说呢)[啊呀]*"
                            r"(?:(?:你(?:慢慢|继续|接着)?说|我在听|我听着|我在)[呢吧呀]*){0,2}",words))


def habits(history):
    """Observe repeated shapes, independent of topic. Suggestions only."""
    past=[]
    for m in reversed(history):
        if (m.get("role")!="assistant" or m.get("background") or m.get("reaction")
                or m.get("source") in ("interrupted","phone_draft","phone_sent","task")
                or m.get("source","").startswith("song_")):
            continue
        own=CITED.sub("",m.get("text","")).strip()
        if own:past.append(own)
        if len(past)>=5:break
    if len(past)<2:return ""
    patterns=[]
    if sum(bool(FILLER.search(l)) for l in past)>=2:patterns.append("先垫个音")
    if sum(bool(PRESS_REVIEW.search(l)) for l in past)>=2:patterns.append("开头点评对方")
    if sum(bool(INTERVIEW.search(l)) for l in past[:3])>=2:patterns.append("末尾又问对方")
    if any(len(key(l))>=4 and key(l)[:3]==key(past[0])[:3] for l in past[1:]):
        patterns.append("起头总用同几个字")
    if not patterns:return ""
    return "最近几次常常"+"、".join(patterns)+"。留意就好，真有必要再用。"

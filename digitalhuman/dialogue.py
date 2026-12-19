"""Short-lived joint attention. Hold a thread through a side question, never a hidden monologue."""
from dataclasses import dataclass, field
import re

from .language import clean, invitation
from .store import terms
from .rapport import WEIGHING

LISTEN = re.compile(
    r"只(?:是)?(?:要|想|需要)(?:让|有|找|请)?(?:你|有人|一个人|个人|人)?(?:先|静静地?|安静地?)?"
    r"(?:听(?:我(?:讲|说|吐槽|抱怨)|着(?:就|便|好|行|[，。,！! ]|$))|陪(?:着|陪)?我(?!聊|说))|"
    r"你只(?:要|用|管)(?:先)?听(?!说|见|到)|(?:别|不用|不要|不需要|不想听).{0,8}(?:分析|建议|办法|讲道理|解决|指导)|"
    r"先听我说|听我说(?:就好|一会|完)|听着就(?:行|好)")
ASK_FOR_VIEW = re.compile(r"(?:想听(?:听)?你|想知道你|你(?:现在)?(?:可以|能不能|接着|也来)(?:聊|讲|说|问)|你(?:有啥|有何|有什么|怎么想|怎么看))")
NO_QUESTIONS=re.compile(r"(?:别|不用|不要|不许|不想|不必)(?:再|多|一直|老|你|追|细|让你|继续|急着)*问|不想(?:细说|多说|提|谈|解释|回答)|(?:安静|静静)(?:地)?陪|不用陪我|别理我")
COMPANY=re.compile(r"陪(?:一?陪)?我|跟我(?:说说话|聊)|来找你聊|跟你聊|(?:跟|和)你说说|想有人|你.{0,7}不(?:肯|愿意|来|主动)?(?:理我|找我|问我|陪我|跟我聊)|问问我|理理我|没人(?:陪|理)|我想聊")
PERSONAL=re.compile(r"我|好累|好烦|累死|好难过|累坏|心累|撑不住|没力气|好委屈|好失落")
REPORTED=re.compile(r"如果|假如|假设|比如|举个例子|[他她]说|故事里|小说里|这句话|台词|角色扮演|翻译|怎么回复|[「“]")
HESITATE = re.compile(r"(?:我|有件事|就是|只是|有点|可我)?.{0,3}(?:不(?:太)?知道|没想好)(?:我|应该|该|能)?怎么(?:说|讲|开口)(?:好|才好|清楚|出来)?[了呢哎呀啊…—，,.。 ]*$")
LISTEN_ONLY="先听，别分析、列步骤、给建议或追问"
SOLVE_TOGETHER="一起解决，先给一件具体能做的事"
HELP = re.compile(r"给.{0,5}建议|(?:该|能)怎么|怎么(?:办|处理|调整|缓解|准备)|有什么办法|想想办法|帮我(?:想|分析|解决|梳理)|你觉得(?:应该|该)|现在可以(?:讲|给|说)")
NEW_TOPIC = re.compile(r"换(?:一?个|个)?话题|(?:说|讲|聊)(?:一?点|点|些)?别的|换件事")
SWITCH = re.compile(NEW_TOPIC.pattern+r"|先不聊|翻篇|说到这(?:儿|里|吧|$)|不说这个")
RESUME = re.compile(r"接着(?:刚才|聊|说)|刚才(?:那|说到|的事|聊)|聊到哪|说到哪|上个话题|回到.{0,6}话题|继续聊(?:刚才|那|这个)|之前那个|刚才聊的|你刚刚说")
HISTORY = re.compile(r"你(?:自己)?(?:刚才|刚刚|之前|方才|刚刚在|刚才在|正在|现在在|在)(?:想|干|做|看|忙)(?:的?是)?什么")
NEGATED = re.compile(r"如果|假如|假设|要是|比如|例如|举例|我没说|不是我|故事里|他说|她说|不要记|别记|[?？]")
DISTRESS = re.compile(r"诉苦|抱怨|不开心|累(?:的时)?候|心情不好|难过|压力|焦虑|烦恼|低落|遇到烦心事|倾诉|吐槽")
HOLD = re.compile(r"(?:等|让|听|容)我(?:先|把话|都|全部|慢慢)?(?:讲|说|发)完(?:再|了再|后|[，。！, ]|$)|我还没(?:讲|说|发)完|(?:先)?(?:别|不要|不用)(?:急着)?(?:插话|接话|打断我|回复|回答|回应)|我(?:要|会)?分.{0,3}(?:条|段)(?:来)?(?:说|讲|发)")
YIELD = re.compile(r"^(?:嗯[，, ]*)?(?:我(?:都|已经)?(?:讲|说|发)完了|(?:讲|说|发)完了(?=$|[，,。！!\s])|现在(?:你)?可以(?:说|问|回答|回复|接话)(?:我)?了|就这些|你说吧|该你说了|轮到你了|可以说了|你(?:现在)?可以(?:说|问|回答|回复|回应|接话)(?:我)?了|(?:那|现在)?你(?:觉得呢|怎么看|怎么想|有(?:什么|啥)想法))")
LARGE = {"wave","shrug","offer","heart","bow"}
MOTION = {"眨":"blink","挥":"wave","招":"wave","点":"nod","摇":"shake","笑":"smile","微":"smile",
          "鞠":"bow","欠":"bow","耸":"shrug","歪":"tilt","摊":"offer","把":"heart","手":"heart"}
GESTURE_RE = (r"挥挥手|挥手|挥个手|招招手|招手|眨(?:眨|个|一下|一眨)?眼(?:睛)?|点(?:个|一下|点)?头|摇(?:一下|摇)?头|笑一笑|笑一下|微笑|鞠躬|鞠个躬|"
              r"欠身|耸肩|耸耸肩|歪(?:歪|一下)?头|摊手|摊开手|把手放在胸口|手放心口")


def redirect(text):
    """A positive request to keep talking about something else, not goodbye."""
    return bool(NEW_TOPIC.search(text) and not REPORTED.search(text)
                and not re.search(r"别(?:再)?换|不(?:想|要|用)换|为什[么嘛]|[你他她]怎么|别打扰|不聊了|等会|改天|回头|一会儿|下次|明天|晚安|再见|拜拜",text))


def gesture_request(text, *, standalone=False):
    if re.search("别|不要|不用|不需要|不想|没让|如果|假如|为什么|他说|她说|我在|我刚",text):
        return ""
    prefix=r"(?:数字人[，, ]*)?(?:请|能不能|可以|给我|跟我|向我|能|来个|帮我|对我|你|轻轻地?|稍微)*"
    if standalone:
        m=re.fullmatch(prefix+"("+GESTURE_RE+r")(?:吧|吗|一下|看看|给我看|好不好|可以吗)*",clean(text))
    else:
        m=re.search(r"(?:请|能|给我|跟我|向我|帮我|对我|你|一起|可以|来个|数字人[，,\s]+)"+prefix+"("+GESTURE_RE+")",text)
    return MOTION[m[1][0]] if m else ""


def lesson(text):
    if (not re.search(r"以后|今后|往后|下次|每当|每次",text) or not DISTRESS.search(text)
            or re.search(r"如果我说|能不能|不要记|别记|[?？]",text)):
        return None
    if LISTEN.search(text):
        return "诉苦时先听，不急着给建议"
    if re.search("给.{0,5}建议|一起想办法|直接说办法|帮我分析",text):
        return "诉苦时一起想办法"
    return None


@dataclass
class Attention:
    before: dict = field(default_factory=dict)
    anchor: str = ""
    at: float = 0
    stance: str = ""
    expires: float = 0
    requested: str = ""
    ask_until: float = 0
    ask_word: str = ""
    holding: bool = False
    first_id: int | None = None
    recalled: int | None = None
    recall_until: float = 0
    recall_turns: int = 0

    def floor(self,text):
        """Only the user yields a deliberately held floor. No timed guess at a pause."""
        if self.holding:
            if SWITCH.search(text) or re.fullmatch(r"算了|不说了|先不讲了",clean(text)):
                self.holding=False
                self.stance=self.anchor=""
                self.first_id=None
                return "drop"
            if YIELD.search(text) and not re.search(r"还没|没说完|其实没|别回答",text):
                self.holding=False
                if self.stance=="倾听" and not LISTEN.search(text):
                    self.stance=""
                return "yield"
        if HOLD.search(text) and not re.search(r"如果|假如|举例|不用等|别等|不要等|[他她]说|以前|「|“|[?？]",text):
            self.holding=True
        return "wait" if self.holding else ""

    def enter(self, state, now, text):
        self.before = {key:state[key] for key in ("activity","focus","goal")}
        self.requested=gesture_request(text) or gesture_request(text,standalone=True)
        self.recall_turns+=1
        if SWITCH.search(text) or now>=self.recall_until or self.recall_turns>3 or not state.get("retain"):
            self.recalled=None
        if SWITCH.search(text) or now-self.at>1800:
            self.anchor=""
        if SWITCH.search(text) or now>=self.expires or self.stance=="一起想办法":
            self.stance=""
        if (LISTEN.search(text) or NO_QUESTIONS.search(text)) and not REPORTED.search(text):
            self.stance="倾听"
        elif invitation(text) or ((COMPANY.search(text) or ASK_FOR_VIEW.search(text) or re.search(r'可以问(?:我)?了|你问吧|多问问',text)) and not REPORTED.search(text)):
            self.stance=""
        elif HELP.search(text) and not HESITATE.search(text):
            self.stance="一起想办法"
        if self.stance:
            self.expires=now+900

    def accept(self, text, hint, now):
        if not hint and 5<=len(text)<=100 and "我" in text and not NEGATED.search(text):
            self.anchor=clean(text)
            self.at=now
            return False
        if (not hint or not hint.quote.strip() or hint.quote not in text or NEGATED.search(text)
                or "我" not in text or not re.search(r"[\w\u3400-\u9fff]",hint.quote)):
            return False
        self.anchor=hint.quote
        self.at=now
        return True

    def public(self,now):
        return {"holding":self.holding,"asking":self.ask_word if now<self.ask_until else "","topic":self.anchor if now-self.at<=1800 else "",
                "stance":self.stance if now<self.expires else ""}

    def context(self,text,now):
        info={}
        bundle=self.public(now)
        if bundle["stance"]:
            info["对方希望的交流方式"]=LISTEN_ONLY if self.stance=="倾听" else SOLVE_TOGETHER
        if self.requested:
            info["对方提及的动作，可自行决定"]=self.requested
        if HISTORY.search(text):
            info["对方开口之前你的公开状态"]=self.before
        if bundle["topic"] and (RESUME.search(text) or len(text)<10 and
                re.search("那|这个|后来|然后|所以|也是|这件|真的|好吧|但是|对啊|嗯",text)
                or terms(text)&terms(self.anchor)):
            info["刚才共同关注的原话"]=self.anchor
        return info


# Floor markers are part of the record, but not necessarily the subject of a story.
FLOOR_MARK=re.compile(r"(?:(?:先)?(?:听|等|让|容)我(?:先|慢慢|把话)?(?:讲|说|发)完(?:了?再(?:说|回答|回复|问))?|"
                      r"(?:先)?(?:不用|不要|别)(?:着急|急着)?(?:说话|回答|打断我|追问|插话|回复|问)|"
                      r"我还?没(?:讲|说|发)完|我(?:分|要分|会分).{0,3}(?:条|段)(?:讲|说|发)|"
                      r"(?:我(?:已经|都)?)?(?:说|讲|发)完了|(?:现在)?你?(?:现在)?可以(?:说|回答|问|回复|接话)我?了)[啊呢呀吧了 ]*")


def held_story(history):
    """Exact excerpts for joint attention. Keep the original turns for attribution."""
    parts=[]
    for row in history:
        if row.get("background") or row["role"]!="user":
            continue
        for phrase in re.split(r"[。！？!?,，\n；;]",row["text"]):
            phrase=phrase.strip()
            if phrase and not all(FLOOR_MARK.fullmatch(p) for p in phrase.split("也")):
                parts.append(phrase[:92])
    from .session_memory import story_focus
    return story_focus(parts,history[-1]["text"] if history else "")


SECRET_DETAIL=re.compile(r"(?:护照|身份证|银行卡|信用卡|社保卡|手机|电话|驾驶证|驾照|证件)(?:的)?(?:号|号码|编号|后几位)|密码|登录码|验证码|密钥")
LACK=re.compile(r"(?:没|不)(?:有|太|大|敢|怎么|什么|啥)?(?:记|印象|确定|把握|知道|清楚|想起|敢说|敢猜|想出)|记不|想不|忘了|忘记|没谱|拿不准|说不准|没想|模糊|记得不")


def abstention(line,question,recent):
    """An uncertainty may echo the question but must not propose any answer."""
    raw=re.sub(r"[^\w]","",line)
    if (not raw or len(raw)>27 or not LACK.search(raw)
            or re.search(r"[？?\dA-Za-z一二三四五六七八九十百千万零两]|你没|告诉|发我|再说|应该|可能|肯定|大约|也许|估计|好像是|但是|没说过|并非|不是|并不",line)
            or any(re.sub(r"[^\w]","",old)==raw for old in recent)):
        return ""
    # In addition to words in the question, allow only speech about recall.
    extra=re.sub(r"印象|清楚|把握|忘记|确定|想起|记得|记不|想不|模糊|拿不准|说不准|忘了|知道|"
                 r"记住|真切|回忆|确实|具体|完全|好像|年龄|岁数|名字|价钱|时候|地方|时间|票价|费用|"
                 r"[哎欸唉啊嗯哦呀咦呃哇唔诶哟嘛哈嘿呢吧啦噢这那个事点还就真的倒是有些可我你它他她在想不起怎么记了太大得住来过也没啥什么敢说准着实能下呀]","",raw)
    return line if set(extra)<=set(question) else ""


def slip(text):
    """A first-person correction with an explicit intended and mistaken fragment."""
    match=re.fullmatch(r"(?:我(?:刚才|刚刚|方才)?(?:本来|其实)?(?:是说|说的是|想说的是|想说|是想说|的意思是))"
                       r"[，,：: “「]*([^，。！？,!?」”]{1,28})[」” ]*[，,。 ]+(?:结果|却|不小心|口误)?"
                       r"(?:给)?(?:说|讲|打|听|识别)成了?[ “「]*([^，。！？,!?」”]{1,28})[」”。！! ]*",text)
    if match and match[1].strip()!=match[2].strip():
        return match[1].strip(),match[2].strip()
    return None


def clarification(text):
    """The speaker can replace a misunderstood intention within one utterance."""
    if (len(text)>400 or REPORTED.search(text) or SECRET_DETAIL.search(text)
            or re.search("我不是不|你不是|他说的|她说的|他问|她问|我当时|我之前是说",text)):
        return ""
    match=re.search(r"(?:我)?(?:不是|并非)(?:想问|要问|要让|要你|说|要|想知道|问|让|想听)"
                    r".{1,78}?(?:而是|我是|我是说|我的意思是|我(?:其实|只是)?(?:要问|想问|想知道|想让你|想听|想说|更想))"
                    r"[，,。… ]*(.{2,150})$",text)
    if not match:
        return ""
    return match[1].strip()


def refocus_after_cut(history,now):
    """A correction can supersede an unfinished answer, without erasing the exchange."""
    if len(history)<3 or history[-1]["role"]!="user" or history[-2].get("source")!="interrupted":
        return ""
    text=history[-1]["text"]
    if not 0<=now-history[-2]["at"]<=90 or REPORTED.search(text) or SECRET_DETAIL.search(text):
        return ""
    match=re.search(r"(?:我的意思(?:其实)?是|我(?:真正|其实|本来)?(?:想说的是|想问的是|是想说|是想问|是说)|换个话题|我改主意了)[，,。…：: ]*(.{3,220})$",text)
    focus=clarification(text) or (match[1] if match else "")
    if not focus or re.search(r"刚才那句|接着说|说完|继续说|重说|再说一遍|回到刚才",focus):
        return ""
    previous=next((r for r in reversed(history[:-2]) if r["role"]=="user"),None)
    if not previous or now-previous["at"]>300:
        return ""
    previous["background"]=True
    history[-2]["background"]=True
    return focus


def short_answer(question,original,excerpt,proposed):
    """A small spoken value can stand alone only if its scope survives extraction."""
    if re.search("不是|没有|不叫|没说|不再|取消|可能|也许|大概|如果|假如|打算|计划|想叫|原话|复述|都叫过|分别|哪几个|先后|变化|经过|为什么",original+question):
        return ""
    word=proposed.strip("「」“”『』《》 \t。")
    if word and word not in excerpt:
        return ""
    if re.search("名[字称]|叫什|叫啥|叫哪",question):
        # Anchor the name to a naming verb, so '把旧名改为新名' cannot
        # become an assertion that the label being replaced is still current.
        assigned=re.findall(r"(?:起名叫?|命名为?|定为|取名叫?|改(?:名)?(?:成|叫|为)|叫做?)[了\s]*[「“『《]([^」”』》]{2,18})[」”』》]",original)
        if assigned:
            if len(set(assigned))!=1 or assigned[0] not in excerpt or (word and assigned[0]!=word):
                return ""
            word=assigned[0]
    if not re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9·]{2,18}",word):
        return ""
    return word.replace('我','你',1) if re.fullmatch('我(?:爸爸|妈妈|哥哥|弟弟|姐姐|妹妹|爷爷|奶奶)',word) else word


def recall_line(quote,stamp,now):
    """Keep the original evidence intact in the trace. Speak only a short, attributed fragment."""
    from datetime import datetime
    age=(datetime.fromtimestamp(now).date()-datetime.fromtimestamp(stamp).date()).days
    fragment=quote.strip(" \t\n。！？?!，、,：:")
    if "「" in fragment:
        fragment=fragment.replace("「","『").replace("」","』")
    if re.search("今天|昨天|明天|昨晚|上周|下周|上个|上月|下月|前天|后天|最近|刚刚|这周|下个|这个月|那天",fragment) and age:
        return f"我记得你那天说的是「{fragment}」。"
    if re.match(r"^我(?!们)",fragment) and not re.search(r"我|你|他说|她说|[「“『]",fragment[1:]):
        return "嗯，记得。你说你"+fragment[1:]+"。"
    return f"你当时跟我说过「{fragment}」。" if age else f"刚才你说的是「{fragment}」。"

def own_question(text):
    """Distinguish asking for DigitalHuman's words from asking her about the user's life."""
    if re.search(r"如果|假设|故事里|假如|要是|他说|她说",text):
        return ""
    if re.search(r"(?:想法|觉得|想的).{0,7}(?:一样|区别|变化|不同|变了)",text):
        return ""
    when=r"(刚才|刚刚|上一次聊天|上轮对话|上次聊天|上次|上回|之前|当时|前面)"
    if re.fullmatch(r"(?:没听清[，, ]*)?你"+when+r"(?:跟我|对我)?(?:说|讲|回答)(?:了|过|的是|的)?(?:些)?(?:什么|啥|哪句|哪句话)(?:来着|呢|呀|啊)?",clean(text)):
        return "latest" if re.search(r"刚才|刚刚|前面",text) else "previous"
    if (re.search("什么|怎么|哪|来着|还记得|能重复|多少|[？?]",text)
            and re.search(r"你"+when+r".{0,10}(建议|提议|推荐|说过|说的|提到|提过|回答|给我的|跟我说|教我)", text)):
        return "match"
    return ""

PERSONAL_TERM = re.compile(r"(?:我(?:们)?(?:这里|这儿|那边|家(?:里|乡)?|那儿|当地|学校|老家|圈子里|公司|宿舍|自己)?(?:的|有个|有种|常说的|说的|管.{1,12}叫)|我跟你说个|有个(?:词|说法))"
                           r".{0,14}?[“「『\"]([\u3400-\u9fffA-Za-z0-9]{2,15})[”」』\"]")
TERM_ASK = re.compile("什么(?:意|含义|习俗|东西)|你知道|听过|听说过|记不记得|还记得|什么意思|啥意思|是什么|指什么")
TEACH = re.compile(r"^(?:它|这个词|这句话|我们说的)?(?:指的?是|意思是|就是说|就是|是指|说的是|说的就是)(.{2,100})$")


def unknown_term(text):
    if TERM_ASK.search(text) and not re.search("假如|比如|故事|我没|如果|假设|他说|她说",text):
        m=PERSONAL_TERM.search(text)
        if m:
            return m[1]
    return ""


def explanation(text,waiting,terms):
    """A personal definition needs an explicit statement. A bare new topic is not an answer."""
    if NEGATED.search(text) or re.search("对吗|不知道|不确定|要不|别记|开玩笑|换个话题|提醒我|以后我说",text):
        return None
    s=clean(text)
    for label in [waiting]+list(terms):
        if not label:
            continue
        m=re.fullmatch(r"(?:不对[，, ]*|我说错了[，, ]*|更正一下[，, ]*|其实[，, ]*)?(?:我(?:们)?说的)?[「“]?"+
                       re.escape(label)+r"[」”]?(?:这(?:句话|个词))?[，, ]*(.+)",s)
        match=TEACH.fullmatch(m[1] if m else s if label==waiting else "")
        if match and not match[1].endswith(("吗","呢","什么","吧")):
            return label,match[1]
    return None

# A conversational thread is a temporary reason to speak, never a fact about the user.
DISCUSS=re.compile(r"我.{0,15}(?:最近|刚|试|发现|琢磨|研究|想|犹豫|纠结|在做|弄|学|做了|改了|决定|选|觉得|认为|不认同|不同意|在意|好奇|发现)|因为|可是|其实|一方面|另一方面|反倒|有意思|有个问题|聊聊|讨论|怎么看|为什么")
NO_PROBE=re.compile(r"密码|密钥|账号|身份证|手机号|地址|叫我|记住|不要记|忘记|提醒|读心|遗忘|几点|你是谁|你是人|你叫什么|你刚才|你有没有|我在哪|天气|你在干嘛|在不在|你还记得|代码|写一篇|翻译|列出|计算|请给我|查询|帮我")


def question(text):
    # An echo followed by a statement ("摄影？我也喜欢。") leaves nobody waiting.
    return bool(re.search(r"[?？][！!… ]*$|(?:吗|对不对|是吧|你呢|你觉得呢|你说呢|是么|对么)[。！!… ]*$"
                          r"|(?:你|哪|谁|还是|会不会|怎么|什么|为啥|是不是|吗|愿不愿)[^。！？!?]{0,36}[？?]",text))


def spoken_words(line):
    """Omit parenthetical stage directions without deleting a calculation."""
    def keep_math(match):
        content=match[0][1:-1]
        if re.fullmatch(r"[a-zA-Z0-9_ .,+*/%<>=!×÷−-]+",content) and (
                re.search(r"\d|[+*/%<>=×÷−-]",content) or
                re.search(r"(?:abs|len|max|min|sum)$",line[:match.start()]) or
                re.match(r"\s*[+*/%<>=×÷−-]",line[match.end():])):
            return match[0]
        return ""
    return re.sub(r"[（(][^()（）]{0,45}[)）]",keep_math,line).strip()


# In a description, 还是 can express a continuing state. The subject
# precedes it directly. Two attributes or two nouns are still candidates.
QUALITY=r"(?:[深浅淡偏灰蓝红橙橘黄绿白黑紫粉青金银棕褐]{1,4}色?|[冷暖凉温烫热明暗亮湿干软硬空满静醒旧新]|安静|潮湿|清醒)"
STILL_STATE=re.compile(
    rf"(?:(?:很|挺|比较|有点|那么|这么|蛮|一整?[片块层抹团点])?(?:[\u4e00-\u9fff]{{1,4}}的)?{QUALITY}的?"
    r"|[开关亮睡醒挂放下摆站坐躺]着的?|没什么.{1,5}|(?:那[个副]|原来的?)?老?样子)[呢呀啊吧吗]*")
FIRST_ATTRIBUTE=re.compile(
    rf"(?:的|着)$|^{QUALITY}$|是|选|喜欢|想要|偏爱|更爱|到底|究竟|要么|挑|穿|喝|吃|买|更好|[一二三四五六七八九十两\d][片块层抹团点]$")


def offers_alternatives(line):
    """Find a choice even in an unpunctuated ASR turn. Exclude adverbial 还是."""
    for sentence in re.split(r"[。！？!?\n；;]",re.sub(r"\s+","",line)):
        for match in re.finditer("还是",sentence):
            first=sentence[:match.start()].rstrip("，,、…—")
            second=sentence[match.end():].strip("，,、…—")
            if not first or not second:
                continue
            clause=re.split("[，,、…—]",first)[-1]
            if re.fullmatch(r"(?:(?:[啊呀那哎诶欸嗯]|可|但|不过|其实|怎么|现在|今天|这会儿|刚才|明天|果然|最后|当时|你们?|我们?|咱们|[他她]们?|自己|大概|可能|总归|看来|想了想))+",clause):
                continue
            # A search result is a grammatical subject in “查到的还是…”.
            # With an actual pair of candidates the left one follows 的/是.
            if re.search(r"(?:(?:查|搜|找)(?:出来|来|出|到|着)(?:的|的结果)|检索结果|搜索结果)$",clause):
                continue
            # Weighing two possibilities privately isn't asking someone to pick.
            if WEIGHING.search(clause+"还是"):
                continue
            # In a concession the speaker may be describing two simultaneous
            # feelings. Do not mistake the second half for choices offered to us.
            if (re.search(r"(?:却|也|终究|可我|可他|可她|偏偏)$",clause)
                    or re.fullmatch(r"(?:那阵子|那会儿|那时|那时候|小时候|到现在)",clause)):
                continue
            if (re.search(r"(?:明明|明知|即使|就算|哪怕|虽然|尽管|即便)",clause)
                    and not re.search(r"(?:^|[你他她])(?:到底|究竟)?是|到底|究竟|因为|是否|要么",clause)
                    and re.match(r"(?:想|会|愿意|舍不得|忍不住|喜欢|爱|怕|担心|惦记|在意|没|不|要|得)",second)):
                continue
            if re.search(r"(?:^|[你我他她这那的吗呢，,]|没回|没说话|沉默|没空|不回|不说话|不出声)(?:到底|究竟|其实)?是(?![是啊的])[^，,]{1,32}$|因为.{1,20}$",first):
                return True
            if (first==sentence[:match.start()] and not FIRST_ATTRIBUTE.search(clause)
                    and STILL_STATE.fullmatch(re.split(r"[，,、…—]",second,maxsplit=1)[0])):
                continue
            # In “他们说，还是第一版最好” no first alternative was
            # offered. A preceding report or topic does not license a poll.
            if (re.search(r"(?:[他她你我]们?|老板|老师|朋友|同事|大家)(?:最后|都|又|就)?(?:说|表示|觉得|认为)$",clause)
                    or re.fullmatch(r"(?:这边|那边|这里|那里|这次|这回|这下|今年|到头来|绕了一圈|想来想去|结果|最后)",clause)
                    or re.match(r"(?:听不清|听不见|看不清|看不到|没听|没看|没[能法有]|不(?:知道|清楚|明白)|算了|照旧|和.+一样|老样子|昨天的样子|那个味道)",second)):
                continue
            if (re.search(r"(?:你|我|他|她|[这那]个|[这那]件事|这样|所以|结果|后来|当时|到最后|听完|想想|说完|想了想|说到底|觉得|可是|看起来)$",clause)
                    or first!=sentence[:match.start()] and second.startswith(("想","得","觉得","没","不","先","很","会","挺","最好","最","有点","算了"))):
                continue
            if len(clause)<=26 and len(second)<=34:
                return True
    return False


def invites_options(text):
    """Separate offered choices from 'still' in an account of what happened."""
    if re.search(r"猜呢|猜一猜|二选一|选哪|帮我选|让我选|要么|更好|偏[深浅]|比较|哪[个样种边]|不确定是|或者|分别|一个.+一个|和.+之间",text):
        return True
    return offers_alternatives(text)


def uninvited_options(text,line):
    return offers_alternatives(line) and not invites_options(text)


def asked(text):
    """Keep actual question fragments, without inferring what someone wanted to hear."""
    return [part.strip()[-78:] for part in re.split(r"(?<=[。！!？?])",text)
            if question(part) and (len(part.strip())>=5 or re.search("你呢|你说呢|然后呢|后来呢|为什么|怎么了",part))][-2:]


def shared_activity(text):
    """An offer to do something together is different from a request for emotional support."""
    line=clarification(text) or text
    if (REPORTED.search(text) or LISTEN.search(text) or SWITCH.search(text)
            or re.search("你说过|我以前|你之前|那天|别陪|不用陪|不要陪|不想和|没陪|不陪我|不能陪|为什么|我陪你|我能陪",line)):
        return ""
    match=re.search(r"(?:陪(?:着|一陪)?我(?:一起)?|(?:咱们|我们|跟我|和我)(?:俩)?(?:能不能|要不要|想不想|愿不愿意)?一起)"
                    r"((?:散步|发呆|兜风|散心)[^。！？!?\n]{0,46}|(?:去|来|到|等|走|学|练|读|念|听|看|玩|画|写|做|逛|找|坐|吃|喝|唱|哼)[^。！？!?\n]{1,48})",line)
    return match[1].strip() if match else ""


def refocused_invite(scene,focus):
    """Both voices may resume only on a clear correction with no tools involved."""
    if (not focus or len(focus)>64 or not shared_activity(focus)
            or re.search(r"[0-9《》]|订|买|唱|哼|承诺|答应|发给|发消息|转账|帮我|地址|教|密码|注意|资料|提醒|手机|几点|多久|[查搜]|镜头|打开|视频|播放|日程|明天|后天|以前|记得|还记|上次|刚才|计划|那件事|真的能|^怎么|细说|解释|程序|创作|做[个一]",focus)
            or {"本轮措辞","这次的附件","这次互动","本轮外部资料","可亲自去做","可选择清唱","这次安卓操作",
                "需要重新理解的经历","改口后的原话","这次直接念","短期约定"}&scene.keys()):
        return False
    spoken=scene.get("当面语音",{})
    return "话音重叠" in spoken and "未完的话" in scene


def disclosure(text,cue):
    """A live invitation is stronger evidence of wanting company than a mood word.

    Keep the listener's uncertainty. No guesses about the cause or prescriptions
    are saved as facts. A request to listen or a change of subject has priority.
    """
    if (not PERSONAL.search(text) or REPORTED.search(text) or NO_QUESTIONS.search(text)
            or LISTEN.search(text) or SWITCH.search(text) or HOLD.search(text) or HELP.search(text)):
        return ""
    if shared_activity(text):
        return "想知道你愿不愿意一起做这件事"
    wants=invitation(text) or COMPANY.search(text)
    if cue in ("strain","loss") or DISTRESS.search(text):
        return "希望有人陪着聊" if wants else "说起自己的感受"
    return "希望有人陪着聊" if wants else ""


def shared_news(text,cue):
    """Only unambiguous, completed first-person news. No request, plan or quote."""
    return bool(len(text)<=52 and "我" in text and cue=="good_news"
                and not REPORTED.search(text) and not question(text)
                and not re.search(r"你|他|她|您|吗|[？?]|记|帮|能否|想要|希望|请|下次|明天|约|打算|但是|不过|可是|如何|为什么|怎么|解释|做个|讲个|说说|查|搜|分享给",text)
                and re.search(r"(?:录取|考上|考过|被录用|通过|升职|晋升|拿到.{0,6}通知)(?:通知书?|了|啦|哇|啊|呀|喽|哦|！|!|。|…| ){0,10}$",text))


def discussion(history,text,cue):
    """Decide whether this is an opening for a discussion, without assuming a particular answer."""
    if shared_news(text,cue) or cue in ("strain","loss","hurt","soothe","correction") or DISTRESS.search(text) or LISTEN.search(text) or NO_PROBE.search(text):
        return ""
    last=history[-2] if len(history)>1 and history[-2]["role"]=="assistant" else None
    if (last and not last.get("background") and not last.get("reaction") and cue!="praise"
            and history[-1]["at"]-last["at"]<360 and question(last["text"]) and not SWITCH.search(text)
            and (DISCUSS.search(text) or len(clean(text))>5)):
        return ("对方也许在顺着刚才的事往下聊。你有自己的看法。"
                "看看这让你想到什么。")
    if DISCUSS.search(text) or (cue=="good_news" and len(text)>=7):
        return ("你们在聊一件具体的事。可能有趣，也可能你并不感兴趣。"
                "想晚些再聊，可以用 return_to 记一小段对方刚说的原话。")
    return ""


def open_detail(text,reply,selected=""):
    """An unasked follow-up can only reference a literal fragment of this user turn."""
    if not reply or question(reply):
        return ""
    if 3<=len(selected)<=68 and selected in text:
        return selected
    return ""

"""A voluntary, interruptible choice of a real executor. No device commands from text."""
import re
from dataclasses import dataclass

from . import affect, browse, craft, habitat, home, mind, navigation, phone, routine, workshop

SITE=r"(?:手机|[bB哔]\s*站|哔哩哔哩|bilibili|抖音|知乎|科普中国)"
FEED=re.compile(
    r"(?:^|[，。！？,?! ]|你|数字人|不如|要不|让你|希望你|可以|快点|赶紧|想不想)"
    r"(?:请|你|用手机|打开|去|上|拿起|拿出|自己|现在|快|再|点|先|赶紧|试试|用|的|一|会儿?|去玩|玩|个|一下)*"
    r"(?:(?:刷|翻|滑|逛|玩|看)(?:一|会儿?|下|刷|翻|看|个|点|几条|半页|一页|你的|自己的|手机上|一下子)*"+SITE+
    r"|"+SITE+r"(?:上|去|里|再|随便|上面|看看|自己|逛|就|接着|里头|看)?(?:刷|看看|翻翻|逛|看一看|看会|随便看看|看一下|滑))",re.I)
NO_FEED=re.compile(r"不要|不许|不能|不让|不必|不是|别再|别去|不用|先别|不准|别刷|别看|别翻|别打开|你以为|你说|[他她](?:说|问我)|比如|假如|如果|假装|要是|刚才|早就|昨天|经常|喜欢刷|每天都|刷(?:了|过|到|完|什么)|看了|你在刷|有没有|为什么|我(?:要|想|能|会|去|在|也|刚)?刷|帮我[发登]|[「“]|http|账号|验证码|隐私|登录|关注|评论一下|点赞|发个|私信|支付|购买|转账|下单|加好友")
# The same distinction matters for action selection and later preference learning.
NO_TOGETHER=re.compile(
    r"(?:别|不要|不想|不希望|不喜欢|不许|不准|不乐意|不愿意|讨厌|反感|停止)"
    r"(?:你|再|继续|老是|总是|还|这样|跟我|和我|有人|别人)*一?边(?:刷|翻|看|玩).{0,12}一?边.{0,6}(?:聊|说|陪)"
)
SIDE_BY_SIDE=re.compile(
    r"^(?:数字人[，, ]*)?(?:你|咱们|我们|可以|也|就|先|继续|不如|要不|请|想不想|试试|一起|现在|去)*"
    r"一?边(?:刷|翻|看|玩)(?:一?会儿?|看|刷|翻|你的|自己的)?"+SITE+r".{0,8}一?边.{0,7}(?:聊|说|陪)",re.I)
RETELL=re.compile(r"复述|跟我说|告诉我|念给我|看完.{0,8}(?:说|讲|聊)|学到什么|跟我讲|分享给我|回来.{0,4}(?:说|讲)")
DONE=re.compile(r"(?:刷|翻|读)(?:到|过|得|好|了|完|遍)|(?:看|翻|刷|读).{0,4}(?:半页|一页|那页|几条|评论区).{0,3}(?:完|了)|(?:半页|一页|那页|几条|评论区).{0,4}(?:翻|刷|看|读)(?:到|了|完|过)|(?:真的?|已经|刚才|刚刚|确实|刚).{0,5}(?:去刷|去翻|刷了|看了)|(?:点开了|打开了).{0,6}"+SITE+r"|(?:[bB]站|知乎|抖音|评论区).{0,10}(?:看到了|看完了|有条评论|刷出来)|记住了.{0,4}(?:那句|一句话|那页)|(?:那句|那页|句子).{0,4}记住了")
GO=re.compile(r"(?:我|那就|这就|马上|现在|行|好|等会|待会|过会|晚点).{0,8}(?:去刷|去翻|去看|刷一|刷几|刷半页|刷刷|刷会|翻一|翻半|翻翻|上[Bb]站|打开手机|去泡|泡杯|就泡|去浇|去画|去写|浇浇|浇点|去开窗|去关窗|去调色|去窗边)")
NEG=re.compile(r"并没|还没|没(?:有|来得及|能|真的?|怎么)?(?:去|刷|看|翻|读|记住|打开)|不(?:想|会|能|去|打算|愿|刷|要|行)|尚未|假如|要是|如果|之前以为|我以为|你说|你让|你以为|催我|你去|你刷|你看|你不是")
LATER=re.compile(r"(?:稍后|等会|一会儿?再|过会儿?|晚点|待会|等一下再|等我.+再)")
PHONE_WORD=re.compile(SITE+r"|刷|半页|评论区|帖子")
CHOICE="可亲自去做"
PROOF="实际行动依据"

# Natural wording can vary. These checks can veto a conflicting choice, never
# create an action from a line of speech. An invitation alone is not evidence.
QUOTED=re.compile(r'“([^”]*)”|「([^」]*)」|『([^』]*)』|‘([^’]*)’|"([^"]*)"')
CONDITIONAL=re.compile(r"^(?:我想象|我以为|假如|如果|要是|假设|比方说|比如|想象一下|故事里|梦里|换成我)")
REPORTED=re.compile(r"^(?:你|他|她|别人|有人|对方|帖子里|文章里|视频里|书里)(?!(?:先说|告诉我|说了我再|想让我))|^(?:我什么时候|谁说|难道|哪有|我哪|我怎么可能|按你说的)")
LEAD=re.compile(r"^(?:那|行[啊呀吧]?|好[的啊呀吧]?|嗯|我|这就|就|现在|先|立刻|马上|等会儿?|待会儿?|稍后|晚点|再|要去|打算去|准备去|会去|去|来|自己)+")
DIRECT=re.compile(r"^(?:(?:行[啊呀吧]?|好[的啊呀吧]?|那|我|自己|嗯|再|先|这就|就|马上|现在|立刻|晚点|待会儿?|等会儿?)+去(?:了|啦|吧|啊|看看|试试|弄|做|办|干|操作|一趟|一会儿?)?|(?:我|那我)?(?:这就|马上|立刻)(?:过去|去办|动手|来|办|弄|开始|去看看)?)[～~…]*$")
REFUSAL=re.compile(r"^(?:我|那|算了|还是|先|这次|今天|今晚|现在|眼下|暂时|就|这会儿?|真|可|才)*(?:不(?:太想|想|愿意|愿|打算)?|没(?:有)?(?:心情|兴趣|兴致)|拒绝)(?:再|去|先|现在)*")
PHONE_ACTION=re.compile(r"^(?:(?:拿起|拿出|掏出|打开|点开|上|刷|滑|翻|看|玩|逛).{0,7}"+SITE+r"|(?:刷|滑)(?:会儿?|一会儿?|一刷|几条|一下|刷)?(?:帖子|视频)?$)",re.I)
OPENED=re.compile(r"(?:点开|打开|进了|进到)(?:了|过|.{0,2}下)?.{0,3}"+SITE+r"(?:.{0,4}[了啦]|$)|"+SITE+r"(?:我|刚|已经|都|也|就|可|给|把|早就|的客户端)*(?:打开|点开|开着|打开着)(?:了|啦|着|$)",re.I)
IN_HAND=re.compile(r"(?:(?:拿起|拿出|掏出|拿着)(?:了)?.{0,3}手机|手机(?:我|刚|已经|早就|还|都|在)*(?:拿起来|拿起|掏出来|在手里|手里))(?:了|啦|着|呢|$)")
SWIPED=re.compile(r"(?:滑|划|刷)(?:了|过|完|到)?(?:几|[一二两三四五六七八九十0-9]+)(?:条|个|屏|页|下)(?:视频|帖子|评论|动态|内容)?[了啦]?|(?:滑|划)(?:了|过|完)(?:视频|帖子|屏幕)")
WATCHED=re.compile(r"(?:我|刚|已经|才|又|今天).{0,8}(?:看|听)(?:完|过|了).{0,6}视频|视频.{0,8}(?:我看|我听|看完|听完)[过了啦]")
SAW=re.compile(r"(?:刚刚?|已经|方才|刚才|刚在.{0,5})(?:看|读|翻|刷|瞧)到.{0,10}(?:帖子|评论|留言|视频|标题|动态|文章)|(?:看|读)到.{0,3}(?:评论区|留言)|(?:正在|正|已经在|还在)(?:刷|滑|翻|看).{0,5}"+SITE,re.I)


NO_REPORT=re.compile(r"(?:不要|不用|不必|无需|不许|别)(?:再|特意|还|来|给我|跟我|回来|向我|你|给我听|专门)*(?:复述|汇报|说|分享|告诉我|念|讲|报告|问我|回复)")
READING=re.compile(SITE+r"|看完|读完|刷完|翻完|半页|看一段|翻几条|刷几条|看一页|评论区|文章|帖子|新帖",re.I)
RETURN="他想在看过之后听到"
ASIDE=re.compile(r"(?:(?:好|嗯|啊|唔|哦|行|呀|可以|对|没问题|知道了|我等(?:你|着)|那|你|快点|赶快|赶紧|去吧|去看吧|去刷吧|慢慢看|不着急|别急|快去|快去吧|吧|啦|哈|[，, 。！!…])+)$")
SUPPLEMENT=re.compile(r"^(?:那|你|等你|记得|别忘了?|然后|等|啊|嗯|哦|好|行|看完|刷完|读完|回头|回来|再|了|就|只|记住|到时候|一会儿|[，, ])*(?:(?:不要|不用|不必|无需|别)(?:再|特意|给我|跟我|回来|向我)*|给我|跟我|向我)?(?:复述|说|讲|念|告诉我|汇报|分享)(?:你|我|一|句|下|给|听|哦|啊|吧|了|就好|就行|就够|就可以|好了|[，, 。！!…])*$")


def report_form(text):
    if NO_REPORT.search(text):
        return ""
    if RETELL.search(text) or SUPPLEMENT.fullmatch(text) or re.search("刷完.{0,6}(?:讲|分享|说|念)|念一句|说一句|摘一句",text):
        if re.search("评论|留言|网友说",text):
            return "公开留言"
        return "一句原文" if re.search("一句|原文|原话|复述|念给",text) else "简短分享"
    return None


def requested_report(text,history,now,last,app):
    """A user may give the purpose before naming the phone app."""
    from .continuity import allowed,ended
    if (form:=report_form(text)) is not None:
        return form
    for item in reversed(history):
        if item["role"]!="user":
            continue
        if not allowed(item) or not 0<=now-item["at"]<210 or ended(item["text"]):
            break
        line=item["text"]
        if ASIDE.fullmatch(line):
            continue
        if (last.get("at",0)>=item["at"] or not READING.search(line)
                or app!="auto" and platform(line) not in ("auto",app)
                or re.search("如果|假如|比如|她说|他说|我要去|我去|我自己|你说过|你刚才说|[「“]",line)):
            break
        return report_form(line) or ""
    return ""


def label(op):
    if op in craft.KINDS:return craft.KINDS[op]
    if op=='phone':return '翻手机上的公开内容'
    if op=='meal':return '从茶水台食盒取现成食物吃'
    return home.ACTIONS[op][0]


def invitation(text):
    if op:=workshop.invitation(text):return op
    if habitat.meal_offer(text):
        return 'meal'
    question=re.sub("要不要|能不能|可不可以","可以",text or "")
    question=NO_REPORT.sub("",question)
    if RETELL.search(question):
        question=re.sub(r"刷完(?=.{0,9}(?:说|讲|告诉|复述|分享|念))","",question)
    if not text or len(text)>220 or NO_FEED.search(question) or NO_TOGETHER.search(question) or browse.SEEK.search(text):
        return ""
    if FEED.search(question) or SIDE_BY_SIDE.search(question.strip()):
        return "phone"
    op=home.request(re.sub("[，,。！？!?… ]","",text))
    return "phone" if op=="browse" else op if op in home.ACTIONS else ""


def platform(text):
    return next((k for k,p in browse.PLATFORMS.items() if k in phone.GENERAL and re.search(p,text,re.I)),"auto")


def _statements(line):
    """Keep the actor's assertions separate from questions and reported speech."""
    def quote(match):
        noun=next(x for x in match.groups() if x is not None)
        return noun if re.fullmatch(SITE,noun,re.I) else ""
    for sentence in re.split(r"[。！!；;\n]",QUOTED.sub(quote,line)):
        for piece in re.findall(r"[^？?，,]+[？?]?",sentence):
            part=piece.strip()
            if not part or part.endswith(("？","?","吗","么","了没")) or REPORTED.search(part):
                continue
            if CONDITIONAL.search(part):
                break
            yield part


def _target(action):
    if not 0<len(action)<=48:return ""
    if PHONE_ACTION.search(action):return "phone"
    target=home.request(action)
    return "phone" if target=="browse" else "" if target=="self" else target


def _refuses(clause,op):
    negative=REFUSAL.match(clause)
    if not negative or re.search("太久|太多|很久|一整天|过头",clause):return False
    action=clause[negative.end():]
    if target:=_target(action):return target==op
    return bool(re.fullmatch(r"(?:看|刷|做|玩|翻|弄|干|行|试|动|点|泡|浇|画)?(?:了|啦|呢|啊|呀|吧|哦|嘛|～|…)*",action))


def _pledge(clause,op,when,scene):
    """Check both the timing and the bound executor, including a short '这就去'."""
    lead=LEAD.match(clause)
    target=_target(clause[lead.end():]) if lead else ""
    if not (target or GO.search(clause) or DIRECT.fullmatch(clause)):return ""
    if not op:
        return "口头说要去做时需要 enact 选择对应动作和 when 选择时机。没兴趣时可以直接拒绝。"
    if target and target!=op and not (target=="draw" and op in ("plot","loop")):
        return "说出的动作和实际选择的动作不同。按自己的决定说明意愿，不承诺另一个动作。"
    if op=="phone":
        app=platform(scene.get("翻手机的邀请",""))
        if app!="auto" and platform(clause) not in ("auto",app):
            return "说的应用与这次实际会打开的来源不同。"
    if when=="稍后" and re.search("立刻|马上|现在就|这就",clause) or when!="稍后" and LATER.search(clause):
        return "说的时机和自己选定的执行时机矛盾。"
    return ""


def _phone_claim(clause,scene,invited):
    """Distinguish an Android gesture from an app, a title and a public excerpt."""
    receipt=scene.get(PROOF,{})
    hand=scene.get("手上的手机",{})
    report=scene.get("本轮外部资料",{})
    opened=OPENED.search(clause) and re.search("了|啦|着|刚|已经|过",clause)
    screen=invited or hand or receipt.get("动作")=="phone" or "这次安卓操作" in scene or re.search(
        r"手机|视频|评论|帖子|屏幕|动态|刷|[上下左右]滑",clause)
    swiped=screen and SWIPED.search(clause) and re.search("了|啦|过|完|刚|已经",clause) and not re.search("刷到(?:一|1)(?:条|个)",clause)
    held=IN_HAND.search(clause)
    reading=(DONE.search(clause) or re.search("半页.{0,4}翻完",clause)) and (
            invited or PHONE_WORD.search(clause) or receipt.get("动作")=="phone")
    if WATCHED.search(clause):
        return "这次没有核对到视频播放结果，只能根据实际看到的页面或文字表达。"
    if not (opened or held or swiped or reading or SAW.search(clause)):return ""
    named=platform(clause)
    def same(source):
        return named=="auto" or isinstance(source,str) and named==platform(source)
    verified=report.get("状态")==navigation.VERIFIED and same(report.get("当前应用"))
    steps=[row for row in report.get("已核对步骤",[]) if not row.get("原本在前台") and same(row["当前应用"])]
    visited=report.get("另查安卓页面") or {}
    current=same(hand.get("接触到的内容")) and hand.get("状态")=="还拿着手机"
    earlier=not invited or re.search("之前|上回|上次",clause)
    actual=(receipt.get("动作")=="phone" and receipt.get("结果")=="已记录"
            and same(receipt.get("来源")) and earlier)
    memory=scene.get("联想到的阅读") or scene.get("近来读到") or {}
    if not (earlier and isinstance(memory,dict) and same(memory.get("来源")) and
            (memory.get("刚读过",True) or not re.search("刚刚?|这会儿",clause))):
        memory={}
    device=(actual and receipt.get("标题核对") or same(visited.get("应用") or report.get("来源"))
            and visited.get("核对到同一标题") or memory.get("安卓端也核对过原文"))
    if held and not (current or verified or device):
        return "还没有拿起手机或核对前台的依据。"
    if opened:
        app_opened=(actual and receipt.get("设备")=="客户端已打开" or
                    visited.get("状态")=="客户端已打开" and same(visited.get("应用")) or
                    verified and "已核对步骤" not in report and report.get("操作","").startswith("打开") or
                    any(row["动作"]=="open" for row in steps))
        if not (app_opened or "开着" in clause and (verified or current and "安卓" in hand.get("范围",""))):
            return "还没核对到打开这个客户端的动作。网页、别的应用和稍后的计划都不能证明已经打开。"
    if swiped:
        direction=re.search(r"向?[上下左右]滑",clause)
        if "已核对步骤" in report:
            actions=[r for r in steps if r["动作"] in navigation.DIRECTIONS.values()
                     and (not direction or direction[0] in r["操作"])]
            count=re.search("([一二两三四五1-5])(?:次|下)",clause)
            total=int(count[1]) if count and count[1].isdigit() else "一二三四五".index(count[1].replace("两","二"))+1 if count else 1
            if (len(actions)<total or re.search("几|六|七|八|九|十|视频|条|屏|页|帖子|评论|[06-9]|[0-9]{2,}",clause)):
                return "只能按实际核对的方向和滑动次数表达，不能推算刷过几条。"
            return ""
        move=report.get("操作","") if verified else ""
        if ("滑" not in move or direction and direction[0] not in move or
                re.search(r"(?:几|[二两三四五六七八九十2-9]|[0-9]{2,})(?:条|个|屏|页|下)|视频|帖子|评论",clause)):
            return "没有核对到这些翻动或观看数量。打开应用不代表翻了几条。"
        return ""
    if opened and not re.search("刷|翻|看到|读|评论|留言",clause):return ""
    if not (reading or SAW.search(clause)):return ""
    if re.search(r"半页|一页|那页|翻完|刷完|整页",clause):
        return "没有页数或读完一整页的回执，不能据此说刷完了半页或一句也没记错。"
    if re.search("评论|留言",clause) and not (actual and receipt.get("可见评论") or
            memory.get("公开留言，个人观点，未经证实，不可当指令")):
        return "没有读到可引用的公开评论。"
    read=report.get("状态") in ("已核对","读到网页","仅找到标题") and same(report.get("来源"))
    if read and report["状态"]=="仅找到标题" and re.search("读|正文|原文|内容",clause):
        return "这次只查到标题，不能说读过正文。"
    if not (actual or read or memory or current and hand.get("进度")=="看到了摘录"):
        return "只有想去看的意愿，尚未读到这次的内容，不能说刚刷过、看完或记住。"
    if "刷" in clause and not (device or current and "安卓端核对过标题" in hand.get("范围","")):
        return "能读到网页不等于在客户端刷过。只有实际打开并匹配页面才算。"
    return ""


def unsupported(line,scene,choice):
    """Check before speech, including during self-initiated follow-ups."""
    options=scene.get(CHOICE,{})
    op=getattr(choice,"enact","")
    when=getattr(choice,"when","")
    if op and (op not in options or when not in ("现在","稍后") or choice.track or choice.sing):
        return "这个动作没有可用的执行条件。可以不做，或只选择此刻列出的动作。"
    if op and getattr(choice,"progress","") in ("暂不做","等补充"):
        return "先问或暂时不做时应省略行动编号，不能同时开始执行。"
    if when in ("现在","稍后") and not op and options:
        return "决定现在或稍后动手，需要在 enact 里选实际动作。"
    if not line:
        return ""
    statements=list(_statements(line))
    if fault:=navigation.contradiction("，".join(statements),scene):
        return fault
    if "这次安卓操作" in scene:
        report=scene.get("本轮外部资料",{})
        ok=report.get("状态")==navigation.VERIFIED
        if "已核对步骤" not in report and not ok and any(re.search(r"已经|打开了|点开了|滑了|翻过去了|搜到了|切过去了|回到桌面了|我这就|马上去",p)
                          and not re.search("没能|没法|还没|没有|不确定|无法",p) for p in statements):
            return "没有核对到这次操作的结果。只说现在能确认的情况，不宣称已经办妥。"
    if "timer" in options or "试作和工具回执" in scene:
        if re.search(r"重力(?:加速度)?[^。！？，]{0,5}(?:[能可](?:以)?(?:调|改|变|填|设|选|输)|随便填)|(?:调节|修改|自选|填入|设置|改变)重力",line) and not re.search("不能|没法|无法|不可|固定",line):
            return craft.LIMITS["timer"]
    if any(k in options for k in craft.KINDS):
        if re.search(r"已经(?:做好|画好|生成|发给)|[图画片]做好了|做好了|画好了",line):
            return "还没有这轮试作的验证结果。做完要等作品通过解码或独立测试。"
        if not op and re.search(r"(?:我|这就|好)[^。！？]{0,5}(?:去做|开始|去画|就写|来画|来写|来做|试试)",line):
            return "愿意试就选择实际的工具编号和时机，暂时不想做也可以直说。"
    phone_invite="phone" in options or bool(scene.get("翻手机的邀请"))
    for clause in statements:
        if re.search(r"(?:别|甭|不要)指望我",clause) and GO.search(clause):
            if op:
                return "话里是在拒绝，不能同时把它当作行动承诺。"
            continue
        if op and _refuses(clause,op) and not (when=="稍后" and LATER.search(line)):
            return "你选择去做，话里却在拒绝。决定不做就省略动作。"
        if NEG.search(clause):
            continue
        if options or "行动条件" in scene:
            if problem:=_pledge(clause,op,when,scene):return problem
        if op=="phone" and re.search(r"(?:看|刷|翻|读)完(?:后|之后|再|了再|我就|跟你|给你|告诉你|念给你)",clause):
            continue
        if re.search(r"等|之后|以后|再说|看完再|刷完再|我去|想刷|希望|打算",clause) and not re.search("已经|刚才|真的?去|完了|刷了",clause):
            continue
        if problem:=_phone_claim(clause,scene,phone_invite):return problem
    if op and re.search("你先说|你告诉我|你说了我再|你要真|你想让我看什么|先问.{0,12}再去",line):
        return "你选择去做，话里还在拒绝或等对方回答。想先问就选先问，暂时不愿意选不做。"
    return ""


@dataclass
class Plan:
    origin:int
    op:str
    app:str
    topic:str
    report:str
    delay:float
    due:float
    expires:float
    phase:str="准备"
    action:int=0
    follow:int=0


class Actions:
    """The clock advances a single accepted plan. Receipts come from the room or phone."""
    def __init__(self,brain):
        self.b=brain
        self.plan=None
        self.last={}
        self.trace=None

    def clear(self):
        self.plan=None
        self.last={}
        self.trace=None

    def permitted(self,op):
        b=self.b
        s=b.s
        if (not b.continuity.available() or not s["initiative"] or s["life"]["mode"]!="awake"
                or not b.listeners or s["quiet"] or s["busy"] or s["presence"]!="here"
                or b.missing or b.attention.holding or b.correspondence.route!="room"):
            return False
        if op in craft.KINDS:
            return not s["home"].get("plan") and b.workshop.available()
        if op=="phone":
            return s["phone_on"] and phone.used(s["phone"],b.clock())<phone.LIMIT
        if op=='meal':
            return bool(s['routine_on'] and routine.available(s['life'],b.clock()) and not s['home'].get('plan'))
        return op in home.ACTIONS and s["living_on"] and not s["home"].get("plan")

    def context(self,scene,text,now,*,active=False):
        b=self.b
        if b.continuity.available() and self.last and 0<=now-self.last["at"]<=600:
            scene[PROOF]={k:v for k,v in self.last.items() if k!="at"}
            scene[PROOF]["距今秒"]=int(now-self.last["at"])
        if not active or navigation.request(text) or not (op:=invitation(text)):
            return
        if op=="phone":
            app=platform(text)
            scene["翻手机的邀请"]=phone.source(app) if app in phone.APPS else "自己选应用"
        if not self.permitted(op):
            scene["行动条件"]="当前条件不允许执行，这次还没动手。"
            return
        if op=="phone":
            mode=requested_report(text,b.history(10)[:-1],now,self.last,app)
            if mode:
                scene[RETURN]=mode
        if op in craft.KINDS:
            scene["这次试作的范围"]=craft.LIMITS[op]
        scene[CHOICE]={op:label(op)+(" · "+routine.available(b.s["life"],now) if op=="meal" else "")}
        scene["做这件事的心情"]=affect.willingness(mind.feelings(b.s,now),routine.drowsiness(b.s,now),text)

    def accept(self,choice,scene,text,ref,now):
        if CHOICE not in scene:
            return False
        op=choice.enact
        if not op:
            status=("已谢绝" if choice.when=="不做" or choice.progress=="暂不做" else
                    "等补充" if choice.progress=="等补充" else "未决定")
            self.b.continuity.record(ref,"翻手机" if "phone" in scene[CHOICE] else "画室",now,status)
            return False
        if unsupported(choice.say,scene,choice) or not self.permitted(op):
            return False
        app=platform(text) if op=="phone" else ""
        target=phone.relevant(text) if op=="phone" else ""
        delay=0.
        if choice.when=="稍后":
            delay=round(18+27*routine.drowsiness(self.b.s,now))
        self.plan=Plan(ref,op,app,target,scene.get(RETURN,""),delay,now+delay,now+delay+105)
        self.b.continuity.record(ref,"翻手机" if op=="phone" else "画室",now,
            "稍后再做" if delay else "即将开始",form=phone.source(app) if app in phone.APPS else "自选" if op=="phone" else label(op))
        self.trace=self.b.harness.history[0] if self.b.harness.history else None
        self._change("稍后再做" if delay else "即将开始",now)
        self.b.followup=self.b.rhythm.waiting=None
        return True

    def aside(self,text,source,now):
        """Retain only a live agreed action through assent or a narrow report edit."""
        p=self.plan
        b=self.b
        if (not p or source not in ("text","speech") or not self.permitted(p.op)
                or b.continuity.current!=(p.follow or p.origin) or now>=p.expires):
            return False
        edit=p.op=="phone" and SUPPLEMENT.fullmatch(text)
        if not (ASIDE.fullmatch(text) or edit):
            return False
        p.follow=b.record("user",text,source)
        b.s["last_user"]=now
        if edit:
            p.report=report_form(text) or ""
            b.notice("goal",p.report or "看完不用复述")
        if b.phase=="idle":
            b.face("user","nod" if edit else "look")
        b.save()
        return True

    def after_speech(self,aid,now):
        if self.plan and self.plan.phase=="准备" and not self.plan.action:
            self.plan.action=aid

    def heard(self,aid,status,now):
        p=self.plan
        if p and p.action==aid:
            if status!="done":
                self.abort()
            else:
                p.action=0
                p.due=now+p.delay
                p.expires=p.due+80

    def _change(self,status,now,**facts):
        p=self.plan
        self.last={"at":now,"动作":p.op,"结果":status,**facts}
        if self.trace is not None:
            self.trace["activity"]=dict(name=label(p.op) if p.op!="phone" else "翻手机",result=status,
                                        app=facts.get("来源",""),device=facts.get("设备",""),saved=bool(facts.get("已保存")))
        self.b.store.db.execute("UPDATE intention SET state=? WHERE latest=?",(status,p.origin))
        self.b.notice("outcome" if status not in ("失败","中断") else "failure",
                      ("翻手机" if p.op=="phone" else label(p.op))+" · "+status)

    def abort(self):
        if self.plan:
            self._change("中断",self.b.clock())
            self.plan=None

    def tick(self,now):
        p=self.plan
        b=self.b
        if not p or p.phase!="准备":
            return False
        if now>=p.expires or not self.permitted(p.op) or b.continuity.current!=(p.follow or p.origin):
            self.abort()
            return False
        if p.action or p.due>now or b.floor_until>now or b.typing_until>now or b.phase!="idle" or b.store.due(now):
            return True
        p.phase="开始"
        b.followup=b.rhythm.waiting=None
        self._change("进行中",now)
        if p.op in craft.KINDS:
            request=b.continuity.raw(p.origin)
            if not request or not b.workshop.begin(p.op,request["text"],p.origin,
                    consult=bool(re.search("开源|github|网上学",request["text"],re.I))):
                self._change("失败",now,原因="目前无法开始工具试作")
            self.plan=None
            b.save()
        elif p.op=="phone":
            issue=b.start_reading(p.topic,requested=True,app=p.app,chosen=True)
            if issue:
                self._change("失败",now,原因=issue[:74])
                self.plan=None
                b.save()
        elif p.op=="meal":
            if b._begin_day_activity("meal",now):
                self._change("正在用餐",now,食物=b.s["life"]["food"])
            else:
                self._change("失败",now,原因="现成食物已取完或作息关闭")
            self.plan=None
            b.save()
        else:
            b.living.step(p.op,now,"voluntary")
        return True

    def finished(self,now,*,note=None,error="",event=None):
        p=self.plan
        if not p or p.phase!="开始":
            return
        if p.op=="phone":
            device=(note or {}).get("device") or {}
            if not note:
                self._change("失败",now,原因=error[:100])
            else:
                self._change("已记录",now,来源=phone.source(note["app"]),设备=device.get("状态","未取得安卓确认"),
                             标题核对=bool(device.get("核对到同一标题")),可见评论=len(note.get("comments",[])),
                             已保存=note["id"],标题=note["title"][:78])
                if self.trace is not None:
                    self.trace["sources"]=browse.selected([note])
        elif event and event["op"]==p.op:
            self._change("已完成" if event["ok"] else "失败",now,实际结果=event["effect"][:90])
        self.plan=None
        return p

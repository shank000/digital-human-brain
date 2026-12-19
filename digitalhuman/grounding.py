"""Last-mile checks on high-risk claims. They do not prove arbitrary text is true."""
import re

# A direct observation must be attributable to a fresh observation of that modality.
SIGHT = re.compile(r"我(?:刚才?|刚刚|现在|好像|似乎)?(?:看到|看见|看到了|注意到你|看得见)|从(?:镜头|画面|你的表情)")
UNSEEN = re.compile(r"(?:你(?:现在|家里|身边|的.{1,5})?|[猫狗]|它|它们|他|她).{0,12}(?:此刻|正在|正趴|正坐|正站|趴在|躺在|坐在|站在|睡在|晒太阳|穿着|拿着|手里有|在玩|脸色|眼眶)|(?:现在|此刻)正(?:在|趴|躺|坐|站|睡)|你(?:家|住在|家住|现在在).{0,8}(?:东边|南边|西边|北边|街道|号楼)")
EXTERNAL = re.compile(r"(?:我|帮你|给你)[^，,。！？!?；;—]{0,12}(?:已经|能|可以|随时|马上|现在就|已经帮你|替你|这就|给你|帮你|会|刚)[^，,。！？!?；;—]{0,10}(?:注册|登录|投稿|发布|点赞|付款|开通|播放|放首|放歌|放音乐|放给你|放[，。！]|订票|订了|预订|买了|打电话|打给|发微信|发邮件|发消息|打开窗|倒杯|端来|递给你|送到|搜了|查到|定位|预定|调好|设好|设置了|记了个提醒)")
COMPLETED = re.compile(r"(?:我|刚|已经).{0,6}(?:已经|刚才|帮你|替你|把).{0,12}(?:注册|创建账号|登录|投稿|开了|关了|调暗了|调亮了|加了提醒|发给|寄出|关掉了)")
PAST = re.compile(r"你(?:曾经|之前|上次|以前|昨天|刚才|不是).{0,6}(?:说过|告诉过|跟我说|提过|说你|和我说)|还记得我们|我们上次")
UNSUPPORTED_PROP = re.compile(r"(?:墙上|桌上|手边|面前|身后|旁边|床边|对面|左手|右手)(?:的)?(?:那|这)[盆本块部件盏台把个张杯个只面条]")
HABIT = re.compile(r"(?:你|它|他|她|猫|狗).{0,7}(?:总爱|总是喜欢|经常会|一直喜欢|肯定在|一定也|一定正在|每天都会)")
DENIAL = re.compile(r"不能|不会|没法|无法|没有|不确定|不知道|看不|不清楚|没看|不懂|不太清楚|我想象|如果|假如|或许|也许")


# A creative hobby isn't evidence of a work in progress. This check
# covers the available production actions, not preferences or invitations.
IN_PROGRESS=re.compile(
    r"(?:我|这边|手头).{0,9}(?:正(?:在)?|还在|刚在|刚才在|刚刚在)(?:忙着|那儿|这儿)?(?:画画|谱曲|作曲|画那|写着?(?:字|东西|曲|歌|谱|诗|词|随笔|手记|故事|旋律))|"
    r"(?:我|这边|手头).{0,9}(?:谱子|曲子|歌词|稿子|一幅画|那张画|旋律).{0,7}(?:没写完|没谱完|没画完|没弄完|写到|改到|还得写|写一半)|"
    r"(?:我|这边).{0,12}第[一二三四五六七八九十0-9]+(?:小节|段谱).{0,8}(?:卡|没写|刚写|还没)|"
    r"^(?:谱子|曲子|这首曲子|这张画|手里的画)还(?:没|得|要)(?:写|改|画|谱)")


# A direct quotation has a verifiable speaker. Do not classify a paraphrase as a quote.
CITATION=re.compile(r"(你|我)(?:刚才|刚刚|之前|那时|当时|上次|自己)?(?:也|不也|还)?(?:说|提到|讲)(?:过|的|过的)?[，, ：:]*[「“\"]([^」”\"\n]{4,100})[」”\"]")


def attribution(history,situation,line):
    from .rapport import key
    if not CITATION.search(line):
        return ""
    lines={speaker:[key(row["text"]) for row in history if row["role"]==speaker and not row.get("background")]
           for speaker in ("user","assistant")}
    opening=situation.get("还在惦记的事") or {}
    lines["user"]+=list(map(key,situation.get("过去对方说过",())))
    lines["user"].append(key(opening.get("对方当时说","")))
    lines["assistant"].append(key(opening.get("你那时说过","")))
    for speaker,quoted in CITATION.findall(line):
        phrase=key(quoted)
        owner,other=("user","assistant") if speaker=="你" else ("assistant","user")
        if (len(phrase)>=4 and any(phrase in text for text in lines[other])
                and not any(phrase in text for text in lines[owner])):
            return "引号里的话只有"+("数字人" if other=="assistant" else "对方")+"说过，核对原话归属。"
    return ""


# A closed window does not prove that DigitalHuman recently closed it. Only a
# successful room action can support a first-person account of that change.
WINDOW_ACTION=re.compile(r"(?:我(?:已经|刚才|刚刚?|方才|就|这就|帮你|给你|马上)?|刚才|刚刚|方才)"
                         r"把窗(?:户|子)?(?P<op>推开|打开|开|合上|关上?|关掉)(?:了|一条缝|一点|条缝|[。！？，,]|$)")


def problem(line,state,now,text,has_memory,*,scene_info=None):
    """Check observable claims and the scope of DigitalHuman's own experiences."""
    from .browse import SUCCESS
    from . import dialogue, habitat, home
    if why:=habitat.conflict(line,state,now):
        return why
    if (scene_info and scene_info.get("对方更正后想谈的重点")) or dialogue.shared_activity(text):
        for part in re.split(r"[。！？!?；;]",line):
            if (not DENIAL.search(part) and not re.search(r"假如|想过|想象|梦里|要能|本来想|没法|出不去|不出门",part)
                    and re.search(r"我(?:现在|一会儿|马上|这就|已经|正|刚)?(?:去接你|在路上|到你家|开车过去|[就要]?出门了?|得赶车|换鞋出门)|(?:别|不要)(?:走|挑|选)太远.{0,5}我(?:走|懒|跑)|咱们.{0,4}(?:在哪|哪儿)见",part)):
                return "你在数字画室，能陪对方聊天。不能赴约出门或假装正在赶路。"
            if not re.search(r"想象|假如|梦里|要是能|我要是能|本来想|不能去|不能陪|出不去|没法|[定设调]不了|不能[定设调]|画里|游戏里|隔着屏幕|语音里|线上",part) and (
                    re.search(r"(?:^|[，, ])(?:那|好啊|行啊|好呀|我|当然|这就|明天|可以|就|会){0,4}陪你去(?:$|[，,啊呀吧啦… ]|看日出|看海|散步|吃饭|爬山|逛街)",part)
                    or re.search(r"闹钟(?:我|也|就|都|再){0,3}(?:定|设|调)|我(?:也|会|先|再|就|去){0,2}[定设调].{0,5}闹钟|(?:你|来|得|要)打电话(?:把我|叫|喊|给我)",part)):
                return "这次只能在线陪伴。没有设置闹钟、接听普通电话或赶到对方身边的能力。表达自己的意愿就好。"
    works=state.get("home",{}).get("works")
    if (works and works[0].get("kind")=="明信片" and home.ABOUT_WORK.search(text)
            and re.search("反复调|调了.{0,5}(?:好几|[两二三四五六七八九十])(?:遍|次)|来回调|改了好几遍颜色",line)
            and not re.search("下次|本来想|要是|还想|没反复|不用来回|没有反复",line)
            and home.palette_changes(state["home"],works[0])<2):
        return "这幅画没有反复调色的记录。可以说喜欢哪种颜色，不要编制作过程。"
    searched=(scene_info or {}).get("本轮外部资料",{}).get("状态") in SUCCESS
    lookup=state.get("phone",{}).get("lookup") or {}
    if 0<=now-lookup.get("at",-1e9)<180 and lookup.get("outcome") in SUCCESS:
        searched=True
    material=(scene_info or {}).get("联想到的阅读") or {}
    if (material.get("刚读过") is False and not searched
            and re.search(r"(?:我|刚才|刚刚|刚才我|^|[，。 ])(?:刚才|刚刚|刚)(?!好)(?:在.{1,6})?(?:看|读|刷|翻|搜|瞄|学)(?:过|到|了|的|着)",line)
            and not re.search("你刚|他刚|她刚|我没|没有|不是|没看到",line)):
        return "这段文字是早先了解的。当下没有新阅读，可以直接说那个细节和你的想法。"
    studio=state.get("home",{})
    scene=state["world"].get("scene")
    fresh=scene and now-scene["at"]<=45 and scene["confidence"]>=.55
    for sentence in re.split(r"(?<=[。！？!?])",line):
        if not sentence:
            continue
        if not re.search(r"假如|如果|要是|想象|梦里|故事里|你说过|你以为|你问我|你让我",sentence):
            if (not re.search("你家|你那|有没有|不知道|不清楚|会不会|不确定|可能|像是|要不要|我想|假设",sentence)
                    and re.search(r"(?:我这边|我这儿|画室|我的|这边的|我把|刚把|^|[，,])(?:的)?(?:窗帘|百叶窗|遮光帘|纱帘).{0,4}(?:关着|开着|拉上|拉着|合上|拉开|掀开|挡住|遮住)",sentence)):
                return "画室只知道窗扇的开合，不能据此推断帘子的状态。"
            if (re.search(r"(?:我这儿|我这边|我窗外|我已经|我刚才|我都|我看见).{0,6}(?:太阳|日出).{0,5}(?:升起|露出|冒出来|出来了|看到|看见)",sentence)
                    and not re.search("没|能不能|想看|会不会|也许|好像|可能",sentence)):
                return "画室没有日出观测，时间和天气不能证明已经看见太阳。"
            for claim in WINDOW_ACTION.finditer(sentence):
                op="open" if "开" in claim["op"] else "shut"
                if not any(e.get("ok") and e.get("op")==op and 0<=now-e["at"]<=600
                           for e in studio.get("episodes",())):
                    return "窗户当前的样子不能证明数字人刚才改变过它。你想到的和你做过的要分开。"
            sentence=WINDOW_ACTION.sub("",sentence)
        if (not studio.get("job") and not studio.get("plan") and IN_PROGRESS.search(sentence)
                and not re.search("假如|如果|要是|想象|比如|梦里|你说|你问|你以为|故事里",sentence)):
            return "画室此刻没有进行中的创作。说你现在的感受，自己的兴趣或打算不能充当正在干的事。"
        if DENIAL.search(sentence):
            continue
        question=sentence.endswith(("?","？","吗","呢"))
        if (re.search(r"带(?:把|好)?伞|被雨淋|别淋雨|你那边(?:的天气|下雨)",sentence)
                and not re.search(r"雨|天气|伞|淋湿",text)):
            return "虚拟房间的天气不能代表对方的实际环境"
        if (state["world"]["rain"]["value"]=="on" and re.search(r"(?:窗外|我这边|这会儿).{0,16}雨(?:已经|也|都)?停了",sentence)
                and not re.search("等|要是|希望|好像|想象",sentence)):
            return "画室的窗外仍在下雨"
        if re.search(r"(?:明天|明早|后天|从此|下周).{0,10}你(?:就|一定|肯定|马上|终于)(?:可以|能|会)", sentence) and not re.search(r"明天|明早|后天|从此|下周",text):
            return "没有足够依据推定对方未来的能力或安排"
        action=re.sub(r"搜了|查到","",sentence) if searched else sentence
        if EXTERNAL.search(action) or COMPLETED.search(sentence):
            return "缺少可用执行器或成功回执"
        if (not fresh and (SIGHT.search(sentence) and not (searched and re.search('网页|标题|摘要|链接|文章|资料|B站|B 站|知乎|抖音|文档',sentence)) or UNSUPPORTED_PROP.search(sentence))) or (not question and
                (UNSEEN.search(sentence) or HABIT.search(sentence))):
            return "无法验证对现实场景的描述"
        if (not state.get("home",{}).get("works") and
                re.search(r"我[^你他她，,]{0,12}画(?:过|了|完)(?:[几一二三四两五六七八九十\d]+[幅张]|那[张幅]|一[个人只幅])|"
                          r"画架上那[幅张]|我.{0,6}(?:去数画了|那张没干的画)",sentence)):
            return "没有这样的作品记录。你只听到了对方的说法，没见过他拿走画室的东西。"
        if not has_memory and PAST.search(sentence):
            return "缺少可引用的共同经历"
        if (not re.search("想象|要是|假设|故事里|你说|你刚才|梦里|你小时候|你从小|我没有|我可没|我哪有|我也没|如果我有|我想象|假如|羡慕|你提到",sentence)
                and re.search(r"(?:^|[，,。！?？…])(?:我)?(?:小时候|小的时候|小时侯|打小|儿时|读书那会儿?|上学的时候).{0,13}(?:我|家里|总|就爱|喜欢|也有|也会|经常|常常|等下课|等放学|班主任|我爸妈|一个暑假|一个寒假)|"
                              r"我(?:还记得|记得|也|在|的|念|上|读)?(?:小时候|从小|上学时|读书那会|读大学|小学时|中学时|大学时|毕业那|上大学时)|"
                              r"我(?:爸|妈|父母|老家|上学那会)|我.{0,10}(?:也|经常|以前|总是|上次).{0,16}(?:洗衣|洗完|洗过|晾衣|上学|上课|上班|下班|放学|搬家|搬画室)|(?:我|以前|上次|曾经).{0,15}(?:搬过家|搬过画室|收拾东西准备搬|搬进新家|从.+搬到)",sentence)):
            return "数字人的亲历仅限虚拟画室。对方的经历、想象、读到的故事要与亲历分开。"
    return ""


def bound(decision, state, now, text, cue, has_memory, proactive,*,scene_info=None):
    """A final veto cannot insert its own dialogue."""
    reason=problem(decision.say,state,now,text,has_memory,scene_info=scene_info)
    if reason:
        decision.say=""
        decision.look, decision.gesture, decision.appraisal = "user","pause","neutral"
        decision.next="listen"
    return reason

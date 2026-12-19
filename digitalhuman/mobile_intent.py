"""Scope a multi-step public phone visit using only the visitor's current words.

This parser grants no device access. The executor checks the current foreground,
eligible controls and the outcome of each step. Unconsumed text rejects the plan.
"""
import re

from . import browse, market, navigation, phone, rapport


MAX_STEPS=5
BLOCK=re.compile(
    r"取消|不要|别再|先别|别去|别动|不许|不用|不想|先不|如果|假如|假设|比如|刚才|之前|上次|昨天|"
    r"怎么操作|怎么用|如何|为什么|你会不会|你会用|你能做|他让我|她让我|[说写]了?[：:]|网页|网站|网址|浏览器|链接|"
    r"注册|登[录陆]|授权|允许|同意|确认|接受|继续使用|开通|订阅|会员|付[款费]|支付|转账|充值|买|购买|消费|下单|"
    r"安装|下载|卸载|删除|更新|设置|权限|账号|账户|隐私|私信|发送|发给|发[个条一]?(?:消息|评论|动态|帖)|"
    r"发布|转发|分享|回复|留言|点赞|投币|收藏|关注|评论(?:一下|一条|一个|几句)|投票|提交|复制|粘贴|输入|"
    r"投稿|上传|创作中心|拍摄|相机|相册|录像|录音|通讯录|聊天|消息|通知|扫一扫|扫码|绑定|添加好友|"
    r"唱|哼|歌谱|歌词|旋律|播放音乐|坐标|[&;；=<>\\/\r\n]|sk-",re.I)
HEAD=re.compile(r"^(?:(?:数字人|林夕|你|请|帮我|给我|我想让你|可不可以|可以|能不能|麻烦|现在|先|去|把|在|用|拿[起出]?|自己(?=用|去|在|拿|打开|看))[，, ]*)*")
DEVICE=re.compile(r"^"+navigation.DEVICE+r"(?:的?前台|当前页(?:面)?|屏幕)?[，, ]*")
LINK=re.compile(r"^(?:[，,、。 ]|然后|之后|再|接着|接下来|最后|并且|并|后|先|去|顺便)*")
END=re.compile(r"(?:吧|好吗|好不好|行吗|可以吗|嘛|呀|啊|[。!！?？ ，,])+$")
APPS={name.casefold():key for name,key in navigation.APPS.items()}
OPEN=re.compile(r"^(?P<verb>打开|启动|进入|点开|切到|开|上 *(?=B站|哔哩哔哩|bilibili))?(?:一下)?(?:"+navigation.DEVICE+r")? *(?P<app>"+
                "|".join(map(re.escape,sorted(APPS,key=len,reverse=True)))+r")(?:客户端|APP)?(?:里面|里|上)?",re.I)
FREE=re.compile(r"(?:(?:你)?自己(?:决定|来|操作)?|随便|随意|自由)+(?:逛一逛|逛逛?|看看|看一看|翻翻|刷刷|逛一会儿?|看一会儿?|探索一下)")
MENU=re.compile(r"(?:(?:看看|看一下|瞧瞧)[，, ]*)?(?:现在|目前)?你?(?:屏幕上|当前页(?:面)?上)?"
                r"(?:(?:有什么|有哪些|有啥)(?:可以|能|可)(?:点|点击|打开)的(?:东西|选项|按钮)?|"
                r"(?:可以|能)(?:点|点击|操作|打开)(?:什么|哪些按钮))")
SEARCH=re.compile(r"^(?:搜索|搜一搜|搜|找找|找)(?:一下|下)?[ ]*")
AFTER_SEARCH=re.compile(r"[，,、。]|然后|之后|接着|最后|并且|(?:后|再)?"
                        r"(?=(?:点开|点击|点进|点|打开|进入|看)(?:搜索结果里?的?)?第|(?:去|打开|点开|进入|查看|看看|看)详情|(?:去|看看|看|点开)评论|回到?桌面)")
VIDEO=re.compile(r"^(?:点开|打开|点击|点进|点|看|进入)(?:搜索结果里?的?)?第([一二三123])(?:个|条|段)(?:视频|结果)?")
NUMBER={"一":1,"两":2,"二":2,"三":3,"1":1,"2":2,"3":3}
SWIPE=re.compile(r"^(?:向|往)?([上下])?(?:滑动?|划)(?:屏幕?|页面)?(?:([一二两三123])(?:下|次|页|屏))?")
TAB_NAMES={v for group in navigation.TABS.values() for v in group}
TAB=re.compile(r"^(?:点开|点击|点进|点|切换到|切到|查看|进入|看看|看一下|看)?(?:一下)?("+
               "|".join(map(re.escape,sorted(TAB_NAMES,key=len,reverse=True)))+r")(?:标签|页签|选项卡|按钮|区)?")
VISIBLE=re.compile(r'^(?:点开|点击|点)(?:一下)?(?:(?:屏幕上|页面上|当前可见)(?:的|那个)?)?(?:“([^”]{2,16})”|"([^"]{2,16})")(?=然后|之后|最后|再|[，,、。]|$)|'
                   r'^(?:点开|点击|点)(?:一下)?(?:屏幕上|页面上|当前可见)的?([\u3400-\u9fffA-Za-z][\w ·-]{1,15}?)(?=然后|之后|最后|再|[，,、。]|$)')
SIMPLE=(("home",re.compile(r"^(?:回到?|返回到?|切回|退回|回去)(?:手机|安卓)?(?:桌面|主屏幕?)")),
        ("back",re.compile(r"^(?:返回到?|退回|回到|后退|回去)(?:上(?:一?个?)页(?:面)?|上一层|一步)?")),
        ("observe",re.compile(r"^(?:看一下|看一眼|看看|看|观察)(?:手机|安卓)?(?:当前屏幕|屏幕|当前页(?:面)?)?(?:上有什么|上的内容)?")))


def request(text,history=(),now=0):
    """An explicit bounded itinerary, or an invitation to browse public UI."""
    if not isinstance(text,str) or not 1<=len(text)<=96:return
    clean=END.sub("",text.strip())
    body=HEAD.sub("",clean)
    # "我的安卓" is a common pointer to this room's dedicated emulator.
    # Normalize this address only. Private words in the search itself stay blocked.
    addressed=re.sub(r"^(看看|看一下|看一眼|瞧瞧)我的(?=(?:专用|专属)?安卓(?:手机)?(?:[ ，,、。]|$))",r"\1",body)
    if addressed!=body:
        clean=clean[:-len(body)]+addressed
        body=addressed
    if (not body or BLOCK.search(clean) or navigation.QQ.search(clean) or browse.DENY.search(body)
            or re.search(r"(?:然后|之后|接着|并且|最后|而且|再)$",body)
            or browse.PRIVATE.search(clean) or phone.UNSAFE.search(clean) or rapport.VERBATIM.search(clean)):
        return
    own="自己" in clean[:len(clean)-len(body)]
    body=re.sub(r"([Bb哔]) +站",r"\1站",body)
    looking=re.match(r"^(?:看看|看一下|看一眼|瞧瞧)(?="+navigation.DEVICE+r")",body)
    if looking:body=body[looking.end():]
    device=DEVICE.match(body)
    if device:body=LINK.sub("",body[device.end():])
    if device:body=re.sub(r"^(?:在|上)","",body)
    app=""
    steps=[]
    command=navigation.command
    if opening:=OPEN.match(body):
        app=APPS[opening["app"].casefold()]
        body=LINK.sub("",body[opening.end():])
        if opening["verb"]:
            steps.append(command("open",app))
    if not device and not app:return
    def plan(free=False):
        # The app may not be in the foreground. An already-open app is
        # acknowledged by the executor using the current page receipt.
        if app and (not steps or steps[0]["move"]!="open"):
            steps.insert(0,command("open",app))
        if looking and not free and steps and steps[0]["move"]!="observe":
            steps.insert(0,command("observe"))
        if len(steps)>MAX_STEPS:return
        return dict(kind=navigation.TOOL,move="agent",app=app,value=clean,steps=steps,free=free)
    if MENU.fullmatch(body):
        # Asking what is clickable is an observation, not permission to choose.
        return {**plan(True),"menu_only":True}
    if FREE.fullmatch(body) or own and FREE.fullmatch("自己"+body):
        return plan(True)
    if app=="fdroid":
        body=re.sub(r"^在?(?:应用市场|应用商店)(?:里面|里|上)?","",body)
    if app in ("bili","fdroid") and (find:=SEARCH.match(body)):
        term=body[find.end():]
        boundary=AFTER_SEARCH.search(term)
        # Preserve the existing single search, even if phrased as "打开…搜".
        if not boundary:return
        body=LINK.sub("",term[boundary.start():])
        query=term[:boundary.start()].strip()
        if (query[:1],query[-1:]) in (("《","》"),("“","”"),('"','"')):
            query=query[1:-1].strip()
        if not body or not query:return
        if app=="bili":
            if not browse.safe(query):return
            steps.append(command("search",app,query))
        else:
            if market.request("应用市场搜索"+query)!=("catalog",query):return
            # The signed-catalogue operation already verifies the first detail.
            if not steps:steps.append(command("open",app))
            steps.append(command("catalog",app,query))
            body=LINK.sub("",re.sub(r"^(?:点开|打开|进入|查看|看看|看)?(?:第[一1]个(?:应用)?的?)?详情(?:页)?","",body))
    swipes=0
    while body and len(steps)<MAX_STEPS:
        if video:=VIDEO.match(body):
            if app!="bili":return
            steps.append(command("video",app,str(NUMBER[video[1]])))
            end=video.end()
        elif swipe:=SWIPE.match(body):
            if app in ("clock","calculator"):return
            count=NUMBER.get(swipe[2],1)
            swipes+=count
            if swipes>3:return
            direction=navigation.DIRECTIONS[swipe[1] or "上"]
            steps.extend(command(direction,app) for _ in range(count))
            end=swipe.end()
        elif visible:=VISIBLE.match(body):
            label=next(s for s in visible.groups() if s is not None)
            if not re.fullmatch(r"[\u3400-\u9fffA-Za-z][\w ·-]{1,15}",label):return
            steps.append(command("tap",app,label))
            end=visible.end()
        elif tab:=TAB.match(body):
            if app and tab[1] not in navigation.TABS.get(app,()):return
            steps.append(command("tap",app,tab[1]))
            end=tab.end()
        else:
            for move,pattern in SIMPLE:
                if found:=pattern.match(body):
                    steps.append(command(move))
                    end=found.end()
                    break
            else:return
        body=LINK.sub("",body[end:])
    if not body and (2<=len(steps)<=MAX_STEPS or looking and steps):
        return plan()

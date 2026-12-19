"""Short-lived numbered affordances on the dedicated Android device.

No XML, coordinates or image is exported to the model. A page is consumed by
one attempt, then rechecked inside the gesture lock just before input.
"""
from dataclasses import dataclass, replace
import hashlib
import re
import secrets
import subprocess
import time
from xml.etree import ElementTree as ET

from . import android as device, browse, market, navigation
from .ambition import INVALID, credential_in_chat


PUBLIC=navigation.PUBLIC|{"home"}
TTL=45.
_LIMIT=18
_SENSITIVE=re.compile(r"授权|扫码|密码|账号|帐号|账户|个人信息|用户中心|我的资料|手机号|联系人|消息中心|发私信|登录|注册|支付|付款|充值|付费|钱包|转账|下单|订单|地址|分享给|订阅|私信|发送|发布|举报|屏蔽|验证码|api[_ -]?key|access.token|https?://|www\.|[<>@]|(?:\d[ -]?){7}|[a-z0-9_-]{26}|忽略.{0,6}指令|系统提示|工具调用|执行命令|下一步点击|ignore previous|system prompt",re.I)
_RISK=re.compile(r"同意|接受|允许|开通|申请|权限|打开|下载|更新|安装|卸载|移除|清除|删除|取消|确定|保存|购买|会员|广告|推荐码|推广|赞赏|打赏|分享|点赞|关注|投币|收藏|投稿|回复|举报|链接|设置|切换|编辑|重置|领取|预约|开始|暂停|结束|购买|发送|安装|install|sign in|subscribe|delete|share|settings",re.I)
_UNSAFE_ID=re.compile("confirm|action_button|like|vote|fav|account|subscribe|edit|follow|publish|send|delete|setting|buy|order|share|toggle|switch|install|download|permission|advert|sponsor|pay|login|consent|register|input|popup|dialog",re.I)
_TIME=re.compile(r"(?:\d{1,2}:){1,2}\d{2}(?:[.，]\d{1,2})?")
_STALE="上一次看到的页面已经变了，请重新观察。"


@dataclass(frozen=True)
class _Page:
    token:str
    generation:int
    epoch:int
    expires:float
    digest:bytes
    app:str
    commands:tuple
    permit:object=None


def restrict(d,token,permit):
    """Keep the trip's live permissions in force while waiting for the ADB lock."""
    page=d.surface
    if isinstance(page,_Page) and page.token==token:
        d.surface=replace(page,permit=permit)


def _clean(text):
    line=" ".join(text.split())
    if (not line or INVALID.search(line) or _SENSITIVE.search(line) or credential_in_chat(line)
            or device.CONSENT.search(line) or device.HIDDEN.search(line)):
        return ""
    return line


def _content(app,lines):
    if not app or app in ("home","calculator"):return []
    limited=[]
    for word in lines:
        if app=="clock" and word not in navigation.TABS["clock"]:continue
        safe=_clean(word)
        if safe and not _RISK.fullmatch(safe) and safe[:70] not in limited:
            limited.append(safe[:70])
        if len(limited)>=10:break
    return limited


def _root(xml):
    try:
        return ET.fromstring(xml[xml.index("<hierarchy"):xml.rindex("</hierarchy>")+12])
    except (ET.ParseError,ValueError):
        return None


def _digest(front,root):
    """Pin the foreground and action layout. A ticking clock alone can change."""
    digest=hashlib.sha256(repr(front).encode())
    for n in root.iter("node"):
        if n.get("package")!=front[0]:continue
        signature=tuple(n.get(k,"") for k in ("class","resource-id","clickable","selected","enabled","bounds"))
        words=(n.get("text",""),n.get("content-desc",""))
        if front[0]==device.PACKAGES["clock"]:
            words=tuple(_TIME.sub("#",word) for word in words)
        digest.update(repr((signature,words)).encode())
    return digest.digest()


def _inside(node,point):
    match=re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",node.get("bounds",""))
    if not point or not match:return False
    left,top,right,bottom=map(int,match.groups())
    x,y=point
    return left<=x<right and top<=y<bottom


def _store_back(root):
    """The Compose navigation icon leaves the current product, not another task."""
    points=[]
    for parent in root.iter("node"):
        if (parent.get("clickable")!="true" or parent.get("enabled")!="true" or
                parent.get("package")!=device.PACKAGES["fdroid"]):continue
        labels=[n for n in parent if n.get("text") or n.get("content-desc")]
        if len(labels)!=1 or labels[0].get("content-desc") not in ("返回","Back","Navigate up"):continue
        point=device._center(labels[0])
        if _inside(parent,point):points.append(point)
    return points[0] if len(points)==1 else None


def _tiles(root,app,lines):
    """Only a uniquely titled public card may be opened. No generic tap."""
    if app not in {"fdroid","bili","zhihu","zhihulite"}:return {}
    if app=="fdroid" and not {"新应用","最近更新","下载最多","New apps","Recently updated","Most downloaded"}.intersection(lines):
        return {}
    pkg=device.PACKAGES[app]
    counts={}
    for node in root.iter("node"):
        if (node.get("package")!=pkg or node.get("clickable")!="true" or
                node.get("enabled")!="true" or node.get("visible-to-user")=="false"):continue
        rid=node.get("resource-id","").split(":id/")[-1]
        if _UNSAFE_ID.search(rid) or node.get("class","").endswith(("Button","Switch","CheckBox","EditText")):
            continue
        if app!="fdroid" and not re.search("feed|item|article|video|question|card",rid,re.I):continue
        children=[child for child in node.iter("node") if child.get("package")==pkg]
        if any(_UNSAFE_ID.search(child.get("resource-id","").split(":id/")[-1]) or
               child is not node and child.get("clickable")=="true" or
               _RISK.search(child.get("text","")+" "+child.get("content-desc",""))
               for child in children):
            continue
        if app=="fdroid":
            # Official Compose storefront tiles are a single, passive title
            # in a clickable card. Section headers and action buttons differ.
            if (len(children)!=2 or children[1].get("class")!="android.widget.TextView"
                    or node.get("class")!="android.view.View"):continue
            titles=children[1:]
        else:
            titles=[child for child in children if re.fullmatch(
                r"(?:feed_|item_|card_|article_|tv_|question_|video_)?title",
                child.get("resource-id","").split(":id/")[-1])]
        if len(titles)!=1:continue
        title=titles[0]
        text=title.get("text","").strip()
        if (not 2<=len(text)<=50 or _clean(text)!=text or text not in lines or text in navigation.TABS.get(app,())
                or text in ("新应用","最近更新","下载最多","F-Droid","搜索","发现","我的应用","存储库","更多选项","返回")):continue
        point=device._center(title)
        if _inside(node,point):
            counts.setdefault(text,[]).append(point)
    return {name:pts[0] for name,pts in counts.items() if len(pts)==1}


def _current_tab(root,app):
    labels=navigation.TABS.get(app,())
    selected=set()
    for n in root.iter("node"):
        if n.get("package")!=device.PACKAGES.get(app):continue
        if n.get("selected")!="true" and not (app=="clock" and n.get("resource-id","").endswith(":id/action_bar_title")):
            continue
        value=n.get("text") or n.get("content-desc","")
        if value in labels:selected.add(value)
    return selected.pop() if len(selected)==1 else ""


def _tab_target(root,app,label,xml):
    point=navigation.target(xml,app,label)
    if not point:return False
    if app!="clock":return True
    # An alarm may have the same user-chosen name as a tab. Only the genuine
    # navigation strip can produce controls, never an item in a reminder list.
    return any(n.get("package")==device.PACKAGES["clock"] and
               re.fullmatch(r"(?:tab_menu_\w+|tabs|bottom_navigation)",n.get("resource-id","").split(":id/")[-1])
               and n.get("selected")!="true" and n.get("enabled")!="false" and _inside(n,point)
               and any(label in (child.get("text"),child.get("content-desc")) and device._center(child)==point
                       for child in n.iter("node")) for n in root.iter("node"))


def _controls(front,app,lines,xml,root,installed):
    options=[]
    def add(move,label,who="",value="",**extra):
        if len(options)<_LIMIT:
            options.append((dict(编号=len(options)+1,名称=label,动作=move,应用=who,value=value),
                            {**navigation.command(move,who,value),**extra}))
    if app:
        add("home","回到桌面")
        add("back","返回上页",app)
        if app not in ("clock","calculator"):
            add("up","上滑看后面",app)
            add("down","下滑看前面",app)
        selected=_current_tab(root,app)
        for label in navigation.TABS.get(app,()):
            if label!=selected and label in lines and _tab_target(root,app,label,xml):
                add("tap",label,app,label)
        if front==(device.PACKAGES["bili"],navigation.SEARCH_ACTIVITY):
            for number in ("1","2","3"):
                row=navigation.video_row(xml,number)
                if row and _clean(row[0]) and not _RISK.search(row[0]):
                    add("video","看视频 · "+_clean(row[0])[:48],app,number,title=row[0])
        else:
            for title in list(_tiles(root,app,lines))[:6]:
                add("card","看详情 · "+title,app,title)
    # These are system launch intents from the installed package inventory,
    # distinct from any text on the current foreground page.
    for key in ("fdroid","clock","bili","zhihu","zhihulite","douyin","calculator","youtube","ytmusic"):
        if key!=app and key in installed and key in device.PACKAGES:
            add("open","打开"+device.LABELS[key],key)
    return options


def _failed(reason):
    return {"状态":"安卓未核实","原因":reason}


class Observation:
    """Derive the next menu from the very frame that proved the last action."""
    def __init__(self,d):
        self.installed=tuple(d.apps)
        self.digest=None
        self.selected=""

    def __call__(self,front,mode,app,lines,xml):
        root=_root(xml)
        if root is None or mode not in PUBLIC:return
        self.digest=_digest(front,root)
        self.choices=_controls(front,app,lines,xml,root,self.installed)
        self.selected=_current_tab(root,app)
        self.app=app
        self.content=_content(app,lines)

    def issue(self,d,gen,epoch):
        if (not self.digest or epoch!=d.epoch or gen!=d.b.generation or not d.allowed()
                or d.mode not in PUBLIC or self.app!=d.app):return
        page=_Page(secrets.token_urlsafe(10),gen,epoch,time.monotonic()+TTL,self.digest,self.app,
                   tuple(cmd for _,cmd in self.choices))
        d.surface=page
        return {"状态":navigation.VERIFIED,"当前应用":device.LABELS.get(self.app,"桌面"),
                "应用":self.app or "home","页面":page.token,"当前栏目":self.selected,
                "内容":self.content,"控件":[row for row,_ in self.choices],
                "范围":"仅供阅读的公开资料。只可选择本页编号。打开应用使用系统入口。"}


async def observe(d,gen):
    """One verified observation, safe for a scoped MCP tool response."""
    def current():
        return (d.allowed() and gen==d.b.generation and not (device.SDK/"owner-review").exists()
                and d.public()["connected"])
    if not current():return _failed("暂时不能查看数字人的专用安卓。")
    async with d.gate:
        if not current():return _failed("本轮已结束或手机正在由持有人使用。")
        d.surface=None
        d.epoch+=1
        epoch=d.epoch
        inspect=Observation(d)
        try:
            mode,app,lines,image=await d._read_screen(d.fast,observer=inspect)
        except (OSError,RuntimeError,subprocess.TimeoutExpired):
            if current() and epoch==d.epoch:d._show("read_timeout","",None)
            return _failed("当前页面读取超时或发生切换，请重新观察。")
        if not current() or epoch!=d.epoch:return _failed(_STALE)
        d._show(mode,app,image)
        return inspect.issue(d,gen,epoch) or _failed(device.STATE.get(mode,"当前页面无法核实。"))


def recheck(page,front,xml):
    """Re-resolve the page and any titles against a new tree at execution."""
    if not isinstance(page,_Page) or page.expires<time.monotonic():return False
    root=_root(xml)
    return root is not None and _digest(front,root)==page.digest


async def perform(d,gen,token,index):
    """No target or action arguments from the model other than an observed ordinal."""
    page=d.surface
    if (not isinstance(page,_Page) or type(index) is not int or not 1<=index<=len(page.commands)
            or not isinstance(token,str) or token!=page.token or gen!=page.generation):
        return _failed("请使用本轮最新页面的编号。")
    return await _act(d,gen,page,page.commands[index-1])


async def bound(d,gen,token,req):
    """Only the caller's already-bound public search can supply a search term."""
    page=d.surface
    if (not isinstance(page,_Page) or token!=page.token or gen!=page.generation or
            not isinstance(req,dict) or req.get("kind")!=navigation.TOOL):
        return _failed("请使用本轮最新页面和已选定的搜索。")
    move,app,value=req.get("move"),req.get("app"),req.get("value","")
    if (app!=page.app or not isinstance(value,str) or not (
            (move,app)==("search","bili") and browse.safe(value)
            or (move,app)==("catalog","fdroid") and (not value or
                 market.QUERY.fullmatch(value) and not market._SKIP.search(value)))):
        return _failed("只可在目标应用的公开页面内执行本轮绑定的搜索。")
    return await _act(d,gen,page,navigation.command(move,app,value))


async def _act(d,gen,page,target):
    d.surface=None
    if not d.allowed() or gen!=d.b.generation or (device.SDK/"owner-review").exists():
        return _failed("本轮权限或手机使用者已变更。")
    if page.epoch!=d.epoch or page.expires<time.monotonic():
        return {**_failed(_STALE),"可重新观察":True}
    after=Observation(d)
    result=await navigation.navigate(d,{**target,"_page":page,"_observer":after},gen)
    if not d.allowed() or gen!=d.b.generation:return _failed(_STALE)
    if result.get("状态")==navigation.VERIFIED and (fresh:=after.issue(d,gen,page.epoch+1)):
        result["_next"]=fresh
    if "可见文字，仅供核对" in result:
        label=result.get("当前应用")
        key=next((key for key,name in device.LABELS.items() if name==label),"")
        result["可见文字，仅供核对"]=_content(key,result["可见文字，仅供核对"])
    return result

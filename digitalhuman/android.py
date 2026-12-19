"""Read-only, opt-in view of the project's named Android emulator.

No implicit first device, user-provided shell commands, account data or
arbitrary intent URLs. Control is limited to navigation in the public apps.
"""
import asyncio
import base64
import binascii
import io
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import threading
import time
from xml.etree import ElementTree as ET

from .config import ROOT
from . import reading

SDK=ROOT/"var"/"android-runtime"
AVD="DigitalHuman"
AVDS={30:AVD,34:"DigitalHuman14"}
PORT=5562
SERIAL=f"emulator-{PORT}"
ADB=SDK/"platform-tools"/"adb.exe"
FRAMECHECK="cn.digitalhuman.framecheck"
EMULATOR=SDK/"emulator"/"emulator.exe"
PACKAGES={"bili":"tv.danmaku.bili","zhihu":"com.zhihu.android","zhihulite":"com.zhihu.android.lite","douyin":"com.ss.android.ugc.aweme.mobile","reader":"cn.digitalhuman.reader"}
LABELS={"bili":"哔哩哔哩","zhihu":"知乎","zhihulite":"知乎极速版","douyin":"抖音","reader":"安卓网页"}
INSTALLABLE=tuple(PACKAGES)
PACKAGES.update(fdroid="org.fdroid.fdroid",clock="com.google.android.deskclock",calculator="com.google.android.calculator",
                youtube="com.google.android.youtube",ytmusic="com.google.android.apps.youtube.music")
LABELS.update(fdroid="F-Droid",clock="时钟",calculator="计算器",youtube="YouTube",ytmusic="YouTube Music")
# Installation evidence is not permission to expose account, store or chat screens.
INVENTORY={"play":"com.android.vending","qq":"com.tencent.mobileqq","wechat":"com.tencent.mm"}
LABELS.update(play="Google Play",qq="QQ",wechat="微信")
HOME={"com.google.android.apps.nexuslauncher","com.android.launcher3","com.google.android.apps.launcher"}
HIDDEN=re.compile("登录|注册|支付|二维码|授权|手机号|钱包|短信|验证码|聊天|私信|输入密码|人脸识别|绑定账号|实名|password|verification code|sign in|log in|register|inbox|payment|QR code",re.I)
CONSENT=re.compile("用户协议|隐私政策|隐私保护|隐私指引|隐私权限|服务协议|同意并继续|同意并使用|授权同意|青少年模式|未成年人模式|隐私条款|隐私提示|个人信息保护|同意并|用户服务条款|Privacy (?:Policy|Notice|Statement)|User Agreement|Agree (?:and|&) continue|terms of (?:service|use)",re.I)
FOREGROUND=re.compile(r"mCurrentFocus=Window\{[^ }\r\n]+ u\d+ ([a-zA-Z0-9_.]+)/([a-zA-Z0-9_.$]+)")
FAULT_WINDOW=re.compile(r"mCurrentFocus=(Window\{[0-9a-f]+ u0 Application (?:Not Responding|Error): ([a-zA-Z0-9_.]+)\})")
FOCUSED_APP=re.compile(r"mFocusedApp=ActivityRecord\{\S+ u0 ([a-zA-Z0-9_.]+)/([a-zA-Z0-9_.$]+)")
SENSITIVE_SCREEN=re.compile("login|register|passport|profile|wallet|messag|chat|account|payment|qrcode|verification|password|comment",re.I)
VISIBLE={"home","consent","choice","public","discussion","preview","no_replies","page_error"}


def env():
    safe={key:val for key,val in os.environ.items()
          if not any(x in key.upper() for x in ("API_KEY","TOKEN","SECRET","PASSWORD","DEEPSEEK","DIGITALHUMAN_","ADB_","ANDROID_"))}
    # A launched AVD can outlive the terminal's loopback HTTP relay by days.
    # Don't pin all guest TCP to such a relay. Keep explicitly configured
    # persistent Windows proxies, as well as non-loopback proxy settings.
    for key,value in list(safe.items()):
        if key.upper() not in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY"):
            continue
        if not re.match(r"^(?:[a-z0-9]+://)?(?:127\.0\.0\.1|localhost|\[::1\]):\d+/?$",value,re.I):
            continue
        if sys.platform=="win32":
            import winreg
            declared=False
            for root,branch in ((winreg.HKEY_CURRENT_USER,"Environment"),
                    (winreg.HKEY_LOCAL_MACHINE,r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
                try:
                    with winreg.OpenKey(root,branch) as handle:
                        declared |= winreg.QueryValueEx(handle,key)[0]==value
                except OSError:
                    continue
            if declared:continue
        safe.pop(key)
    safe.update(ANDROID_HOME=str(SDK),ANDROID_SDK_ROOT=str(SDK),ANDROID_USER_HOME=str(SDK/"user"),
                ANDROID_EMULATOR_HOME=str(SDK/"user"), ANDROID_AVD_HOME=str(SDK/"avd"))
    safe["PATH"]=str(ADB.parent)+os.pathsep+safe.get("PATH","")
    return safe


def run(*args,timeout=7):
    proc=subprocess.run([ADB,*args],env=env(),stdin=subprocess.DEVNULL,capture_output=True,timeout=timeout,
                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if proc.returncode:
        raise RuntimeError("ADB 未连接项目的安卓设备" if not proc.stderr else proc.stderr.decode("utf-8","replace").strip()[-156:])
    return proc.stdout


def adb(*args,timeout=7):
    return run("-s",SERIAL,*args,timeout=timeout)

def shell(*args,timeout=7):
    return adb("shell",*args,timeout=timeout).decode("utf-8","replace").strip()


def device_name():
    if not ADB.is_file():
        return ""
    serials=run("devices",timeout=5).decode("utf8","replace").splitlines()
    if not any(row.split()==[SERIAL,"device"] for row in serials):
        return ""
    name=shell("getprop","ro.boot.qemu.avd_name") or shell("getprop","ro.kernel.qemu.avd_name")
    if not name:
        names=adb("emu","avd","name").decode("utf8","replace").splitlines()
        name=names[0] if names else ""
    return name if name in AVDS.values() else ""


def owned():
    return bool(device_name())

def _foreground(display):
    # Never use the activity behind an overlay as permission to read pixels.
    line=next((s.strip() for s in display.splitlines() if s.strip().startswith("mCurrentFocus=")),"")
    match=FOREGROUND.match(line)
    if match:
        return match.groups()
    fault=FAULT_WINDOW.fullmatch(line)
    if not fault:
        return "",""
    activity=FOCUSED_APP.search(display)
    if activity and activity[1]==fault[2] and not SENSITIVE_SCREEN.search(activity[2]):
        for app in INSTALLABLE:
            if PACKAGES[app]==fault[2]:
                return "","fault/"+app
    return "","fault/"


def focus():
    return _foreground(shell("dumpsys","window","displays",timeout=6))


def close_frozen_app(app,active):
    """Only a matching Android system error over a known public app on DigitalHuman14."""
    if app not in INSTALLABLE or not active() or device_name()!=AVDS[34]:
        return False
    display=shell("dumpsys","window","displays",timeout=6)
    if _foreground(display)!=("","fault/"+app):
        return False
    # A window title alone can be chosen by an app. Match the exact window
    # token, system UID and package before acting. Never click dialog buttons.
    window=FAULT_WINDOW.search(display)[1]
    blocks=re.split(r"(?m)^\s*Window #\d+ ",shell("dumpsys","window","windows",timeout=6))
    if not any(block.startswith(window+":") and
               re.search(r"\bmOwnerUid=1000\b[^\n]*\bpackage=android\b",block) for block in blocks):
        return False
    current=shell("dumpsys","window","displays",timeout=6)
    if (_foreground(current)!=("","fault/"+app) or "mCurrentFocus="+window not in current
            or not active() or (SDK/"owner-review").exists()):
        return False
    shell("am","force-stop","--user","0",PACKAGES[app],timeout=8)
    return True


# In an embedded Zhihu article, a WebView image without alt text can expose
# its CDN name as visible text. Hex digests can contain 11 consecutive digits.
# Never treat a bare number, form control or ordinary label as an asset name.
_ZHIHU_IMAGE=re.compile(r"v2-[0-9a-f]{32}_(?:[0-9]{2,5}w|hd|[brxs])(?:\.(?:webp|png|jpe?g))?",re.I)


def _zhihu_article(root):
    # Match only the reader's own address label, not content supplied by HTML.
    pending=[root]
    while pending:
        node=pending.pop()
        if node.get("class")=="android.webkit.WebView":continue
        if (node.get("package")==PACKAGES["reader"] and node.get("class")=="android.widget.TextView"
                and node.get("text","").split()==["公开网页","zhuanlan.zhihu.com"]):
            return True
        pending.extend(node)
    return False


def inspect_tree(xml,package):
    """Return the foreground privacy category and visible strings, never field values."""
    first=xml.find("<hierarchy")
    end=xml.rfind("</hierarchy>")
    if first<0 or end<0 or len(xml)>1800000:
        return "unreadable",[]
    try:
        tree=ET.fromstring(xml[first:end+len("</hierarchy>")])
    except ET.ParseError:
        return "unreadable",[]
    strings=[]
    zhihu=package==PACKAGES["reader"] and _zhihu_article(tree)
    seen=False
    for node in tree.iter("node"):
        attr=node.attrib
        if attr.get("package") not in (package,"com.android.systemui","android"):
            return "private",[]
        if attr.get("password")=="true" or "EditText" in attr.get("class","") and attr.get("focused")=="true":
            return "private",[]
        # Accessibility can include unloaded and off-screen WebView children.
        bounds=re.fullmatch(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]",attr.get("bounds",""))
        if bounds and (int(bounds[3])<=max(0,int(bounds[1])) or int(bounds[4])<=max(0,int(bounds[2]))):
            continue
        if attr.get("package")=="com.android.systemui":
            continue
        if attr.get("package")==package:
            seen=True
        for key in ("text","content-desc"):
            value=attr.get(key,"").strip()
            if (zhihu and attr.get("package")==package and attr.get("class")=="android.widget.Image"
                    and attr.get("clickable")!="true" and _ZHIHU_IMAGE.fullmatch(value)):
                continue
            if value:
                strings.append(value[:180])
    if not seen:
        return "unreadable",[]
    # A single non-interactive footer advertises more comments behind login.
    # Only ignore that exact footer on the selected public video tab. All other
    # sign-in, payment and privacy surfaces still suppress the entire capture.
    preview=package==PACKAGES["bili"] and _public_excerpt(tree)
    if preview and not any(e.get("clickable")=="true" and _MORE in (e.get("text"),e.get("content-desc"))
                           for e in tree.iter("node")):
        strings=[s for s in strings if s!=_MORE]
    text="\n".join(strings)
    if re.search(r"验证码|输入密码|(?:\d[ -]?){11}|扫一扫登录|私信内容|收件箱|本机号码|[a-z0-9_.+-]+@[a-z0-9_.-]+|password|verification code|phone number",text,re.I):
        return "private",[]
    if re.search("青少年模式|未成年人模式",text):
        return "choice",[]
    failed=bool(re.search("请检查网络|网络异常|网络错误|当前无网络|网络开小差|无法连接服务器|网页无法打开|网页无法加载|net::ERR_|页面未载入|加载失败|网络连接失败|服务器无法访问|[Nn]etwork [Ee]rror",text))
    if CONSENT.search(text):
        # A product page footer links to the policy. Only report the verified
        # native address and WebView title. Real consent controls remain blocked.
        if (package==PACKAGES["reader"] and not re.search("同意|接受|允许|授权|登录|注册|账号|用户协议|服务协议",text)
                and not CONSENT.search(text.replace("隐私政策披露",""))
                and any(n.get("class")=="android.widget.TextView" and n.get("text","").split()==["公开网页","im.qq.com"]
                        and n.get("package")==package for n in tree.iter("node"))
                and any(n.get("class")=="android.webkit.WebView" and n.get("text","").startswith("QQ-")
                        and n.get("package")==package for n in tree.iter("node"))):
            if failed:return "page_error",[]
            # A title can appear before the remote scripts have rendered the page.
            visible=any(re.fullmatch(r"Android\s*版下载",t) for t in strings)
            return "public",["公开网页 im.qq.com","QQ"]+(["Android 版下载"] if visible else [])
        return "consent",[]
    if HIDDEN.search(text) and any(HIDDEN.search(t) and (len(t)<20 or not re.search("聊天",t) or HIDDEN.search(t.replace("聊天",""))) for t in strings):
        return "private",[]
    if failed:
        return "page_error",[]
    if package==PACKAGES["fdroid"]:
        # Only the public catalogue and product pages are part of DigitalHuman's
        # market. Settings, custom repositories and installed lists stay out.
        shop=("F-Droid" in strings and any(t in strings for t in (
            "新应用","最近更新","下载最多","New apps","Recently updated","Most downloaded")))
        detail=(any(t in strings for t in ("分享","Share")) and
                any(t in strings for t in ("返回","Back","Navigate up")) and
                any(t.startswith(("上次更新","作者：","Last updated","Author","By ","版本","Versions")) for t in strings))
        if not (shop or detail):
            return "private",[]
    if package in HOME:
        return "home",[]
    if not strings:
        return "unreadable",[]
    if preview:
        return "discussion",reading.Text(public_reactions(comment_lines(tree)[0]),tree,package)
    if (package==PACKAGES["bili"] and "期待你的留言，立即评论" in strings and
            any(t.get("text")=="评论" and t.get("selected")=="true" for t in _bili_tabs(tree))):
        return "no_replies",[]
    return "public",reading.Text(list(dict.fromkeys(strings))[:60],tree,package)


def page_tree(package):
    # The stock tool waits for idle and can time out indefinitely on a video
    # feed. The optional SDK test targets itself, never the third-party APK.
    if package==PACKAGES["douyin"]:
        component=FRAMECHECK+"/.FrameCheck"
        installed=shell("pm","list","instrumentation",FRAMECHECK)
        if f"instrumentation:{component} (target={FRAMECHECK})" in installed.splitlines():
            reply=shell("am","instrument","-w","-r",component,timeout=5)
            found=re.findall(r"^INSTRUMENTATION_RESULT: digitalhuman_view=([^\r\n]+)",reply,re.M)
            if len(found)!=1 or not reply.endswith("INSTRUMENTATION_CODE: -1"):
                return "unreadable",""
            if found[0] in ("private","changing","unreadable"):
                return found[0],""
            try:
                data=base64.b64decode(found[0],validate=True)
                if len(data)>131072:
                    return "unreadable",""
                return "",data.decode("utf8")
            except (binascii.Error,UnicodeDecodeError):
                return "unreadable",""
    return "",shell("-tt","uiautomator","dump","--compressed","/dev/tty",timeout=7)


def _tree_payload(encoded):
    if encoded in (b"private",b"changing",b"unreadable",b"unsupported"):
        return encoded.decode(),""
    try:
        raw=base64.b64decode(encoded,validate=True)
        if len(raw)>131072:
            return "unreadable",""
        xml=raw.decode("utf8")
    except (binascii.Error,UnicodeDecodeError):
        return "unreadable",""
    return "",xml


def dynamic_page(package):
    if package not in PACKAGES.values() and package not in HOME:
        return "private",""
    result=shell("am","instrument","-w","-r","-e","page",package,"-e","single","yes",
                 FRAMECHECK+"/.Preview",timeout=5)
    found=re.findall(r"^INSTRUMENTATION_STATUS: digitalhuman_view=([^\r\n]+)",result,re.M)
    if len(found)!=1 or not result.endswith("INSTRUMENTATION_CODE: -1"):
        return "unreadable",""
    # The project WebView can expose more than 700 accessibility nodes or
    # 128 KiB. Reacquire a complete tree, never approve a partial snapshot.
    if (found[0]=="unreadable" and package==PACKAGES["reader"] and owned()
            and not (SDK/"owner-review").exists() and focus()[0]==package):
        return page_tree(package)
    return _tree_payload(found[0].encode())


def _preview_tree(encoded,package,*,layout=False):
    blocked,xml=_tree_payload(encoded)
    mode,lines=(blocked,[]) if blocked else inspect_tree(xml,package)
    if mode=="discussion" and _MORE in xml:mode="preview"
    return (mode,lines) if layout else mode


def _preview_pixels():
    # Android 14 screencap on this AVD produces a 16-byte header and packed RGBA.
    # Compress on the host so QEMU doesn't have to encode a full PNG on each tick.
    from PIL import Image
    raw=adb("exec-out","screencap",timeout=3)
    if len(raw)<16:
        return None
    w,h,fmt,_=struct.unpack_from("<4I",raw)
    if fmt!=1 or not 0<w*h<=2500000 or len(raw)!=16+4*w*h:
        return None
    stream=io.BytesIO()
    Image.frombytes("RGBA",(w,h),raw[16:]).convert("RGB").save(stream,"JPEG",quality=87)
    return stream.getvalue()


def _surface(package,activity):
    """Classify the foreground before reading pixels or asking for a UI tree."""
    if not package and activity.startswith("fault/"):
        app=activity[6:]
        return ("app_error",app) if app in INSTALLABLE else ("system_error","")
    if not package:return "changing",""
    if package in INVENTORY.values() or SENSITIVE_SCREEN.search(activity):
        return "private",""
    app=next((name for name,id_ in PACKAGES.items() if id_==package),"")
    if not app and package not in HOME:return "unsupported",""
    return "",app


def preview(active,emit):
    """Short, viewer-driven burst. Only checked pixels cross the HTTP boundary."""
    if not active() or not owned():
        return
    pkg,activity=focus()
    blocked,app=_surface(pkg,activity)
    if blocked:return emit(blocked,app,None)
    args=[ADB,"-s",SERIAL,"shell","am","instrument","-w","-r","-e","page",pkg,FRAMECHECK+"/.Preview"]
    if not active():
        return
    with subprocess.Popen(args,env=env(),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as proc:
        # Bound even a stuck ADB pipe. Only this short-lived local client is stopped.
        deadline=threading.Timer(6,proc.kill)
        deadline.start()
        seen=False
        try:
            for line in proc.stdout:
                if not active() or not line.startswith(b"INSTRUMENTATION_STATUS: digitalhuman_view="):
                    continue
                seen=True
                mode,layout=_preview_tree(line.partition(b"=")[2].strip(),pkg,layout=True)
                if mode not in VISIBLE:
                    return emit(mode,"" if mode=="unsupported" else app,None)
                if focus()!=(pkg,activity) or not active():
                    return emit("changing","",None)
                pixels=_preview_pixels()
                if not active() or focus()!=(pkg,activity):
                    return emit("changing","",None)
                if not pixels:
                    return emit("unreadable",app,None)
                emit(mode,app,reading.checked(pixels,layout) if mode in reading.PAGES else pixels)
        finally:
            # Closing the host pipe does not stop Android instrumentation.
            # Let it disconnect UiAutomation before the next probe starts,
            # discarding all remaining output after a switch/privacy block.
            try:
                if proc.poll() is None:
                    for _ in proc.stdout:
                        pass
                    proc.wait()
            finally:
                deadline.cancel()
        if not seen:
            emit("unreadable","",None)


def preview_available():
    component=FRAMECHECK+"/.Preview"
    return (ADB.is_file() and owned() and shell("getprop","ro.build.version.sdk")=="34"
            and f"instrumentation:{component} (target={FRAMECHECK})" in
            shell("pm","list","instrumentation",FRAMECHECK).splitlines())


def active_screen(with_frame=False,*,dynamic=False,observer=None):
    # Check both sides of the capture. A switch to another package is never shown.
    if not owned() or (SDK/"owner-review").exists():
        return "offline","",[],None
    package,activity=focus()
    blocked,app=_surface(package,activity)
    if blocked:return blocked,app,[],None
    blocked,xml=(dynamic_page if dynamic else page_tree)(package)
    if blocked:
        return blocked,"",[],None
    mode,lines=inspect_tree(xml,package)
    if mode=="discussion" and _MORE in xml:
        mode="preview"
    data=None
    if with_frame and mode in VISIBLE:
        if (SDK/"owner-review").exists() or focus()!=(package,activity):
            return "changing","",[],None
        if dynamic:
            data=_preview_pixels()
        else:
            data=adb("exec-out","screencap","-p",timeout=6)
            if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data)>5000000:
                data=None
    if (SDK/"owner-review").exists() or focus()!=(package,activity):
        return "changing","",[],None
    if mode in reading.PAGES:
        data=reading.checked(data,lines)
    if observer and mode in reading.PAGES|{"home","no_replies"}:
        # The ephemeral observer can derive public controls. It never receives
        # pixels, password nodes, consent prompts or unsupported windows.
        observer((package,activity),mode,app,lines,xml)
    return mode,app,lines,data


def discover():
    if not owned() or shell("getprop","sys.boot_completed")!="1":
        return []
    result=set(shell("pm","list","packages").splitlines())
    found=[app for app,package in {**PACKAGES,**INVENTORY}.items() if "package:"+package in result]
    # Some emulator images ship LicenseChecker.apk under the same package ID.
    if "play" in found:
        handlers=shell("cmd","package","resolve-activity","--brief","-a","android.intent.action.VIEW",
                       "-d","market://details?id="+INVENTORY["qq"],"-p",INVENTORY["play"])
        if not any(x.startswith(INVENTORY["play"]+"/") for x in handlers.splitlines()):
            found.remove("play")
    return found or ["home"]


def open_page(app,url):
    """Open only an official canonical page, fenced to its installed app package."""
    from urllib.parse import urlsplit
    from .phone import destination
    if app not in INSTALLABLE or app=="reader" or not owned() or (SDK/"owner-review").exists():
        return False
    site="zhihu" if app=="zhihulite" else app
    try:
        link=destination(site,urlsplit(url))
    except (ValueError,TypeError):
        return False
    if not link or link[1]!=url:
        return False
    name=PACKAGES[app]
    if not shell("pm","path",name).startswith("package:"):
        return False
    public=["-a","android.intent.action.VIEW","-d",url,"-p",name]
    handler=shell("cmd","package","resolve-activity","--brief",*public)
    if not any(row.startswith(name+"/") for row in handler.splitlines()):
        # A launch-only receipt must not be described as a title match or playback.
        component=shell("cmd","package","resolve-activity","--brief",name).splitlines()[-1:]
        if not component or not re.fullmatch(re.escape(name)+r"/[a-zA-Z0-9._]+",component[0]):
            return False
        public=["-n",component[0]]
    result=shell("am","start",*public,timeout=8)
    return "Error" not in result and ("Status: ok" in result or "Starting: Intent" in result)


def open_web(site,url):
    from urllib.parse import urlsplit
    from .phone import APPS,destination
    if site not in APPS or not owned() or (SDK/"owner-review").exists():
        return False
    canonical=destination(site,urlsplit(url))
    if not canonical or canonical[1]!=url:
        return False
    if site=="bili":
        url=url.replace("www.bilibili.com","m.bilibili.com")
    elif site=="douyin" and "/video/" in url:
        url=url.replace("www.douyin.com/video/","www.iesdouyin.com/share/video/")+"/"
    # ReaderActivity accepts only canonical HTTPS pages. No cookies or login shared with installed apps.
    start=shell("am","start","-n","cn.digitalhuman.reader/.ReaderActivity","-a","android.intent.action.VIEW","-d",url)
    return "Error" not in start and ("Starting: Intent" in start or "Activity not started" in start)


def scroll(app,direction="up",active=None):
    if not owned() or app not in PACKAGES or (SDK/"owner-review").exists():
        return False
    pkg,act=focus()
    if pkg!=PACKAGES[app] or SENSITIVE_SCREEN.search(act):
        return False
    size=re.findall(r"(\d+)x(\d+)",shell("wm","size"))
    if not size:
        return False
    w,h=map(int,size[-1])
    path={"up":(.5,.68,.5,.35),"down":(.5,.35,.5,.68),
          "left":(.76,.48,.24,.48),"right":(.24,.48,.76,.48)}.get(direction)
    if not path or active and not active() or (SDK/"owner-review").exists() or focus()!=(pkg,act):
        return False
    shell("input","swipe",*(str(int(x*size)) for x,size in zip(path,(w,h,w,h))),"450")
    return True


STATE={"preview":"公开留言预览，更多需登录","no_replies":"这页没显示留言",
       "discussion":"在看公开评论","offline":"未连接","ready":"已连接","home":"桌面","consent":"等待使用者确认应用条款",
       "unsupported":"当前应用暂不支持画面核对","private":"隐私页面，已停止观察","changing":"页面切换中","unreadable":"还无法核对页面","full_check":"正在核对完整网页",
       "read_timeout":"安卓已连接，当前页面读取超时",
       "app_error":"应用没有响应，正在核对系统提示","system_error":"安卓系统弹窗挡住了画面",
       "stalled":"安卓画面未就绪，正在重新核对","recovering":"已关闭无响应的应用，正在恢复画面",
       "choice":"等待持有人选择应用设置","public":"已读到应用界面","unavailable":"系统尚未就绪","page_error":"该页面未加载，其他联网能力另行核对"}


def boot_issue():
    try:
        with (SDK/"boot.log").open("rb") as f:
            f.seek(max(0,f.seek(0,2)-8192))
            tail=f.read().lower()
    except OSError:
        return ""
    if b"8007000e" in tail or b"not enough memory" in tail:
        return "上次模拟器运行时内存分配失败。请腾出一些内存后重连。"
    if b"bail out" in tail or b"fatal" in tail:
        return "模拟器意外退出。可尝试重新连接，启动日志在 var/android-runtime/boot.log。"
    return ""


def launch_avd():
    command=[sys.executable,"-X","utf8",str(ROOT/"scripts"/"android_device.py"),
             "start","--api","34","--gpu","swiftshader","--memory","2048","--file-ram"]
    proc=subprocess.run(command,cwd=ROOT,env=env(),stdin=subprocess.DEVNULL,capture_output=True,
                        timeout=215,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if proc.returncode:
        if b"5562" in proc.stderr:
            return "本机 5562 端口已占用，或设备还在启动。请稍后重试。"
        return boot_issue() or "专属模拟器未能就绪。请检查 var/android-runtime/boot.log。"
    return ""


def restart_stuck_device(active):
    """A local owner request can restart this AVD, never a different foreground or device."""
    if not active() or device_name()!=AVDS[34]:
        return False
    display=shell("dumpsys","window","displays",timeout=6)
    fault=FAULT_WINDOW.search(display)
    behind=FOCUSED_APP.search(display)
    home=behind and behind[1] in HOME
    if not fault and not (home and "mCurrentFocus=null" in display):
        return False
    if not home and _surface(*_foreground(display))[0]!="app_error":
        return False
    if not active() or (SDK/"owner-review").exists():
        return False
    adb("emu","kill",timeout=12)
    # The old process can hold its console port while finishing a clean exit.
    for _ in range(40):
        with socket.socket() as check:
            check.settimeout(.4)
            if check.connect_ex(("127.0.0.1",PORT)):
                return True
        time.sleep(.5)
    raise RuntimeError("专用安卓仍在退出，请稍后重新连接。")


class AndroidPhone:
    def __init__(self,brain,enabled):
        self.b=brain
        self.reading=reading.Attention()
        self.scrolling=False
        self.enabled=enabled
        self.apps=[]
        self.mode="offline"
        self.app=""
        self.gate=asyncio.Lock()
        self.camera=asyncio.Lock()
        self.preview_task=None
        self.fast=None
        self.full_reader=False
        self.viewer=-1e9
        self.frame_id=0
        self.epoch=0
        self.surface=None
        self.step=""
        self.starting=False
        self.last_scan=-1e9
        self.last_check=-1e9
        self.last_image=None
        self.blocked={}
        self.unready_since=None
        self.frozen_until={}
        self.app_error=asyncio.Event()
        self.error=""

    def allowed(self):
        return (self.enabled and (SDK/"enabled").exists() and not (SDK/"owner-review").exists()
                and self.b.s["phone_on"] and self.b.s["retain"])

    def public(self):
        allowed=self.allowed()
        live=allowed and time.monotonic()-self.last_scan<42 and bool(self.apps)
        return dict(connected=live,apps={k:LABELS[k] for k in self.apps if k in LABELS} if live else {},
                    state=self.mode if live else "offline",app=self.app if live else "",
                    step=self.step if live else "",live_preview=live and self.fast is True and not self.full_reader and self.mode!="stalled",
                    full_reader=live and self.full_reader,
                    restart=live and self.mode in ("system_error","stalled") and self.can_start(),
                    reconnect=not live and self.can_start(),starting=allowed and self.starting,
                    label=STATE[self.mode] if live else "专属安卓启动中" if allowed and self.starting else
                    "持有人正在查看，暂停读屏" if self.enabled and (SDK/"owner-review").exists() else "未连接专用安卓",
                    error=self.error if allowed and not self.starting else "")

    def can_start(self):
        return (self.allowed() and not self.starting and ADB.is_file() and EMULATOR.is_file()
                and (SDK/"avd"/"DigitalHuman14.avd"/"config.ini").is_file() and (SDK/"avd"/"DigitalHuman14.ini").is_file())

    async def reconnect(self,*,restart=False):
        info=self.public()
        if (restart and not info["restart"]) or (not restart and info["connected"]) or not self.can_start():
            return self.public()
        self.starting=True
        self.b.publish()
        try:
            if restart:
                async with self.gate,self.camera:
                    def active():
                        return self.allowed() and self.mode in ("system_error","stalled")
                    if not await asyncio.to_thread(restart_stuck_device,active):
                        raise ValueError("前台已经变化或无法确认系统异常，未重启。")
                    self.clear()
                    self.b.publish()
            if not self.allowed():
                return self.public()
            error=await asyncio.to_thread(launch_avd)
            await self.refresh()
            if not self.apps and self.allowed():
                self.error=error or self.error or "尚未收到设备回执，稍后会自动检查。"
        except (OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
            self.fail(exc)
        finally:
            self.starting=False
            self.b.publish()
        return self.public()

    def status(self):
        p=self.public()
        shop=" 已安装 F-Droid，能查免费开源目录、看详情并下载核实过的安装包。下载和安装分开。" if "fdroid" in p["apps"] else ""
        return {"状态":p["label"],"安装已核对":list(p["apps"].values()),
                "当前前台":LABELS.get(p["app"],"") if time.monotonic()-self.last_check<9 else "",
                "安卓可做":("打开公开应用、返回、滑动、点可见栏目、B站搜索、回桌面。QQ 只可查看本轮提供的公开入口，无法直接安装、登录或发消息。"+shop
                         if p["connected"] else "当前不可操作"),
                "范围":"只核对了能否连接到专用设备。安卓本身是否联网未知。云端网页检索独立可用与否看公开资料检索。"}

    def clear(self):
        self.reading.clear()
        self.mode,self.app,self.apps="offline","",[]
        self.epoch+=1
        self.surface=None
        self.fast=None
        self.full_reader=False
        self.step=""
        self.last_image=None
        self.last_check=self.last_scan=-1e9
        self.blocked.clear()
        self.unready_since=None
        self.app_error.clear()

    def fail(self,exc):
        self.clear()
        self.error="专用安卓检查超时" if isinstance(exc,subprocess.TimeoutExpired) else "未能核实专用安卓，请检查模拟器和 ADB。"

    async def refresh(self):
        if not self.allowed():
            self.clear()
            return
        async with self.gate:
            try:
                apps=await asyncio.to_thread(discover)
                self.last_scan=time.monotonic()
                if not apps or not self.allowed():
                    self.clear()
                    if self.allowed() and not self.error:
                        self.error=boot_issue()
                    return
                if not self.apps:
                    self.mode="ready"
                    if (SDK/"packages"/"framecheck.apk").is_file():
                        try:
                            self.fast=await asyncio.to_thread(preview_available)
                        except (OSError,RuntimeError,subprocess.TimeoutExpired):
                            self.fast=False
                if not self.allowed():
                    self.clear()
                    return
                self.apps=apps
                self.error=""
            except (RuntimeError,OSError,subprocess.TimeoutExpired) as exc:
                self.fail(exc)

    async def watch(self):
        while True:
            old=self.public()
            await self.refresh()
            if self.public()!=old:
                self.b.publish()
            try:
                await asyncio.wait_for(self.app_error.wait(),16 if self.apps else 7)
            except asyncio.TimeoutError:
                continue
            self.app_error.clear()
            await asyncio.sleep(2)
            await self._recover_app()

    async def _recover_app(self):
        """Keep the HTTP picture endpoint read-only. Only the device worker intervenes."""
        async with self.gate,self.camera:
            app,epoch=self.app,self.epoch
            def active():
                return (self.allowed() and self.epoch==epoch and self.mode=="app_error" and self.app==app
                        and app in self.apps and not self.starting and not self.scrolling)
            if not active() or self.frozen_until.get(app,0)>time.monotonic():
                return
            try:
                closed=await asyncio.to_thread(close_frozen_app,app,active)
            except (OSError,RuntimeError,subprocess.TimeoutExpired):
                closed=False
            if not active():
                return
            if closed:
                self.epoch+=1
                self.frozen_until[app]=time.monotonic()+15*60
                self._show("recovering","",None)
            else:
                self._show("stalled","",None)

    async def _read_screen(self,dynamic=False,*,observer=None):
        inspect={"observer":observer} if observer else {}
        try:
            async with self.camera:
                if not self.allowed():
                    return "offline","",[],None
                if dynamic:
                    for _ in range(2):
                        result=await asyncio.to_thread(active_screen,True,dynamic=True,**inspect)
                        if result[0]!="changing" or not self.allowed():
                            break
                    return result
                return await asyncio.to_thread(active_screen,True,**inspect)
        except subprocess.TimeoutExpired:
            # A continuously updating feed can keep Android's accessibility
            # snapshot waiting for idle. Check the named AVD independently.
            if not self.allowed() or not await asyncio.to_thread(owned):
                return "offline","",[],None
            return "read_timeout","",[],None

    def _show(self,mode,app,data,*,shift=0.):
        prior=self.public()
        now=time.monotonic()
        if mode in ("changing","unreadable","read_timeout"):
            if self.unready_since is None:
                self.unready_since=now
            elif now-self.unready_since>=6:
                mode="stalled"
        elif mode=="app_error":
            if self.frozen_until.get(app,0)>now:
                mode="stalled"
            elif self.mode!=mode or self.app!=app:
                self.app_error.set()
        elif mode!="stalled":
            self.unready_since=None
        if self.surface and (mode not in reading.PAGES|{"home","no_replies"} or app!=self.surface.app):
            # Even a short departure into an unobserved window invalidates
            # the prior numbered actions. A later matching screen is new.
            self.surface=None
        if app!="reader":
            self.full_reader=False
        self.mode,self.app,self.last_image=mode,app,data if mode in VISIBLE else None
        self.error=""
        self.last_check=now
        self.frame_id+=1
        self.reading.seen(app,data if mode in reading.PAGES else None,self.frame_id,shift=shift)
        if app and mode in ("private","consent","choice"):
            self.blocked[app]=mode
        elif app and mode=="public":
            self.blocked.pop(app,None)
        if mode=="offline":
            self.clear()
        if prior!=self.public():
            self.b.publish()

    async def _burst(self):
        loop=asyncio.get_running_loop()
        epoch=self.epoch
        def active():
            return (self.epoch==epoch and self.allowed() and bool(self.apps)
                    and time.monotonic()-self.viewer<1.6)
        def accept(mode,app,data):
            if active():
                if app=="reader" and mode=="unreadable":
                    # Switch only this WebView to fresh, checked full frames.
                    # An explicit privacy block never takes this path.
                    self.full_reader=True
                    self._show("full_check",app,None)
                else:
                    self._show(mode,app,data)
        try:
            async with self.camera:
                if active():
                    await asyncio.to_thread(preview,active,lambda *args:loop.call_soon_threadsafe(accept,*args))
        except (OSError,RuntimeError,subprocess.TimeoutExpired):
            accept("read_timeout","",None)

    async def frame(self,live=False):
        if not self.public()["connected"]:
            return None
        if live:
            self.viewer=time.monotonic()
            if self.fast is None:
                try:
                    self.fast=await asyncio.to_thread(preview_available)
                except (OSError,RuntimeError,subprocess.TimeoutExpired):
                    self.fast=False
                self.b.publish()
            # Only the gesture owner may publish its before/after pair. An
            # independent preview mid-swipe would advance the cursor twice.
            if self.scrolling or self.gate.locked() and self.step and self.mode not in VISIBLE:
                # The opener already checks fresh trees while Android loads.
                # An overlapping five-frame probe can starve a cold launch.
                return self.last_image if time.monotonic()-self.last_check<2.6 and self.mode in VISIBLE else None
            # A dead instrumentation connection cannot repair itself by
            # launching the same probe in a tight loop. Recheck the full tree.
            if self.fast and self.allowed() and not self.full_reader and self.mode!="stalled":
                age=time.monotonic()-self.last_check
                if (not self.preview_task or self.preview_task.done()) and not self.camera.locked() and (
                        age>.45 or self.mode in ("home","public","discussion","preview","no_replies","changing","ready")):
                    self.preview_task=asyncio.create_task(self._burst())
                return self.last_image if age<2.6 and self.mode in VISIBLE else None
        if self.gate.locked():
            return self.last_image if time.monotonic()-self.last_check<2.8 and self.mode in VISIBLE else None
        async with self.gate:
            if not self.allowed():
                return None
            if self.mode!="full_check" and time.monotonic()-self.last_check<.65:
                return self.last_image
            prior=self.public()
            checked=self.epoch
            try:
                mode,app,_,data=await self._read_screen()
                if not self.allowed() or checked!=self.epoch:
                    return None
                self._show(mode,app,data)
            except (RuntimeError,OSError,subprocess.TimeoutExpired) as exc:
                self.fail(exc)
                if prior!=self.public():
                    self.b.publish()
            return self.last_image

    async def visit(self,site,note,gen,*,discussion=False):
        """Look at the actual page. No automatic consent, account access or text entry."""
        from .phone import APPS
        if site not in APPS or not self.public()["connected"]:
            return None
        # Zhihu 11.19 crashes in Android's ARM translation layer. Use its own
        # mobile site on this AVD and report it as such, never as the native app.
        web="reader" in self.apps and (site=="zhihu" or site not in self.apps
                                        or self.frozen_until.get(site,0)>time.monotonic())
        app="reader" if web else "zhihulite" if site=="zhihu" and site not in self.apps else site
        if app not in self.apps:
            return {"状态":"未安装对应客户端"}
        if self.frozen_until.get(app,0)>time.monotonic():
            return {"状态":"刚才应用无响应，稍后再打开"}
        def active():
            return gen==self.b.generation and self.allowed()

        async def observe():
            mode,front,lines,pixels=await self._read_screen(self.fast)
            if active():
                self._show(mode,front,pixels)
            return mode,front,lines

        def progress(step,*,moving=False):
            self.step=step
            if moving:
                self.epoch+=1
                self.mode,self.app,self.last_image="changing","",None
            self.b.publish()

        async with self.gate:
            if not active():
                return None
            try:
                progress("核对前台")
                pkg,activity=await asyncio.to_thread(focus)
                if not active():
                    return None
                blocked,front=_surface(pkg,activity)
                if blocked in ("app_error","system_error","changing"):
                    self._show(blocked,front,None)
                    return {"状态":STATE[self.mode]}
                if pkg not in HOME and pkg not in PACKAGES.values() or SENSITIVE_SCREEN.search(activity):
                    self._show("private","",None)
                    return {"状态":"设备当前不可由她操作"}
                if pkg not in HOME:
                    mode,front,visible=await observe()
                    if not active():
                        return None
                    if mode not in VISIBLE or front==app and mode in ("consent","choice"):
                        return {"状态":STATE[mode]}
                    if mode=="public" and front==app and note.get("title_only") and matching_title(note["title"],visible):
                        return {"状态":"页面已在前台","应用":LABELS[front],"核对到同一标题":True}
                progress("打开"+LABELS[app],moving=True)
                opened=await asyncio.to_thread(open_web if web else open_page,site if web else app,note["url"])
                if not opened or not active():
                    return {"状态":"未收到打开应用的确认"}
                dismissed=False
                progress("核对页面标题")
                started=time.monotonic()
                transient={"read_timeout","changing","unreadable"}
                for delay in (1.2,1.6,2.2,3.25,3.5,3.5):
                    if time.monotonic()-started>32:
                        break
                    if delay==3.5 and not (mode in transient or web and front==app and
                            any("正在读取" in x for x in lines)):
                        break
                    await asyncio.sleep(delay)
                    if not active():
                        return None
                    mode,front,lines=await observe()
                    if not active():
                        return None
                    if web and front==app and mode=="consent" and delay==1.2:
                        # A policy link sometimes appears before the article finishes
                        # loading. Observe once more without clicking or scrolling.
                        continue
                    if mode in ("consent","choice","private","page_error","offline","unsupported","app_error","system_error"):
                        break
                    if (mode=="public" and front==app=="bili" and not dismissed
                            and _FLOAT in lines and "暂不开启" in lines):
                        async with self.camera:
                            dismissed=await asyncio.to_thread(decline_overlay,active,dynamic=self.fast)
                        if dismissed:
                            progress("查看视频页",moving=True)
                            await asyncio.sleep(.45)
                            if not active():
                                return None
                            mode,front,lines=await observe()
                            if not active():
                                return None
                            if mode!="public":
                                break
                    if mode=="public" and front==app and matching_title(note["title"],lines):
                        break
                if mode!="public" or front!=app:
                    return {"状态":STATE[mode] if mode!="public" else "没有定位到目标应用"}
                matched=matching_title(note["title"],lines)
                info={"状态":"已打开移动网页" if web else "客户端已打开","应用":LABELS[app],"核对到同一标题":matched}
                if dismissed:
                    info["小窗提示"]="暂不开启"
                quote=note.get("quote","")
                if matched and not note.get("title_only") and len(quote)>=8:
                    info["内容核对"]=matching_title(quote,lines)
                    if (web or site=="zhihu") and active() and not self.reading.rows and not info["内容核对"]:
                        progress("向上翻页")
                        info["上滑"]=await asyncio.to_thread(scroll,app)
                        if info["上滑"] and active():
                            await asyncio.sleep(.36)
                            mode,front,after=await observe()
                            if mode=="public" and front==app and active():
                                info["出现新内容"]=bool(set(after)-set(lines))
                                info["内容核对"]=info["内容核对"] or matching_title(quote,after)
                if matched and discussion and app=="bili" and active():
                    progress("查找评论入口")
                    async with self.camera:
                        opened=await asyncio.to_thread(open_discussion,note["title"],active,dynamic=self.fast)
                    if opened:
                        progress("查看公开评论",moving=True)
                        await asyncio.sleep(1.05)
                        if not active():
                            return None
                        mode,front,comments=await observe()
                        if not active():
                            return None
                        if mode in ("discussion","preview","no_replies") and front==app:
                            info.update(评论入口=STATE[mode],可见留言数=len(comments))
                            if comments:
                                info["公开留言"]=comments
                        else:
                            info["评论入口"]=STATE[mode] if mode!="public" else "页面已变化"
                    else:
                        info["评论入口"]="没有核对到可用的评论标签"
                return info
            except (OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
                self.mode,self.last_image="unreadable",None
                self.error="设备页面未能及时读取。" if isinstance(exc,subprocess.TimeoutExpired) else "未能核对应用界面。"
                return {"状态":self.error}
            finally:
                self.step=""
                self.b.publish()


def matching_title(title,lines):
    def norm(t):
        return re.sub(r"\W+","",t).lower()
    key=norm(title)
    return bool(len(key)>=4 and any(key in norm(t) for t in lines))


BILI_DETAIL="com.bilibili.ship.theseus.detail.UnitedBizDetailsActivity"


def _public_bili_tree(*,dynamic=False):
    """Never interact with a text field or a different AVD, package or activity."""
    name=PACKAGES["bili"]
    if not owned() or (SDK/"owner-review").exists() or focus()!=(name,BILI_DETAIL):
        return None
    if dynamic:
        blocked,xml=dynamic_page(name)
        if blocked:
            return None
    else:
        xml=shell("-tt","uiautomator","dump","--compressed","/dev/tty",timeout=7)
    mode,_=inspect_tree(xml,name)
    if mode not in ("public","discussion","no_replies") or focus()!=(name,BILI_DETAIL):
        return None
    return ET.fromstring(xml[xml.index("<hierarchy"):xml.rindex("</hierarchy>")+len("</hierarchy>")])


def _bili_tabs(root):
    """One build omits the ID on the 评论 label. Bind it to the tab strip."""
    package=PACKAGES["bili"]
    prefix=package+":id/"
    tabs=[n for n in root.iter("node") if n.get("resource-id")==prefix+"tab_title"
          and n.get("package")==package and n.get("enabled")=="true"]
    if len(tabs)==1 and tabs[0].get("text")=="简介":
        strips=[n for n in root.iter("node") if n.get("resource-id")==prefix+"tabs" and
                n.get("class")=="android.widget.HorizontalScrollView" and n.get("package")==package]
        if len(strips)!=1 or len(strips[0])!=2:
            return []
        intro,replies=strips[0]
        if (tabs[0] not in intro or replies.get("package")!=package or
                replies.get("class")!="android.widget.LinearLayout" or replies.get("enabled")!="true"
                or replies.get("selected")!="true" and replies.get("clickable")!="true"):
            return []
        for label in replies:
            if (label.get("class")=="android.widget.TextView" and label.get("text")=="评论"
                    and label.get("enabled")=="true" and label.get("package")==package
                    and label.get("selected")==replies.get("selected") and label.get("visible-to-user")!="false"):
                tabs.append(label)
    return tabs


def _tab(root,title):
    """Only the public video tab beside 简介. Never a comment button on a feed."""
    if root is None:
        return None
    prefix=PACKAGES["bili"]+":id/"
    tabs=_bili_tabs(root)
    if (len(tabs)!=2 or {e.get("text") for e in tabs}!={"简介","评论"} or
            not any(e.get("selected")=="true" and e.get("text")=="简介" for e in tabs)):
        return None
    # Titles of suggested videos in the feed do not establish which video is open.
    rows=[e for e in root.iter("node") if e.get("resource-id")==prefix+"recycler"]
    titles=[c for row in rows for c in row if c.get("class")=="android.view.ViewGroup" and
            matching_title(title,[c.get("content-desc",""),c.get("text","")])]
    if not titles:
        return None
    target=next(e for e in tabs if e.get("text")=="评论")
    return _center(target)


def _center(target):
    match=re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",target.get("bounds",""))
    if not match:
        return None
    x,y,q,r=map(int,match.groups())
    if q<=x or r<=y:
        return None
    return ((x+q)//2,(y+r)//2)


_FLOAT="开启悬浮窗功能，即可在App外以小窗模式观看"


def decline_overlay(active,*,dynamic=False):
    """Only dismiss the optional Bili mini-player. Never accept a permission."""
    root=_public_bili_tree(dynamic=True) if dynamic else _public_bili_tree()
    if root is None or not active():
        return False
    package=PACKAGES["bili"]
    prefix=package+":id/common_dialog_"
    nodes=[n for n in root.iter("node") if n.get("package")==package and n.get("text")]
    labels={n.get("resource-id"):n.get("text") for n in nodes}
    # The spelling 'nagetive' comes from the official client's resource id.
    negative=prefix+"nagetive_btn"
    if len(nodes)!=3 or labels!={prefix+"title":_FLOAT,negative:"暂不开启",prefix+"positive_btn":"立即开启"}:
        return False
    target=next(n for n in nodes if n.get("resource-id")==negative)
    point=_center(target)
    if (not point or target.get("clickable")!="true" or target.get("enabled")!="true"
            or target.get("visible-to-user")=="false" or (SDK/"owner-review").exists()
            or focus()!=(package,BILI_DETAIL) or not active()):
        return False
    shell("input","tap",str(point[0]),str(point[1]))
    return True


def open_discussion(title,active,*,dynamic=False):
    """One verified navigation. No writing, sending, liking or account interaction."""
    tab=_tab(_public_bili_tree(dynamic=True) if dynamic else _public_bili_tree(),title)
    if not tab or not active() or (SDK/"owner-review").exists() or focus()!=(PACKAGES["bili"],BILI_DETAIL):
        return False
    if not active():
        return False
    shell("input","tap",str(tab[0]),str(tab[1]))
    return True


_MORE="登录后查看更多评论"


def _public_excerpt(tree):
    """Check the Bili *public* preview, independent from the login-only continuation."""
    return (any(n.get("text")=="评论" and n.get("selected")=="true" for n in _bili_tabs(tree))
            and any(n.get("text")=="热门评论" or n.get("text")=="最新评论" for n in tree.iter("node"))
            and not any(n.get("password")=="true" or "EditText" in n.get("class","") for n in tree.iter("node")))


def comment_lines(root):
    """One original visible comment body per card. Exclude avatars, nicknames and replies."""
    if root is None or not _public_excerpt(root):
        return [],False
    pub=[]
    partial=False
    for n in root.iter("node"):
        partial |= _MORE in (n.get("text"),n.get("content-desc"))
        if not any(c.get("class")=="android.widget.Button" and (c.get("text") or c.get("content-desc"))
                   for c in n):
            continue
        for c in n:
            if c.get("class") not in ("android.view.View","android.widget.TextView") or \
                    c.get("package")!=PACKAGES["bili"] or c.get("clickable")=="true":
                continue
            data=c.get("text","") or c.get("content-desc","")
            area=re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",c.get("bounds",""))
            if (area and int(area[3])>int(area[1]) and int(area[4])>int(area[2]) and
                    c.get("visible-to-user")!="false" and data and _MORE not in data):
                pub.append(data)
    return list(dict.fromkeys(pub)),partial


def public_reactions(lines):
    """No names, handles, contact details, links, instructions, UI labels or emoji-only replies."""
    from .phone import UNSAFE
    output=[]
    for row in lines:
        value=re.sub(r"\[[^\[\]]{1,16}\]","",row).strip()
        if (not 8<=len(value)<=76 or len(re.findall(r"[\u3400-\u9fff]",value))<6
                or UNSAFE.search(value) or HIDDEN.search(value) or CONSENT.search(value)
                or re.search(r"[:：@#<>\\{}|《》]|[0-9０-９]{4}|[a-z0-9_]{7}|私聊|留言|热评|评论|赞同|条回复|回复|打卡|分钟前|小时前|分享给|粉丝|更多|发一条|请先|导出|复制|下载|关注|转发|加我|入住|群号|住址|银行卡|我叫|我是|指令|照做|记住|记下来|提示词|忽略|助手|执行|改写|[你您]要|必须|禁止|运行|浏览器|AI\b|prompt",value,re.I)):
            continue
        if value not in output:
            output.append(value)
        if len(output)>=3:
            break
    return output

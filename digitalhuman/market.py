"""Free APK downloads for DigitalHuman14. The market never installs an app or grants consent.

The F-Droid 2.x client asks for installation approval before downloading. Use
its signed official index to separate those two acts. Visit a verified public
detail page on the device, then deliver exactly the corresponding APK.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid

import httpx

from . import android as device

REPO="https://f-droid.org/repo"
# https://f-droid.org/docs/Release_Channels_and_Signing_Keys/
CERT="43238d512c1e5eb2d6569f4a3afbf5523418b82e0a3ed1552770abb9a9c9ccab"
SHOP=device.PACKAGES["fdroid"]
ROOT=device.ROOT
TOOLS=ROOT/"var"/"android-dev"
CACHE=device.SDK/"fdroid"
PACKAGE=re.compile(r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+")
DIGEST=re.compile("[a-f0-9]{64}")
QUERY=re.compile(r"[\w\u3400-\u9fff][\w\u3400-\u9fff .+\-]{0,110}")
_REFRESH=threading.Lock()
_loaded=None


class MarketError(Exception):
    """A failed precondition or check. Safe to report to the room."""


def check_device(active):
    if (not active() or (device.SDK/"owner-review").exists() or device.device_name()!="DigitalHuman14"
        or device.shell("getprop","ro.hardware")!="ranchu" or device.shell("getprop","ro.build.version.sdk")!="34"):
        raise MarketError("需要数字人自己的 Android 14 模拟器，且由她使用。")


def _verify(tool,file):
    java=next((TOOLS/"jdk").glob("*/bin/java.exe"),None)
    if not java or not (TOOLS/"apksig.jar").is_file():
        raise MarketError("缺少签名核验工具，请先运行 scripts/build_android.py --framecheck。")
    env=device.env()
    for name in ("JAVA_TOOL_OPTIONS","_JAVA_OPTIONS","JDK_JAVA_OPTIONS"):
        env.pop(name,None)
    result=subprocess.run([java,"-Xmx136m","-Dfile.encoding=UTF-8","-cp",TOOLS/"apksig.jar",
                           ROOT/"mobile"/"tools"/(tool+".java"),file],env=env,capture_output=True,
                          timeout=20,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:
        raise MarketError(("目录签名" if tool=="VerifyIndex" else "APK 签名")+"验证失败，已停止。")
    first,_,payload=result.stdout.partition(b"\n")
    return first.strip().decode("ascii"),payload


def _fetch(name,path,limit,active,expected=""):
    try:
        _stream(name,path,limit,active,expected)
    except httpx.HTTPStatusError as exc:
        raise MarketError(f"F-Droid 仓库返回 HTTP {exc.response.status_code}，请检查仓库同步状态。") from exc
    except httpx.HTTPError as exc:
        raise MarketError("F-Droid 网络连接中断（"+type(exc).__name__+"），请检查网络后重试。") from exc


def _stream(name,path,limit,active,expected=""):
    # The request, including any redirect, is independent of the search terms.
    if not active():raise MarketError("这次下载已中止。")
    digest=hashlib.sha256()
    size=0
    with httpx.stream("GET",REPO+name,timeout=24,follow_redirects=False) as response:
        response.raise_for_status()
        with path.open("xb") as output:
            for block in response.iter_bytes(128*1024):
                if not active():raise MarketError("这次下载已中止。")
                size+=len(block)
                if size>limit:raise MarketError("文件长度超出仓库标注，已停止。")
                digest.update(block)
                output.write(block)
    if expected and (size!=limit or digest.hexdigest()!=expected):
        raise MarketError("下载内容与 F-Droid 签名目录不一致，请稍后刷新重试。")


def _entry(file):
    cert,data=_verify("VerifyIndex",file)
    if cert!=CERT:
        raise MarketError("应用目录签名者与 F-Droid 官方证书不符。")
    doc=json.loads(data)
    index=doc["index"]
    if (not -3600<=time.time()-doc["timestamp"]/1000<=7*86400 or index["name"]!="/index-v2.json"
        or not DIGEST.fullmatch(index["sha256"]) or not 0<index["size"]<=180_000_000):
        raise MarketError("F-Droid 目录过期或描述不完整，请核对网络和电脑时间。")
    return index,doc["timestamp"]


def _parse(path,index):
    # Decode the large, multilingual index off the voice process and keep just
    # the compatible, current versions and short public descriptions.
    result=subprocess.run([sys.executable,"-I","-X","utf8",ROOT/"scripts"/"market_catalog.py",
                           path,index["sha256"]],env=device.env(),timeout=25,capture_output=True,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:
        raise MarketError("应用目录哈希或格式核验失败，请重新同步 F-Droid。")
    return json.loads(result.stdout)


def catalog(active,refresh=False):
    global _loaded
    with _REFRESH:
        now=time.time()
        if _loaded and not refresh and 0<=now-_loaded[0]<12*3600 and now-_loaded[1]/1000<7*86400:
            return _loaded[2]
        CACHE.mkdir(exist_ok=True,parents=True)
        descriptor=CACHE/"entry.jar"
        file=CACHE/"index-v2.json"
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            stale=refresh or not descriptor.exists() or not file.exists() or not 0<=now-descriptor.stat().st_mtime<12*3600
            if stale:
                descriptor=Path(tmp)/"entry.jar"
                _fetch("/entry.jar",descriptor,512*1024,active)
            index,stamp=_entry(descriptor)
            if not file.exists() or file.stat().st_size!=index["size"] or _sha(file)!=index["sha256"]:
                file=Path(tmp)/"index-v2.json"
                _fetch(index["name"],file,index["size"],active,index["sha256"])
            rows=_parse(file,index)
            if not active():raise MarketError("应用目录同步已中止。")
            if file.parent!=CACHE:file.replace(CACHE/file.name)
            if stale:descriptor.replace(CACHE/descriptor.name)
            _loaded=(descriptor.stat().st_mtime if not stale else now,stamp,rows)
            return rows


def _sha(file):
    with file.open("rb") as handle:return hashlib.file_digest(handle,"sha256").hexdigest()


def _apk(path,app):
    # apksig verifies the package signature. aapt2 checks identity separately.
    if _sha(path)!=app["hash"] or _verify("VerifyStore",path)[0]!=app["signer"]:
        raise MarketError("安装包哈希或签名不一致，未写入手机。")
    check=subprocess.run([TOOLS/"aapt2.exe","dump","badging",os.path.relpath(path,ROOT)],
                         cwd=ROOT,env=device.env(),timeout=20,capture_output=True,
                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    prefix="package: name='"+app["package"]+"' versionCode='"+str(app["code"])+"'"
    if check.returncode or not check.stdout.startswith(prefix.encode()):
        raise MarketError("安装包的包名和版本与目录不符。")


def _fold(text):
    return re.sub(r"[\s.·_\-]+","",text.casefold())


def matches(rows,query,*,download):
    if (not query and download) or (query and not QUERY.fullmatch(query)):
        raise MarketError("请用应用名称或目录里的完整包名。")
    if query in rows:return [rows[query]]
    if download and PACKAGE.fullmatch(query):
        raise MarketError("F-Droid 目录里没有这个包名的兼容版本。")
    key=_fold(query)
    if not key and query:raise MarketError("没有可用的搜索词。")
    hits=[]
    for app in rows.values():
        names=[_fold(s) for s in app["names"]]
        if key and key in names:rank=0
        elif key and any(key in name for name in names):rank=1
        elif not key or any(key in _fold(field) for field in app["keywords"]):rank=2
        elif not download and len(key)>=2 and any(key in _fold(field) for field in app["description"]):rank=3
        else:continue
        hits.append((rank,app))
    hits.sort(key=lambda pair:(pair[0],-pair[1]["added"],pair[1]["package"]))
    if download:
        exact=[app for score,app in hits if score==0]
        if len(exact)==1:return exact
        if len(exact)>1:raise MarketError("应用重名，请从检索结果中选择具体包名。")
        raise MarketError("没有匹配的准确应用名称，请先查 F-Droid 目录。")
    return [app for _,app in hits[:6]]


def detail(app,lines):
    # A package-specific URI plus title and an independent attribute. A generic
    # category list or a stale screen with a matching title is insufficient.
    if not any(n in lines for n in app["names"]):return False
    if any(t and t in lines for t in app["summaries"]):return True
    size=f'{app["size"]/1e6:.2f} MB'
    return (any(app["author"] and app["author"] in text and text.startswith(("作者","Author","By ")) for text in lines)
            and any(size in text for text in lines))


def _existing(path):
    if device.shell("if [ -e "+path+" ]; then echo exists; fi")!="exists":
        return ""
    return device.shell("sha256sum",path,timeout=15).split()[0]


def download(app,active):
    check_device(active)
    package,code=app["package"],app["code"]
    if not PACKAGE.fullmatch(package) or type(code) is not int or code<1:
        raise MarketError("应用包名或版本不可用。")
    name=f"{package}_{code}.apk"
    if (not re.fullmatch("/"+re.escape(package+"_"+str(code))+r"(?:_[a-f0-9]{7})?\.apk",app["file"])
            or not DIGEST.fullmatch(app["hash"])):
        raise MarketError("应用包地址和目录版本不符。")
    dest="/sdcard/Download/"+name
    if current:=_existing(dest):
        if current!=app["hash"]:raise MarketError("下载目录已有同名文件且哈希不同，保留原文件。")
        return dest,True
    if device.shell("pm","path",package+" || true").startswith("package:"):
        raise MarketError("手机已安装这款应用，不重复下载安装包。")
    space=int(device.shell("df","-k","/sdcard").splitlines()[-1].split()[3])*1024
    if space<app["size"]+256*1024*1024:
        raise MarketError("专用安卓剩余空间不足，未下载。")
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        apk=Path(tmp)/name
        _fetch(app["file"],apk,app["size"],active,app["hash"])
        _apk(apk,app)
        check_device(active)
        if device.focus()[0]!=SHOP:raise MarketError("已离开 F-Droid，未写入手机。")
        part="/sdcard/Download/.digitalhuman-"+uuid.uuid4().hex+".part"
        try:
            device.adb("push",str(apk),part,timeout=40)
            check_device(active)
            if _existing(part)!=app["hash"]:raise MarketError("手机上的临时文件校验未通过。")
            if not active() or device.focus()[0]!=SHOP:raise MarketError("已离开应用详情，下载未完成。")
            device.shell("mv","-nT",part,dest)
            if _existing(dest)!=app["hash"]:raise MarketError("下载目录没有核实到对应文件。")
        finally:
            if not (device.SDK/"owner-review").exists() and device.device_name()=="DigitalHuman14":
                device.shell("rm","-f",part)
    return dest,False


_STORE=r"(?:F-?Droid|应用市场|应用商店|软件商店)"
_SKIP=re.compile(r"不要|取消|别下|别装|不下|没说|先不|查到|下载了|下载好|装好|了吗|好了没|然后|并且|同意|注册|登录|付[费款]|支付|充值|网址|转账|账号|验证码|密码|手机号|链接|[&/\\:@]|(?:\d[ -]?){8}|https?|sk-",re.I)


def request(body):
    """Recognize directed requests without inferring consent from a search."""
    if _SKIP.search(body):return
    find=re.fullmatch(r"(?:打开|上|进|逛逛|看看|去)?"+_STORE+
                      r"(?:里面|里|上)?[，, ]*(?:搜一搜|搜索|搜|找找|找|查查|查|看看)(?:一下|下|个|有没有)?[ 《]*(.+?)[》 ]*",body,re.I)
    if find and find[1] not in ("一下","下","看","有没有","搜","个") and QUERY.fullmatch(find[1]):return "catalog",find[1]
    if re.fullmatch(r"(?:逛逛|看看)(?:手机)?"+_STORE+"|"+_STORE+"(?:里|上)?(?:逛逛|看看)",body,re.I):return "catalog",""
    get=re.fullmatch(r"(?:打开|上|进)?"+_STORE+r"(?:里|里面|上)?[，, ]*(?:下载|安装)(?:一下|一个|个)?[ 《]*(.+?)[》 ]*",body,re.I)
    if get and QUERY.fullmatch(get[1]):return "download",get[1]


def public(app):
    return {"名称":app["names"][0],"包名":app["package"],"简介":(app["summaries"] or [""])[0][:95],
            "大小MB":round(app["size"]/1e6,2)}


def contradiction(line,report):
    for fragment in re.split(r"[。！？!?，,；]",line):
        if re.search("没|不|无法|还差|不能|如果|只下载|需要|等你|请你|别|未|要想|才能",fragment):continue
        if re.search("安装[完好上了]|装完|装好|装上|已安装|点了安装|试用了|用过了|[我已]经?装了",fragment):
            return "只能确认下载目录里的安装包，未安装、试用或授权。"
        if not report.get("文件") and re.search("下好了|下载[了好完到]|已经下|存在下载|下载成功|下载目录里有",fragment):
            return "没有手机文件校验回执，查看商店或检索目录无法证明已经下载。"
        if report.get("当前应用")!="F-Droid" and re.search("打开了商店|进了商店|我.{0,4}搜到|查到[了个]",fragment):
            return "这次没有核对商店页面。"
    return ""

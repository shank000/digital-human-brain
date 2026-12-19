"""Build a personal companion on Windows. No administrator access or global SDK needed.

All downloaded tools stay under var/. No account credentials are used; OpenSDK
is optional. Keep the local signing files for in-place upgrades on this PC.
"""
import argparse
import base64
import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as xml
from zipfile import ZipFile,ZipInfo,ZIP_STORED,ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import protected

SDK=ROOT/"var"/"android-dev"
BIN=SDK/"jdk"/"jdk-17.0.21.1+2"/"bin"
MOBILE=ROOT/"mobile"
MAVEN="https://dl.google.com/android/maven2/com/android/tools/"
CENTRAL="https://repo.maven.apache.org/maven2/"
DOWNLOADS={
    "aapt.jar":(MAVEN+"build/aapt2/8.7.3-12006047/aapt2-8.7.3-12006047-windows.jar",
                "9406af8e4742da01e4ce65773e23bda40ed5f599917b38cacc261c9ba0952331"),
    "apksig.jar":(MAVEN+"build/apksig/8.7.3/apksig-8.7.3.jar",
                  "c070ed1394629d74641aa0906f60b2ffa1ee77e6366a1f93437f59717b1aeb89"),
    "r8.jar":(MAVEN+"r8/8.7.18/r8-8.7.18.jar",
              "58366f77067207c39a17d469de7b05701d2877212a9c55201bcb0af43e59e903"),
    "android.jar":("https://android.googlesource.com/platform/prebuilts/sdk/+/refs/heads/main/35/public/android.jar?format=TEXT",
                   "ee568219aa3754977207a8fd849fdbf3a299658dd26dd0907d39ca830587f8aa"),
    "zxing.jar":(CENTRAL+"com/google/zxing/core/3.5.3/core-3.5.3.jar",
                 "8d8064c1636fdaef7189dd9055c7d59950a8940a12f2293956446ec3c109fd82"),
    "wechat.aar":(CENTRAL+"com/tencent/mm/opensdk/wechat-sdk-android/6.8.40/wechat-sdk-android-6.8.40.aar",
                  "c3c3215f2bc7f6aad0454541f9bdd91878cdb15b64d35e194a6c9240000c5d48"),
    "jdk.zip":("https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/OpenJDK17U-jdk_x64_windows_hotspot_17.0.21.1_2.zip",
               "eafba0944f777abdc74d5aad16049c9b5a1275b6ce99e2939ba9f7f3e6f08c87")
}


def sha(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def tools(sdk_variant,offline):
    import httpx
    SDK.mkdir(exist_ok=True,parents=True)
    for filename,(url,checksum) in DOWNLOADS.items():
        if filename=="wechat.aar" and not sdk_variant:
            continue
        output=SDK/filename
        if not output.exists():
            if offline:
                raise FileNotFoundError("缺少 "+filename+"，联网后去掉 --offline 再运行。")
            print("下载",filename,flush=True)
            with tempfile.TemporaryDirectory(dir=SDK) as directory:
                temp=Path(directory)/filename
                with httpx.stream("GET",url,timeout=120,follow_redirects=True) as result:
                    result.raise_for_status()
                    with temp.open("wb") as f:
                        for block in result.iter_bytes(262144):
                            f.write(block)
                if filename=="android.jar":
                    temp.write_bytes(base64.b64decode(temp.read_bytes()))
                if sha(temp)!=checksum:
                    raise ValueError("下载校验失败，未执行 "+filename)
                temp.replace(output)
        if sha(output)!=checksum:
            raise ValueError("本地构建文件校验失败，请将此文件移出目录再重新下载。"+str(output))
    if not (BIN/"javac.exe").is_file():
        with ZipFile(SDK/"jdk.zip") as z:
            z.extractall(SDK/"jdk")
    with ZipFile(SDK/"aapt.jar") as z:
        (SDK/"aapt2.exe").write_bytes(z.read("aapt2.exe"))
    if sdk_variant:
        with ZipFile(SDK/"wechat.aar") as z:
            (SDK/"wx.jar").write_bytes(z.read("classes.jar"))


def run(*args,secret=None,quiet=False):
    env=os.environ.copy()
    for key in list(env):
        if "DEEPSEEK" in key.upper() or key in ("JAVA_TOOL_OPTIONS","_JAVA_OPTIONS","JDK_JAVA_OPTIONS","DIGITALHUMAN_STORE_PASS"):
            env.pop(key)
    if secret:
        env["DIGITALHUMAN_STORE_PASS"]=secret
    # Some aapt2 builds misread non-ASCII absolute paths on Windows.
    cmd=[str(args[0]),*(os.path.relpath(v,SDK) if isinstance(v,Path) else str(v) for v in args[1:])]
    if Path(cmd[0]).name in ('javac.exe','keytool.exe'):
        cmd[1:1]=['-J-Duser.language=en','-J-Dfile.encoding=UTF-8']
    return subprocess.run(cmd,cwd=SDK,env=env,check=True,
                          stdout=subprocess.PIPE if quiet else None).stdout


def sign(scratch):
    key=SDK/"digitalhuman.p12"
    pw=SDK/"signing.dpapi"
    label="DigitalHuman Android signing"
    if key.exists()!=pw.exists():
        raise RuntimeError("签名文件不完整。请恢复原 digitalhuman.p12 与 signing.dpapi，不能覆盖旧签名。")
    if key.exists():
        secret=protected.unprotect(pw.read_bytes(),label).decode()
    else:
        secret=secrets.token_urlsafe(39)
        run(BIN/"keytool.exe","-J-Xmx108m","-genkeypair","-keystore",scratch/key.name,
            "-storetype","PKCS12","-storepass:env","DIGITALHUMAN_STORE_PASS","-alias","digitalhuman",
            "-keyalg","RSA","-keysize","3072","-validity","9000","-dname","CN=DigitalHuman Companion",
            "-noprompt",secret=secret)
        sealed=protected.protect(secret.encode(),label)
        with pw.open("xb") as f:
            f.write(sealed)
        (scratch/key.name).rename(key)
    run(BIN/"javac.exe","-J-Xmx128m","-encoding","UTF-8","-d",scratch,"-classpath",SDK/"apksig.jar",MOBILE/"tools/Sign.java")
    run(BIN/"java.exe","-Xmx128m","-cp",os.pathsep.join(map(str,[scratch,SDK/"apksig.jar"])),
        "Sign",key,scratch/"unsigned.apk",scratch/"final.apk",secret=secret)


def zip_apk(tmp,*,companion=True):
    # Android 11+ requires uncompressed 4-byte aligned resources.arsc.
    with ZipFile(tmp/"linked.apk") as base,ZipFile(tmp/"unsigned.apk","w") as out:
        for entry in base.infolist():
            name=entry.filename
            info=ZipInfo(name)
            info.compress_type=entry.compress_type
            if name=="resources.arsc":
                info.compress_type=ZIP_STORED
                pad=-(out.fp.tell()+30+len(name))%4
                if pad:
                    info.extra=struct.pack("<HH",0xface,pad)+bytes(pad)
            out.writestr(info,base.read(name))
        for dex in (tmp/"dex").glob("*.dex"):
            out.write(dex,dex.name,compress_type=ZIP_DEFLATED)
        if companion:
            out.write(ROOT/"licenses/zxing-apache-2.0.txt","assets/ZXing-LICENSE.txt",compress_type=ZIP_DEFLATED)


def compile_app(tmp,app_id):
    aapt=SDK/"aapt2.exe"
    android=SDK/"android.jar"
    java=tmp/"java"
    java.mkdir()
    manifest=xml.parse(MOBILE/"AndroidManifest.xml")
    ns="http://schemas.android.com/apk/res/android"
    xml.register_namespace("android",ns)
    app=manifest.find("application")
    if not app_id:
        for act in app.findall("activity"):
            if act.get("{"+ns+"}name") == ".wxapi.WXEntryActivity":
                app.remove(act)
    manifest.write(tmp/"AndroidManifest.xml",encoding="utf-8")
    run(aapt,"compile","--dir",MOBILE/"res","-o",tmp/"res.zip")
    run(aapt,"link","-I",android,"--manifest",tmp/"AndroidManifest.xml","--java",java,
        "--auto-add-overlay","-o",tmp/"linked.apk",tmp/"res.zip")
    build="package cn.digitalhuman.companion;\npublic final class BuildInfo { public static final String APP_ID=\""+app_id+"\"; }\n"
    if not app_id:
        build+="final class WxShare { static boolean send(android.content.Context c,boolean m,String b,String id){return false;} }\n"
    (java/"BuildInfo.java").write_text(build,encoding="utf8")
    classes=tmp/"classes"
    classes.mkdir()
    inputs=sorted(f for f in (MOBILE/"src").rglob("*.java")
                  if app_id or f.name not in ("WXEntryActivity.java","WxShare.java"))
    libs=[SDK/"zxing.jar"]+([SDK/"wx.jar"] if app_id else [])
    run(BIN/"javac.exe","-J-Xmx160m","-encoding","UTF-8","-source","8","-target","8","-Xlint:-options",
        "-classpath",os.pathsep.join(map(str,[android,*libs])),"-d",classes,*inputs,*java.rglob("*.java"))
    return compile_dex(tmp,classes,libs)


def compile_helper(tmp,kind):
    source={"reader":"ReaderActivity.java","framecheck":"FrameCheck.java"}[kind]
    mobile=MOBILE/kind
    android=SDK/"android.jar"
    run(SDK/"aapt2.exe","link","-I",android,"--manifest",mobile/"AndroidManifest.xml","-o",tmp/"linked.apk")
    classes=tmp/"classes"
    classes.mkdir()
    run(BIN/"javac.exe","-J-Xmx128m","-encoding","UTF-8","-source","8","-target","8","-Xlint:-options",
        "-classpath",android,"-d",classes,mobile/source,*([mobile/"Preview.java"] if kind=="framecheck" else []))
    return compile_dex(tmp,classes,[],helper=kind)


def compile_dex(tmp,classes,libs,*,helper=None):
    android=SDK/"android.jar"
    aapt=SDK/"aapt2.exe"
    with ZipFile(tmp/"classes.jar","w") as z:
        for f in classes.rglob("*.class"):
            z.write(f,f.relative_to(classes).as_posix())
    dex=tmp/"dex"
    dex.mkdir()
    run(BIN/"java.exe","-Xmx244m","-XX:ActiveProcessorCount=2","-cp",SDK/"r8.jar","com.android.tools.r8.D8",
        "--thread-count","1","--release","--min-api","26","--lib",android,"--output",dex,tmp/"classes.jar",*libs)
    zip_apk(tmp,companion=not helper or helper=='room')
    sign(tmp)
    final=tmp/"final.apk"
    with ZipFile(final) as z:
        assert not z.testzip() and "classes.dex" in z.namelist()
        if not helper or helper=="room":
            entry=z.getinfo("resources.arsc")
            with final.open("rb") as f:
                f.seek(entry.header_offset+26)
                offset=entry.header_offset+30+sum(struct.unpack("<HH",f.read(4)))
                assert offset%4==0 and entry.compress_type==ZIP_STORED
    meta=run(aapt,"dump","badging",final,quiet=True).decode("utf8")
    if helper:
        assert f"package: name='cn.digitalhuman.{helper}'" in meta
        if helper=="room":
            assert "launchable-activity: name='cn.digitalhuman.room.RoomActivity'" in meta
            assert "android.permission.INTERNET" in meta and "android.permission.RECORD_AUDIO" in meta
        elif helper=="reader":
            assert "android.permission.INTERNET" in meta
        else:
            assert "uses-permission:" not in meta and "launchable-activity:" not in meta
        return final
    assert "package: name='cn.digitalhuman.companion'" in meta
    assert "launchable-activity: name='cn.digitalhuman.companion.MainActivity'" in meta
    assert "minSdkVersion:'26'" in meta and "targetSdkVersion:'35'" in meta
    print(meta.splitlines()[0],flush=True)
    return final


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--offline",action="store_true")
    helpers=p.add_mutually_exclusive_group()
    helpers.add_argument("--reader",action="store_true",help="只构建专属安卓的只读移动网页查看器")
    helpers.add_argument("--framecheck",action="store_true",help="构建专属模拟器上的一次性动态读屏测试")
    p.add_argument("--check-sdk-source",action="store_true",help="Compile optional OpenSDK path without installing or distributing it.")
    args=p.parse_args()
    app_id=os.environ.get("DIGITALHUMAN_WX_APP_ID","").strip()
    if app_id and not re.fullmatch("wx[0-9a-zA-Z]{16}",app_id):
        raise RuntimeError("请核对微信开放平台的 Android AppID。不要填写 AppSecret。")
    if sys.platform!="win32":
        raise SystemExit("此签名脚本使用 Windows 用户的 DPAPI 和 Windows 版构建工具。")
    tools(bool(app_id) or args.check_sdk_source,args.offline)
    with tempfile.TemporaryDirectory(dir=SDK) as folder:
        if args.reader or args.framecheck:
            kind="reader" if args.reader else "framecheck"
            file=compile_helper(Path(folder),kind)
            out=ROOT/"var"/"android-runtime"/"packages"/(kind+".apk")
            out.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(file,out)
            print(kind,sha(out))
            raise SystemExit(0)
        file=compile_app(Path(folder),app_id or ("unregistered-build-check" if args.check_sdk_source else ""))
        if not args.check_sdk_source:
            out=ROOT/"dist"/"数字人随身.apk"
            out.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(file,out)
            out.with_suffix(".apk.sha256").write_text(sha(out)+"  "+out.name+"\n",encoding="utf8")
            print(out,out.stat().st_size)

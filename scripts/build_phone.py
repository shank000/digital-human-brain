"""Build the dedicated, signed Android client. Credentials and pairing tokens stay out of the APK."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from urllib.parse import urlsplit

from build_android import SDK, BIN, ROOT, MOBILE, tools, run, compile_dex, sha
from private_mobile import certificates, identify, verify_chain, DER


def build(tmp,origin,*,ca=None,until=0):
    addr=urlsplit(origin)
    if addr.scheme!="https" or not re.fullmatch("[a-z0-9.:-]+",addr.netloc) or origin!="https://"+addr.netloc:
        raise ValueError("需要完整 HTTPS 源站。")
    if ca is None:
        if not re.fullmatch(r"[a-z0-9-]{6,63}\.(?:trycloudflare\.com|(?:app\.)?lhr\.life)",addr.netloc):
            raise ValueError("临时入口需要当前画室已启用的域名。")
        if not time.time()<until<=time.time()+86400:raise ValueError("临时地址已过期或期限过长。")
    elif until:
        raise ValueError("本机私网证书与临时域名不能混用。")
    room=MOBILE/"room"
    res=tmp/"res"
    shutil.copytree(MOBILE/"res",res)
    (res/"xml").mkdir(exist_ok=True)
    if ca is not None:
        (res/"raw").mkdir(exist_ok=True)
        (res/"raw"/"room_ca.crt").write_bytes(ca.public_bytes(DER))
        shutil.copyfile(room/"room_network.xml",res/"xml"/"room_network.xml")
    else:
        xml=(room/"room_network.xml").read_text("utf8").replace("@raw/room_ca","system")
        (res/"xml"/"room_network.xml").write_text(xml,"utf8")
    java=tmp/"java"
    java.mkdir()
    aapt=SDK/"aapt2.exe"
    android=SDK/"android.jar"
    run(aapt,"compile","--dir",res,"-o",tmp/"res.zip")
    run(aapt,"link","-I",android,"--manifest",room/"AndroidManifest.xml","--java",java,
        "--auto-add-overlay","-o",tmp/"linked.apk",tmp/"res.zip")
    info=("package cn.digitalhuman.room;\nfinal class BuildInfo {\n"
          f" static final String PRIVATE={json.dumps(origin if ca is not None else '')};\n"
          f" static final String OUTSIDE={json.dumps(origin if ca is None else '')};\n"
          f" static final long UNTIL={int(until*1000)}L;\n}}\n")
    (java/"BuildInfo.java").write_text(info,encoding="utf8")
    classes=tmp/"classes"
    classes.mkdir()
    libs=[SDK/"zxing.jar"]
    run(BIN/"javac.exe","-J-Xmx160m","-encoding","UTF-8","-source","8","-target","8","-Xlint:-options",
        "-classpath",os.pathsep.join(map(str,[android,*libs])),"-d",classes,room/"RoomActivity.java",
        MOBILE/"src"/"cn"/"digitalhuman"/"companion"/"ScanActivity.java",*java.rglob("*.java"))
    return compile_dex(tmp,classes,libs,helper="room")


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--offline",action="store_true")
    ap.add_argument("--temporary",type=Path,help="当前临时入口的本机 link.json 文件")
    args=ap.parse_args()
    tools(False,args.offline)
    if args.temporary:
        import httpx
        status=httpx.get("http://127.0.0.1:8765/api/mobile",trust_env=False,timeout=4).json()
        chosen=json.loads(args.temporary.read_text("utf8"))
        if not status["listening"] or status["origin"]!="https://"+chosen["host"]:
            raise SystemExit("临时地址与运行中的手机网关不一致。")
        values=dict(origin=status["origin"],until=chosen["until"])
    else:
        ip,owner=identify()
        pack,ca=certificates(ip,owner)
        verify_chain(pack)
        values=dict(origin="https://"+ip,ca=ca)
    with tempfile.TemporaryDirectory(dir=SDK) as folder:
        file=build(Path(folder),**values)
        out=ROOT/"dist"/("DigitalHuman-Android-1.0.apk" if args.temporary else "DigitalHuman-Private-1.0.apk")
        out.parent.mkdir(exist_ok=True)
        shutil.copyfile(file,out)
        out.with_suffix(".apk.sha256").write_text(sha(out)+"  "+out.name+"\n",encoding="ascii")
        print(out.name,out.stat().st_size,sha(out))

if __name__=="__main__":main()

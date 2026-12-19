"""Install an isolated Windows Android SDK for the DigitalHuman AVD. No global SDK or ADB settings."""
import argparse
import hashlib
import httpx
import os
from pathlib import Path
import tempfile
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
SDK=ROOT/"var"/"android-runtime"
AVD="DigitalHuman"
IMAGE="system-images/android-30/google_apis"
ANDROID14=("sys-img/google_apis/x86_64-34_r14.zip",1563721130,"e0f6c9a0691aa27bd597d0deb1bcfdc943ac8ca7","x86_64","system-images/android-34/google_apis/x86_64")
LICENSE="https://developer.android.com/studio/terms"
BASE="https://dl.google.com/android/repository/"
# Stable channel. Checksums from repository2-3.xml and sys-img/google_apis/sys-img2-3.xml.
PARTS=(
    ("platform-tools_r37.0.3-win.zip",8188601,"7fea85bc18d0480bc81d3603952d666f49496e5a","platform-tools","platform-tools"),
    ("emulator-windows_x64-16970787.zip",456613348,"7599293267e61ce67423f87848ff8219da09258b","emulator","emulator"),
    ("sys-img/google_apis/x86_64-30_r16.zip",1438186618,"6ae21030eaadc041078444d3798e4b399f3e787d","x86_64",IMAGE+"/x86_64"),
)

def fetch(client,url,target,size):
    # Ranged requests can otherwise refer to an compressed HTTP representation
    # whose offsets aren't the ZIP offsets verified in the SDK manifest.
    step=32*1024**2
    done=target.stat().st_size if target.exists() else 0
    while done<size:
        stop=min(size,done+step)-1
        with client.stream("GET",BASE+url,headers={"Range":f"bytes={done}-{stop}"}) as res:
            res.raise_for_status()
            if res.status_code==206:
                if res.headers.get("content-range")!=f"bytes {done}-{stop}/{size}":
                    raise ValueError(f"下载分段不符 {res.headers.get('content-range')}")
            elif done or int(res.headers.get("content-length",0))!=size:
                raise ValueError("服务器不支持继续下载，请检查网络或校验下载文件。")
            with target.open("ab") as f:
                for piece in res.iter_bytes(262144):
                    done+=len(piece)
                    if done>size:
                        raise ValueError("文件长度超出官方清单")
                    f.write(piece)
        if done not in (stop+1,size):
            raise ValueError(f"文件未收全，已保留 {done} 字节，重试可继续下载。")
        print(target.name,round(100*done/size),"%",flush=True)

def install(part):
    name,size,checksum,inside,out=part
    dest=SDK/out
    if dest.is_dir():
        print("已存在",out)
        return
    target=SDK/(Path(name).name+".part")
    with httpx.Client(headers={"Accept-Encoding":"identity"},timeout=120,follow_redirects=True) as client:
        fetch(client,name,target,size)
    with target.open("rb") as f:
        actual=hashlib.file_digest(f,"sha1").hexdigest()
    if actual!=checksum:
        raise ValueError(f"{target.name} 与 Google 清单不匹配。{actual}，未解压。")
    with tempfile.TemporaryDirectory(dir=SDK) as td:
        root=Path(td)
        with ZipFile(target) as archive:
            if any(not (root/entry.filename).resolve().is_relative_to(root) for entry in archive.infolist()):
                raise ValueError("压缩包包含异常路径。")
            archive.extractall(root)
        dest.parent.mkdir(exist_ok=True,parents=True)
        (root/inside).rename(dest)
    target.unlink()
    print("校验和安装完成",out,flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--accept-sdk-license",action="store_true",help="确认已阅读并同意 "+LICENSE)
    p.add_argument("--api",type=int,choices=(30,34),default=34)
    p.add_argument("--part",choices=("adb","emulator","image","all"),default="all")
    opts=p.parse_args()
    if not opts.accept_sdk_license:
        p.error("请阅读 "+LICENSE+" ，接受协议后用 --accept-sdk-license 安装。")
    if os.name!="nt":
        raise SystemExit("该安装脚本适用于 Windows x64。")
    SDK.mkdir(parents=True,exist_ok=True)
    for which,part in zip(("adb","emulator","image"),PARTS):
        if opts.part in ("all",which):
            install(ANDROID14 if which=="image" and opts.api==34 else part)

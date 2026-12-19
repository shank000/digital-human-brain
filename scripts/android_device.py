"""Start/stop only the DigitalHuman AVD or install a named official APK into it."""
from pathlib import Path
import subprocess
import argparse
import re
import hashlib
import os
import socket
import sys
import time
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman.android import ADB,AVDS,device_name,EMULATOR,PORT,SDK,SERIAL,PACKAGES,INSTALLABLE,FRAMECHECK,adb,env,owned,run,shell


def initialize(api):
    AVD=AVDS[api]
    FOLDER=SDK/"avd"/(AVD+".avd")
    SYSIMAGE=f"system-images/android-{api}/google_apis/x86_64/"
    SETUP=FOLDER/"config.ini"
    if not EMULATOR.is_file() or not ADB.is_file() or not (SDK/SYSIMAGE/"system.img").exists():
        raise SystemExit("缺少 Android SDK 或镜像，请先运行 scripts/setup_android.py。")
    if not SETUP.exists():
        FOLDER.mkdir(parents=True,exist_ok=True)
        config=f"""AvdId={AVD}
avd.ini.displayname={AVD}
abi.type=x86_64
hw.cpu.arch=x86_64
hw.cpu.ncore=2
hw.ramSize=2048
hw.mainKeys=no
hw.keyboard=yes
hw.audioInput=no
hw.camera.back=none
hw.camera.front=none
hw.gps=no
hw.lcd.density=240
hw.lcd.height=1120
hw.lcd.width=540
hw.gpu.enabled=yes
hw.gpu.mode=host
hw.sdCard=no
hw.battery=yes
image.sysdir.1={SYSIMAGE}
PlayStore.enabled=false
tag.id=google_apis
tag.display=Google APIs
disk.dataPartition.size=4608M
vm.heapSize=192
fastboot.forceColdBoot=yes
showDeviceFrame=no
runtime.network.latency=none
runtime.network.speed=full
"""
        SETUP.write_text(config,encoding="utf8")
    avd=SDK/"avd"/(AVD+".ini")
    if not avd.exists():
        avd.write_text(f"avd.ini.encoding=UTF-8\npath={FOLDER}\npath.rel=avd\\{AVD}.avd\ntarget=android-{api}\n",encoding="utf8")
    (SDK/"user").mkdir(exist_ok=True)


def ready():
    try:
        return owned() and shell("getprop","sys.boot_completed")=="1"
    except (OSError,RuntimeError,subprocess.TimeoutExpired):
        return False


def boot(visible,gpu,memory,*,api,kernel=False,accel="on",file_ram=False,chinese=False):
    initialize(api)
    AVD=AVDS[api]
    run("start-server",timeout=15)
    if ready():
        if device_name()!=AVD:
            raise SystemExit("另一个版本的专属设备正在运行。先用 stop 正常退出，再切换版本。")
        print("数字人的安卓已就绪。")
        return
    with socket.socket() as check:
        if check.connect_ex(("127.0.0.1",PORT))==0:
            raise SystemExit(f"本机 {PORT} 已被占用或安卓还在启动，未接管其他设备。")
    args=[EMULATOR,"-avd",AVD,"-port",str(PORT),"-no-snapshot-load" if file_ram else "-no-snapshot","-no-boot-anim",
          "-no-metrics","-feature","-Vulkan","-camera-back","none","-camera-front","none","-no-audio",
          "-gpu",gpu,"-cores","2","-memory",str(memory),"-accel",accel,"-timezone","Asia/Shanghai"]
    # Some Windows emulator builds did not use the same loopback port as
    # the configured HTTP proxy. Pass only a credential-free local address.
    environment=env()
    proxy=next((v for k,v in environment.items() if k.lower()=="http_proxy"),"")
    if re.fullmatch(r"http://(?:localhost|127\.0\.0\.1):\d{1,5}/?",proxy,re.I):
        args+=["-http-proxy",proxy.rstrip("/")]
    if file_ram:
        args+=["-feature","QuickbootFileBacked"]
    if chinese:
        args+=["-change-locale","zh-CN"]
    if kernel:
        args+=["-show-kernel"]
    if not visible:
        args+=["-no-window"]
    if memory<2048 or file_ram:
        args+=["-qemu","-m",str(memory)]
        if file_ram:
            # With a cold boot QEMU otherwise maps the guest privately on Windows.
            args+=["-mem-file-shared"]
    log=SDK/"boot.log"
    with log.open("wb") as f:
        p=subprocess.Popen(args,cwd=SDK,env=environment,stdin=subprocess.DEVNULL,stdout=f,stderr=f,
                           creationflags=0 if visible else subprocess.CREATE_NO_WINDOW)
    print("正在启动",AVD,flush=True)
    for i in range(180):
        if ready() and device_name()==AVD:
            (SDK/"enabled").touch()
            print("已启动",SERIAL,shell("getprop","ro.product.cpu.abilist"),flush=True)
            return
        if p.poll() is not None:
            break
        time.sleep(1)
    raise SystemExit("没有收到安卓启动回执，查阅 var/android-runtime/boot.log")


def install(app):
    if not ready():
        raise SystemExit("没有找到已启动的数字人安卓。")
    api=int(shell("getprop","ro.build.version.sdk"))
    variant="bili64" if app=="bili" and api>=34 else app
    file=SDK/"packages"/(variant+".apk")
    if not file.is_file():
        raise SystemExit("请将官网下载的 APK 放入 "+str(file))
    tool=SDK.parent/"android-dev"/"aapt2.exe"
    if not tool.is_file():
        raise SystemExit("需要工程本地的 aapt2 检查包名，请先运行 scripts/build_android.py。")
    info=subprocess.run([tool,"dump","badging",file],capture_output=True,check=True)
    name=FRAMECHECK if app=="framecheck" else PACKAGES[app]
    if not info.stdout.startswith(("package: name='"+name+"'").encode()):
        raise SystemExit("APK 包名与指定应用不符。")
    with file.open("rb") as f:
        print("APK SHA-256",hashlib.file_digest(f,"sha256").hexdigest(),flush=True)
    # PackageManager verifies the APK signature. Never grant permissions at install.
    flags=["-t"] if app=="framecheck" else []
    if app=="framecheck" and ((SDK/"owner-review").exists() or shell("getprop","ro.hardware")!="ranchu"):
        raise SystemExit("只能在持有人结束查看后的专属模拟器部署动态页面校验工具。")
    if app=="bili" and api==30:
        # Some official builds only include 4 support libraries in x86. The
        # full V7a variant also contains libblog, required during app startup.
        with ZipFile(file) as apk:
            if "lib/armeabi-v7a/libblog.so" in apk.namelist() and "lib/x86/libblog.so" not in apk.namelist():
                flags=["--abi","armeabi-v7a"]
    result=adb("install","--no-incremental","-r",*flags,str(file),timeout=180).decode("utf8","replace")
    if "Success" not in result or "package:" not in shell("pm","path",name):
        raise SystemExit(result)
    print("已安装",name)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=("start","stop","status","install"))
    p.add_argument("--window",action="store_true",help="在独立安卓中手动完成首启或登录")
    p.add_argument("--gpu",choices=("host","software","swiftshader","auto"),default="host")
    p.add_argument("--memory",type=int,choices=(896,1024,1536,2048,3072),default=2048)
    p.add_argument("--api",type=int,choices=(30,34),default=34)
    p.add_argument("--chinese",action="store_true",help="将项目模拟器界面设为简体中文")
    p.add_argument("--file-ram",action="store_true",help="冷启动并允许将虚拟内存映射到 AVD 的快照文件")
    p.add_argument("--kernel",action="store_true",help="调试安卓首启，在本机记录内核启动输出")
    p.add_argument("--accel",choices=("on","off"),default="on")
    p.add_argument("--app",choices=[*INSTALLABLE,"framecheck"])
    a=p.parse_args()
    if a.command=="start":
        boot(a.window,a.gpu,a.memory,kernel=a.kernel,accel=a.accel,file_ram=a.file_ram,api=a.api,chinese=a.chinese)
    elif a.command=="install":
        if not a.app:
            p.error("选择一个应用 --app")
        install(a.app)
    elif a.command=="stop":
        if owned():
            print(adb("emu","kill").decode("utf8","replace").strip())
    else:
        print("数字人安卓已启动" if ready() else "设备未就绪")

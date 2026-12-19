"""Verify F-Droid and optionally install just the official client on DigitalHuman14.

First build and deploy the current public-page helper with
    python scripts/build_android.py --framecheck
    python scripts/android_device.py install --app framecheck
Then run
    python scripts/market_setup.py --install
The script never replaces an existing app or grants a permission.
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import android as device, market


def setup(install=False,refresh=False):
    def active():
        return not (device.SDK/"owner-review").exists()
    market.check_device(active)
    entries=market.catalog(active,refresh=refresh)
    app=entries.get(market.SHOP)
    if not app or app["signer"]!=market.CERT:
        raise market.MarketError("目录里没有签名匹配的 F-Droid 客户端。")
    print(f"已核对 F-Droid 官方目录。兼容应用 {len(entries)} 款。")
    market.check_device(active)
    current=device.shell("pm","path",market.SHOP,"||","true")
    if not current:
        if not install:
            print("尚未安装 F-Droid。加 --install 部署官方客户端。")
            return
        with tempfile.TemporaryDirectory(dir=market.CACHE) as tmp:
            apk=Path(tmp)/"F-Droid.apk"
            market._fetch(app["file"],apk,app["size"],active,app["hash"])
            market._apk(apk,app)
            market.check_device(active)
            if device.shell("pm","path",market.SHOP,"||","true"):
                raise market.MarketError("安装前已检测到 F-Droid，保留现有版本。")
            response=device.adb("install","--no-incremental",str(apk),timeout=90)
            if b"Success" not in response:
                raise market.MarketError("安卓未确认安装，请检查可用空间与安装权限。")
            current=device.shell("pm","path",market.SHOP)
    path=current.removeprefix("package:")
    if not re.fullmatch(r"/data/app/[~\w=-]+/org\.fdroid\.fdroid-[\w=-]+/base\.apk",path):
        raise market.MarketError("无法核实已安装客户端的文件路径。")
    if device.shell("sha256sum",path).split()[0]!=app["hash"]:
        raise market.MarketError("现有客户端和目录推荐版哈希不同，已保留原版本，请检查版本及安装来源。")
    print("已核对专用安卓客户端",market.SHOP,app["version"],app["hash"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install",action="store_true",help="仅在没有安装时部署官方市场，不打开应用或代授权")
    parser.add_argument("--refresh",action="store_true",help="立即刷新已签名的官方目录")
    args=parser.parse_args()
    try:
        setup(args.install,args.refresh)
    except (market.MarketError,OSError,subprocess.TimeoutExpired,RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc

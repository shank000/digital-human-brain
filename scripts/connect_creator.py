"""抖音网站应用的本机授权助手。凭据与回调均不进入聊天。"""
import argparse
import asyncio
from datetime import datetime
from getpass import getpass
from pathlib import Path
import secrets
import sys
import webbrowser

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman import creator


async def main():
    cli=argparse.ArgumentParser(description=__doc__)
    action=cli.add_mutually_exclusive_group()
    action.add_argument("--connect",action="store_true",help="连接审核通过的专用抖音账号")
    action.add_argument("--disconnect",action="store_true",help="移除本机授权，不删除外部内容")
    opts=cli.parse_args()
    if opts.disconnect:
        if creator.CREDENTIAL.exists():
            creator.CREDENTIAL.unlink()
        print("已移除本机凭据。可在抖音授权管理里撤销平台授权。")
        return
    if not opts.connect:
        current=creator.load()
        print(f"本机已保存授权 · {current.nickname} · 有效至 {datetime.fromtimestamp(current.expires):%Y-%m-%d %H:%M}" if current else "尚未连接。用 --connect 开始授权。")
        return
    if not sys.stdin.isatty() or sys.platform!="win32":
        raise creator.Issue("请从这台电脑的 Windows 终端运行，避免在脚本或日志里传入凭据。")
    print("适用于已获准的抖音网站应用，仅限企业内部或签约账号。确认页面上的应用和账号属于数字人的创作渠道。")
    if input("满足上述条件并有权授权该账号？输入 是 或直接回车退出。").strip()!="是":return
    key=input("网站应用的 Client Key  ").strip()
    callback=input("自己在抖音登记的 HTTPS 回调地址（不带参数）  ").strip()
    state=secrets.token_urlsafe(24)
    url=creator.consent_url(key,callback,state)
    print("请只在抖音官方网站扫码。回调页请勿再兑换授权码。")
    if not webbrowser.open(url,new=2):print("用浏览器打开下面的官方链接。\n"+url)
    code=creator.callback_code(getpass("授权后粘贴完整回调地址（隐藏）  ").strip(),callback,state)
    secret=getpass("Client Secret（隐藏，只用来兑换这一次）  ").strip()
    account=await creator.connect(key,secret,code)
    print(f"已核实昵称「{account.nickname}」 · 账号指纹 {account.ref[:8]}。不会自动投稿。")
    if input("作为专用账号保存到本机并替换以前的连接？输入 保存 或直接回车放弃。").strip()=="保存":
        account.save()
        print("已用当前 Windows 用户密钥保护。请在她的日常 → 作品 → 抖音创作里核对候选。")


if __name__=="__main__":
    try:asyncio.run(main())
    except creator.Issue as exc:raise SystemExit(str(exc)) from None
    except (KeyboardInterrupt,EOFError):raise SystemExit("已取消。") from None
    except (OSError,ValueError):raise SystemExit("请核对回调地址和当前 Windows 用户的本地写入权限。") from None

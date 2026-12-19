"""Single-user loopback host. Inference is exclusively through the DeepSeek API."""
import argparse
import asyncio
import json
import os
import socket
import time
import urllib.request
import webbrowser

# Small speech buffers and one real-time UI share this machine.
os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
from digitalhuman.config import ROOT


def local_json(url):
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=3) as result:
        return json.load(result)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def serve(port):
    """An instance marker lets the local stop shortcut request a graceful shutdown."""
    import uvicorn
    marker = ROOT / "var" / f"server-{port}.pid"
    owner = str(os.getpid())
    server = uvicorn.Server(uvicorn.Config("digitalhuman.server:app", host="127.0.0.1", port=port,
                                           access_log=False, workers=1, timeout_graceful_shutdown=5))

    async def watch():
        while not server.should_exit:
            await asyncio.sleep(.6)
            if marker.exists() and marker.read_text(encoding="ascii") == "stop " + owner:
                server.should_exit = True

    marker.write_text(owner, encoding="ascii")
    watcher = asyncio.create_task(watch())
    try:
        await server.serve()
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        if marker.exists() and marker.read_text(encoding="ascii") in (owner, "stop "+owner):
            marker.unlink()


def stop_local(port):
    marker = ROOT / "var" / f"server-{port}.pid"
    if not marker.is_file():
        print("没有找到这个工程启动的数字人服务。")
        return
    try:
        state = local_json(f"http://127.0.0.1:{port}/api/state")
    except (OSError,ValueError):
        raise SystemExit("当前端口没有可响应的数字人服务。若正在启动，请等服务就绪后再关闭。")
    if not {"emotion","revision","retrieval","journal"}.issubset(state):
        raise SystemExit("该端口不是数字人服务，没有发送关闭请求。")
    owner = marker.read_text(encoding="ascii")
    if owner.isdigit():
        marker.write_text("stop " + owner,encoding="ascii")
    for _ in range(60):
        time.sleep(.2)
        if not marker.exists():
            print("数字人已退出。")
            return
    raise SystemExit("已经请求正常退出，服务仍在处理。请查看服务日志。")


def main():
    os.chdir(ROOT)
    (ROOT / "var").mkdir(exist_ok=True)
    parser = argparse.ArgumentParser(description="数字人 · 本地数字人")
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--open", action="store_true", help="启动后打开默认浏览器")
    parser.add_argument("--stop", action="store_true", help="请求本项目在指定端口的服务正常退出")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口应在 1 到 65535 之间")
    if args.stop:
        return stop_local(args.port)
    ui = f"http://127.0.0.1:{args.port}"
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", args.port)) == 0:
            try:
                if "emotion" in local_json(ui + "/api/state"):
                    print("数字人已在运行", ui)
                    if args.open:
                        webbrowser.open(ui)
                    return
            except (OSError, ValueError, TypeError):
                pass
            raise SystemExit(f"端口 {args.port} 已被占用，请使用 --port 指定其他端口")
    print("数字人的房间", ui, flush=True)
    from digitalhuman import dsh
    try:
        dsh.prepare()
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    if args.open:
        import threading
        def open_room():
            for _ in range(60):
                try:
                    local_json(ui + "/api/state")
                    webbrowser.open(ui)
                    return
                except (OSError, ValueError):
                    time.sleep(.35)
        threading.Thread(target=open_room, daemon=True).start()
    # A browser closing an idle connection can leave Proactor's wait_closed()
    # pending on Windows (WinError 10054). This service needs sockets only.
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop if os.name=="nt" else None) as loop:
        loop.run(serve(args.port))


if __name__ == "__main__":
    main()

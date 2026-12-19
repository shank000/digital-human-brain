"""Verify the same launcher a local user runs, with no second LLM or personal data."""
import json
import os
import socket
import struct

from websockets.sync.client import connect
import subprocess
import sys
import time

from digitalhuman.config import ROOT
from run import free_port, local_json


def test_launch_reopen_stop(tmp_path):
    port = free_port()
    command = [sys.executable, str(ROOT / "run.py"), "--port", str(port)]
    env = {**os.environ, "DIGITALHUMAN_DB": str(tmp_path/"launcher.db"), "PYTHONUTF8":"1"}
    env["DEEPSEEK_API_KEY"]=""
    host = f"http://127.0.0.1:{port}"
    app = subprocess.Popen(command, env=env, cwd=ROOT,
                           stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    try:
        for _ in range(90):
            if app.poll() is not None:
                raise AssertionError(app.stderr.read().decode("utf-8","replace"))
            try:
                data = local_json(host+"/api/state")
                assert data["model"]["status"]=="等待密钥"
                break
            except OSError:
                time.sleep(.1)
        else:
            raise AssertionError("启动服务超时")
        result = subprocess.run(command,env=env,timeout=12,check=True,capture_output=True)
        assert "已在运行" in result.stdout.decode("utf-8")
        # Simulate an aborted browser navigation and a second tab still attached
        # when the Windows shortcut requests graceful shutdown.
        with socket.create_connection(("127.0.0.1",port),timeout=3) as page:
            page.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            assert b"200" in page.recv(200)
            page.setsockopt(socket.SOL_SOCKET,socket.SO_LINGER,
                            struct.pack("HH" if os.name=="nt" else "ii",1,0))
        with connect(host.replace("http:","ws:")+"/ws",proxy=None,open_timeout=4) as tab:
            assert json.loads(tab.recv(timeout=4))["phase"]=="idle"
            subprocess.run(command+["--stop"],env=env,timeout=16,check=True)
        assert app.wait(6)==0
        assert not (ROOT/"var"/f"server-{port}.pid").exists()
    finally:
        if app.poll() is None:
            app.terminate()
            app.wait(6)

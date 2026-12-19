"""Private Android browser access on this Windows PC's own Tailscale IPv4."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import ssl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import protected

BASE=ROOT/"var"/"mobile-private"
NET=ipaddress.ip_network("100.64.0.0/10")
PURPOSE="DigitalHuman private HTTPS leaf v1"
PORT=8767
BOOT=8788
PEM=serialization.Encoding.PEM
DER=serialization.Encoding.DER
HIDDEN=getattr(subprocess,"CREATE_NO_WINDOW",0)


def identify():
    cmd=shutil.which("tailscale.exe") or r"C:\Program Files\Tailscale\tailscale.exe"
    status=json.loads(subprocess.check_output([cmd,"status","--json"],timeout=8,creationflags=HIDDEN))
    own=status["Self"]
    ip=next((a for a in status.get("TailscaleIPs",[]) if ipaddress.ip_address(a) in NET),None)
    if status["BackendState"]!="Running" or not own.get("Online") or not ip or not own.get("ID"):
        raise RuntimeError("请先连接这台电脑原来的 Tailscale 私网。")
    with socket.socket() as test:
        test.bind((ip,0))
    return ip,own["ID"]


def create_cert(ip):
    """Issue one server leaf. Never serialize or retain the CA signing key."""
    address=ipaddress.IPv4Address(ip)
    if address not in NET and not address.is_loopback:
        raise ValueError("需要本机 Tailscale IPv4。")
    now=datetime.now(timezone.utc)
    root=ec.generate_private_key(ec.SECP256R1())
    leaf=ec.generate_private_key(ec.SECP256R1())
    def subject(name):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,name)])
    label="DigitalHuman Mobile "+os.urandom(4).hex().upper()
    owner=subject(label)
    def build(name,key,ca):
        return (x509.CertificateBuilder().subject_name(name).issuer_name(owner)
                .serial_number(x509.random_serial_number()).public_key(key.public_key())
                .not_valid_before(now-timedelta(minutes=10)).not_valid_after(now+timedelta(days=365))
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root.public_key()),False)
                .add_extension(x509.BasicConstraints(ca=ca,path_length=0 if ca else None),True)
                .add_extension(x509.KeyUsage(digital_signature=not ca,content_commitment=False,
                        key_encipherment=False,data_encipherment=False,key_agreement=False,key_cert_sign=ca,
                        crl_sign=ca,encipher_only=False,decipher_only=False),True))
    issuer=(build(owner,root,True)
            .add_extension(x509.NameConstraints([x509.IPAddress(ipaddress.ip_network(ip+"/32")),
                                                 x509.DNSName("digitalhuman.invalid")],None),True)
            .sign(root,hashes.SHA256()))
    public=(build(subject("digitalhuman.invalid"),leaf,False)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]),False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False)
            .sign(root,hashes.SHA256()))
    return issuer,public,leaf


def verify_chain(pack):
    # Validate the IP SAN and restrictions before releasing the CA file.
    from cryptography.x509.verification import PolicyBuilder,Store
    cert=x509.load_pem_x509_certificate(pack["site"].encode())
    ca=x509.load_pem_x509_certificate(pack["ca"].encode())
    builder=PolicyBuilder().store(Store([ca]))
    verifier=builder.build_server_verifier(x509.IPAddress(ipaddress.ip_address(pack["ip"])))
    verifier.verify(cert,[])


def certificates(ip,device,folder=BASE,*,prepare=False):
    path=folder/"identity.dpapi"
    if not path.exists():
        if not prepare:
            raise RuntimeError("先运行 --prepare 在这台电脑生成一次性签发的私网证书。")
        ca,site,key=create_cert(ip)
        pack=dict(ip=ip,device=device,ca=ca.public_bytes(PEM).decode(),site=site.public_bytes(PEM).decode(),
                  key=key.private_bytes(PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode())
        verify_chain(pack)
        sealed=protected.protect(json.dumps(pack).encode(),PURPOSE)
        folder.mkdir(parents=True,exist_ok=True)
        with path.open("xb") as f:f.write(sealed)
    pack=json.loads(protected.unprotect(path.read_bytes(),PURPOSE))
    if (pack['ip'],pack['device'])!=(ip,device):
        raise RuntimeError("私网地址或设备身份已改变，已停止启动。请核对 Tailscale 的设备和账号。")
    ca=x509.load_pem_x509_certificate(pack['ca'].encode())
    site=x509.load_pem_x509_certificate(pack['site'].encode())
    site.verify_directly_issued_by(ca)
    if datetime.now(timezone.utc)>=site.not_valid_after_utc:
        raise RuntimeError("私网证书已过期。请先更新手机证书。")
    return pack,ca


def info(ca):
    label=ca.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
    return label,hashlib.sha256(ca.public_bytes(DER)).hexdigest().upper()


def export(ca):
    label,sha=info(ca)
    dest=ROOT/"dist"/(label.replace(" ","-")+".crt")
    protected.atomic(dest,ca.public_bytes(DER))
    print(dest.name,sha,ca.not_valid_after_utc.date(),flush=True)
    return dest


def serve_certificate(ip,ca,*,port=BOOT,lifetime=1800):
    """Time-limited public certificate only. Never proxy HTTP or accept pairing here."""
    blob=ca.public_bytes(DER)
    label,sha=info(ca)
    name=label.replace(" ","-")+".crt"
    class Download(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            if ipaddress.ip_address(self.client_address[0]) not in NET or self.headers.get("Host")!=f"{ip}:{port}":
                return self.send_error(403)
            if self.path not in ("/","/"+name):return self.send_error(404)
            self.send_response(200)
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Type","application/x-x509-ca-cert")
            self.send_header("Content-Disposition",'attachment; filename="'+name+'"')
            self.send_header("Content-Length",str(len(blob)))
            self.end_headers()
            self.wfile.write(blob)
    deadline=time.monotonic()+lifetime
    with ThreadingHTTPServer((ip,port),Download) as server:
        server.timeout=1
        print(f"仅提供公开证书 http://{ip}:{port}/  有效 {lifetime//60} 分钟",label,sha,flush=True)
        while time.monotonic()<deadline:
            server.handle_request()


def proxy_config(ip,pack,*,port=443,upstream=PORT):
    addr=ipaddress.IPv4Address(ip)
    if (addr not in NET and not addr.is_loopback) or ip!=pack["ip"] or upstream==8765:
        raise ValueError("私网监听地址或上游不正确。")
    ranges=["127.0.0.1/32"] if addr.is_loopback else [str(NET)]
    return {
        "admin":{"disabled":True,"config":{"persist":False}},
        "apps":{
            "tls":{"certificates":{"load_pem":[{"certificate":pack["site"],"key":pack["key"]}]}},
            "http":{"servers":{"private":{
                "listen":[f"{ip}:{port}"],"protocols":["h1","h2"],
                "automatic_https":{"disable":True},"tls_connection_policies":[{"default_sni":ip}],
                "routes":[
                    {"match":[{"host":[ip],"remote_ip":{"ranges":ranges}}],"handle":[
                        {"handler":"request_body","max_size":9437184},
                        {"handler":"reverse_proxy","upstreams":[{"dial":f"127.0.0.1:{upstream}"}],"flush_interval":-1}
                    ],"terminal":True},
                    {"handle":[{"handler":"static_response","status_code":403}]}
                ]
            }}}
        }
    }


@contextmanager
def proxy(ip,pack,*,port=443,upstream=PORT):
    exe=BASE/"caddy.exe"
    if not exe.exists():raise RuntimeError("请将官方 Caddy 2 程序放入 var/mobile-private/caddy.exe。")
    payload=json.dumps(proxy_config(ip,pack,port=port,upstream=upstream)).encode()
    # Only this invocation gets the decrypted server key, via a private pipe.
    # No admin address, autosave, HTTP redirect, wildcard socket, access log or ACME.
    env={k:v for k,v in os.environ.items() if k.upper() in ("WINDIR","PATH","SYSTEMROOT","TEMP","TMP","COMSPEC")}
    env.update(APPDATA=str(BASE),HOME=str(BASE),LOCALAPPDATA=str(BASE))
    with (BASE/"proxy.log").open("ab") as log:
        proc=subprocess.Popen([str(exe),"run","--config","-"],env=env,cwd=BASE,
                          creationflags=HIDDEN,stdin=subprocess.PIPE,stdout=log,stderr=log)
        try:
            proc.stdin.write(payload)
            proc.stdin.close()
            ctx=ssl.create_default_context(cadata=pack["ca"])
            for _ in range(60):
                if proc.poll() is not None:
                    raise RuntimeError("私网代理未启动，请检查 var/mobile-private/proxy.log 和端口占用。")
                try:
                    with socket.create_connection((ip,port),timeout=1) as sock:
                        with ctx.wrap_socket(sock,server_hostname=ip):pass
                    break
                except ConnectionRefusedError:time.sleep(.1)
            else:raise TimeoutError("私网入口启动超时。")
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=6)


def start_room(ip,pack):
    import run
    for port in (8765,PORT):
        with socket.socket() as sock:
            if not sock.connect_ex(("127.0.0.1",port)):
                raise RuntimeError(f"本机端口 {port} 已占用。若画室在运行，请先正常退出再启用私网。")
    os.environ.update(DIGITALHUMAN_MOBILE_ORIGIN="https://"+ip,DIGITALHUMAN_MOBILE_PORT=str(PORT))
    print("手机版 https://"+ip+"　电脑画室 http://127.0.0.1:8765",flush=True)
    with proxy(ip,pack):
        run.main()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare",action="store_true")
    mode.add_argument("--certificate",action="store_true")
    opts=parser.parse_args()
    ip,device=identify()
    pack,ca=certificates(ip,device,prepare=opts.prepare)
    if opts.prepare:
        export(ca)
    elif opts.certificate:
        serve_certificate(ip,ca)
    else:
        start_room(ip,pack)


if __name__=="__main__":
    main()

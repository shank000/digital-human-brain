"""List, verify and restore local history. Output is always a NEW database."""
import argparse
from contextlib import closing
from datetime import datetime
from getpass import getpass
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cryptography.exceptions import InvalidTag
from digitalhuman.config import Config
from digitalhuman.vault import Vault,check,export_copy,import_copy


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",type=Path,default=Path(os.getenv("DIGITALHUMAN_DB",str(Config.db))))
    commands=p.add_subparsers(dest="action",required=True)
    commands.add_parser("list")
    commands.add_parser("backup")
    commands.add_parser("verify")
    get=commands.add_parser("restore")
    get.add_argument("--index",default=0,type=int)
    get.add_argument("--out",required=True,type=Path)
    put=commands.add_parser("export")
    put.add_argument("--out",required=True,type=Path)
    read=commands.add_parser("import")
    read.add_argument("archive",type=Path)
    read.add_argument("--out",required=True,type=Path)
    args=p.parse_args()
    v=Vault(args.db)
    if args.action=="list":
        for n,f in enumerate(v.files()):
            print(n,f.name,datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds"))
    if args.action=="backup":
        v.backup()
        print(v.status)
    if args.action=="verify":
        with closing(sqlite3.connect(v.db.as_uri()+"?mode=ro",uri=True)) as db:
            print("主库",check(db))
        with tempfile.TemporaryDirectory() as tmp:
            for n,f in enumerate(v.files()):
                print(f.name,v.restore(Path(tmp)/f"{n}.db",n))
    if args.action=="restore":
        print("新副本",v.restore(args.out,args.index))
    if args.action=="export":
        password=getpass("新口令（至少 12 位） ")
        if password!=getpass("再次输入口令 "):
            raise ValueError("口令不一致。")
        print("独立副本",export_copy(args.db,args.out,password))
        print("此副本需要你自行保管。后续从主库删除记忆不会改写这份导出。")
    if args.action=="import":
        print("新副本",import_copy(args.archive,args.out,getpass("备份口令 ")))


if __name__=="__main__":
    try:
        main()
    except (OSError,sqlite3.Error,ValueError,InvalidTag) as exc:
        raise SystemExit("备份或恢复失败，未替换现有数据库。"+(str(exc) or "密钥不匹配或文件已损坏。"))

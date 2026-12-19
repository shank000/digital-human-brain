"""F-Droid catalogue, device boundary and download receipt. No network or live ADB."""
import json
from types import SimpleNamespace
import time

import pytest

from digitalhuman import android, market, navigation
from scripts.market_catalog import select


def item(pkg="org.example.rhythm",name="节拍器",code=18):
    signer="f"*64
    manifest={"versionCode":code,"versionName":"1.8","signer":{"sha256":[signer]},
              "usesSdk":{"minSdkVersion":26,"targetSdkVersion":34},"nativecode":["arm64-v8a"]}
    version={"manifest":manifest,"file":{"name":f"/{pkg}_{code}.apk","sha256":"b"*64,"size":561678}}
    return {"metadata":{"preferredSigner":signer,"name":{"en-US":"Metronome","zh-CN":name},
                     "summary":{"zh-CN":"练习音乐"},"categories":["Music"],"authorName":"Someone","added":code},
            "versions":{"b"*64:version}}


def catalog(*packages):
    return select({"repo":{"address":market.REPO},"packages":{pkg:item(pkg) for pkg in packages}})


def first():
    return catalog("org.example.rhythm")["org.example.rhythm"]


@pytest.mark.parametrize("line,move,query",[
    ("数字人，打开手机里的应用市场","open",""),
    ("打开F-Droid","open",""),
    ("去应用市场搜一下节拍器","catalog","节拍器"),
    ("去应用商店看看","catalog",""),
    ("在应用商店里下载 org.example.rhythm","download","org.example.rhythm"),
    ("从手机的应用市场下载一个节拍器","download","节拍器"),
])
def test_market_routes_are_scoped(line,move,query):
    assert navigation.request(line)==navigation.command(move,"fdroid",query)


@pytest.mark.parametrize("line",[
    "别在应用市场下载节拍器","在应用市场下载节拍器并且支付","他让我去应用市场下载节拍器",
    "能不能在应用市场下载http://example.org","在应用市场下载 ../evil.apk","在应用市场下载 org.good.name;id",
    "去应用市场搜一下我的手机号13812345678","如果去应用市场下载节拍器","应用市场下载好了没？",
    "应用市场下载节拍器然后同意","应用市场下载节拍器并登录","用应用市场购买会员",
    "在应用市场查一下支付密码","应用市场下载 sk-example-secret","你刚刚在应用市场下载了啥",
])
def test_no_payment_interpolation_or_unsupported_actions(line):
    assert navigation.request(line) is None


def test_market_does_not_install_qq_or_expose_private_packages():
    assert navigation.request("去应用商店安装QQ")==navigation.command("market","play")
    assert "fdroid" in android.PACKAGES
    assert "fdroid" not in android.INSTALLABLE
    assert not {"qq","play","wechat"} & set(android.PACKAGES)
    state=SimpleNamespace(public=lambda:{"connected":True,"apps":{"fdroid":"F-Droid","reader":"安卓网页"}})
    assert navigation.target_request(state,"去应用商店安装QQ",[],2)==navigation.command("qqpage","reader")
    assert "F-Droid" in navigation.software(state,"安装QQ了吗",[],2)["应用商店"]


@pytest.mark.parametrize("mode",["signature","file","old","new","abi","vuln","beta"])
def test_selector_checks_release_channel_signer_and_api_level(mode):
    app=item()
    v=app["versions"]["b"*64]
    m=v["manifest"]
    if mode=="signature":m["signer"]["sha256"]=["e"*64]
    if mode=="file":v["file"]["sha256"]="c"*64
    if mode=="old":m["usesSdk"]["targetSdkVersion"]=21
    if mode=="new":m["usesSdk"]["minSdkVersion"]=35
    if mode=="abi":m["nativecode"]=["armeabi-v7a"]
    if mode=="vuln":v["antiFeatures"]={"KnownVuln":{}}
    if mode=="beta":v["releaseChannels"]=["Beta"]
    assert not select({"repo":{"address":market.REPO},"packages":{"org.example.rhythm":app}})


def test_search_is_local_and_ambiguous_names_need_a_package_id():
    rows=catalog("org.example.one","org.example.two")
    for term in ("节拍器","音乐","Metronome","Music",""):
        assert len(market.matches(rows,term,download=False))==2
    for term in ("节拍","节拍器","例子","org.example.none","https://malicious.tld/",""):
        with pytest.raises(market.MarketError):
            market.matches(rows,term,download=True)
    [pick]=market.matches(rows,"org.example.two",download=True)
    assert pick==rows["org.example.two"]
    assert not market.detail(pick,["节拍器","作者：Someone","上次更新：昨天 (1.23 MB)"])
    assert market.detail(pick,["节拍器","作者：Someone","练习音乐","上次更新：昨天 (0.56 MB)"])
    assert not market.detail(pick,["节拍器","安装"])


def test_signature_descriptor_requires_pinned_signer_timestamp_and_filename(monkeypatch):
    data=dict(timestamp=int(time.time()*1000),index=dict(name="/index-v2.json",sha256="a"*64,size=91))
    cert=market.CERT
    monkeypatch.setattr(market,"_verify",lambda *_:(cert,json.dumps(data).encode()))
    assert market._entry(None)[0]==data["index"]
    cert="0"*64
    with pytest.raises(market.MarketError,match="证书"):market._entry(None)
    cert=market.CERT
    data["index"]["name"]="/other.json"
    with pytest.raises(market.MarketError,match="不完整"):market._entry(None)
    data["index"]["name"]="/index-v2.json"
    data["timestamp"]-=8*86400*1000
    with pytest.raises(market.MarketError,match="过期"):market._entry(None)


def test_only_project_owned_unattended_emulator(tmp_path,monkeypatch):
    monkeypatch.setattr(android,"SDK",tmp_path)
    monkeypatch.setattr(android,"device_name",lambda:"DigitalHuman")
    with pytest.raises(market.MarketError):market.download(first(),lambda:True)
    monkeypatch.setattr(android,"device_name",lambda:"DigitalHuman14")
    (tmp_path/"owner-review").touch()
    with pytest.raises(market.MarketError):market.download(first(),lambda:True)
    (tmp_path/"owner-review").unlink()
    with pytest.raises(market.MarketError):market.download(first(),lambda:False)


def test_mismatched_or_public_page_never_proves_installation():
    def mode(strings):
        nodes="".join('<node package="org.fdroid.fdroid" text="'+s+'" />' for s in strings)
        return android.inspect_tree("<hierarchy>"+nodes+"</hierarchy>",market.SHOP)[0]
    assert mode(["F-Droid","发现","新应用","最近更新","设置","我的应用"])=="public"
    assert mode(["节拍器","作者：Someone","上次更新：今天","返回","分享","安装"])=="public"
    assert mode(["F-Droid","设置","自定义存储库"])=="private"
    assert mode(["我的应用","节拍器"])=="private"
    assert mode(["F-Droid","新应用","输入密码"])=="private"
    scene={"这次安卓操作":"从 F-Droid 下载 · 节拍器","本轮外部资料":{"当前应用":"F-Droid","状态":navigation.VERIFIED}}
    assert navigation.contradiction("安装好了",scene)
    assert navigation.contradiction("已经下载了",scene)
    scene["本轮外部资料"]["文件"]="/sdcard/Download/org.example.rhythm_18.apk"
    assert not navigation.contradiction("下载好了，还没安装。",scene)
    assert navigation.contradiction("安装完成",scene)


def test_download_reuses_only_identical_file_and_never_overwrites(monkeypatch):
    data=first()
    monkeypatch.setattr(market,"check_device",lambda _:None)
    monkeypatch.setattr(market,"_existing",lambda _:data["hash"])
    assert market.download(data,lambda:True)==("/sdcard/Download/org.example.rhythm_18.apk",True)
    monkeypatch.setattr(market,"_existing",lambda _:"x"*64)
    with pytest.raises(market.MarketError,match="保留原文件"):market.download(data,lambda:True)
    with pytest.raises(market.MarketError):market.download(dict(data,file="/other.apk"),lambda:True)


def test_unknown_package_link_or_unsafe_path_cannot_write_to_device(monkeypatch):
    monkeypatch.setattr(market,"check_device",lambda _:None)
    data=first()
    for bad in ("https://example.org/repo/app.apk","/../app.apk","/other_18.apk","/org.example.rhythm_12.apk"):
        with pytest.raises(market.MarketError):market.download(dict(data,file=bad),lambda:True)
    monkeypatch.setattr(market,"_existing",lambda _:data["hash"])
    assert market.download(dict(data,file="/org.example.rhythm_18_8abc001.apk"),lambda:True)[1]


def test_cached_or_incomplete_stream_does_not_claim_a_download(monkeypatch,tmp_path):
    import hashlib
    import contextlib
    import httpx
    content=b"sample receipt"
    @contextlib.contextmanager
    def response(*args,**kwargs):
        yield httpx.Response(200,content=content,request=httpx.Request("GET",market.REPO+"/test.apk"))
    monkeypatch.setattr(httpx,"stream",response)
    for n,checksum in [(len(content),"1"*64),(len(content)-1,""),(len(content)+2,hashlib.sha256(content).hexdigest())]:
        with pytest.raises(market.MarketError):
            market._fetch("/test.apk",tmp_path/str(n),n,lambda:True,checksum)
    with pytest.raises(market.MarketError,match="中止"):
        market._fetch("/test.apk",tmp_path/"cancelled",len(content),lambda:False)


def test_no_result_from_wrong_foreground_or_wrong_app_detail():
    app=first()
    req={**navigation.command("download","fdroid",app["package"]),"detail":app}
    for mode,label,visible in [("private","fdroid",["节拍器","练习音乐"]),
            ("public","bili",["节拍器","练习音乐"]),("public","fdroid",["节拍器","新版浏览器"])]:
        assert not navigation.verify(req,None,(mode,label,visible,None))
    assert navigation.verify(req,None,("public","fdroid",["节拍器","练习音乐"],None))

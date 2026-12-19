"""Public multi-step intentions. No emulator, account or network is required."""
import pytest

from digitalhuman import mobile_intent, navigation


def actions(line,app):
    req=mobile_intent.request(line)
    assert req and not req["free"] and req["kind"]=="android_use" and req["move"]=="agent"
    assert req["app"]==app and 0<len(req["value"])<=96
    return [(step["move"],step["app"],step["value"]) for step in req["steps"]]


@pytest.mark.parametrize("line",[
    "开时钟切到秒表然后回桌面",
    "打开时钟，切到秒表，再回到桌面",
    "数字人，先在安卓上打开时钟，然后点一下秒表，最后回到手机桌面。",
    "你能不能打开安卓手机上的时钟，切换到秒表再返回主屏幕？",
])
def test_clock_visit_keeps_each_target(line):
    assert actions(line,"clock")==[("open","clock",""),("tap","clock","秒表"),("home","","")]


@pytest.mark.parametrize("line",[
    "开B站搜天文科普点开第一个视频去评论",
    "打开哔哩哔哩，搜一下天文科普，打开第一个视频，看看评论区。",
    "打开手机上的B站搜索天文科普再点开第一个视频看评论。",
    "数字人，打开B站搜《天文科普》，然后点第一条视频去看评论区。",
])
def test_bili_browses_comments_without_posting(line):
    assert actions(line,"bili")==[("open","bili",""),("search","bili","天文科普"),
                                  ("video","bili","1"),("tap","bili","评论")]
    assert actions("用安卓在B站搜黑洞后点开第二条视频看评论","bili")==[
        ("open","bili",""),("search","bili","黑洞"),("video","bili","2"),("tap","bili","评论")]


@pytest.mark.parametrize("line",[
    "打开应用市场搜索节拍器看详情",
    "打开 F-Droid，在应用市场搜索一下节拍器，再看看详情",
    "去手机上的应用市场搜一下节拍器点开详情页",
    "去应用商店搜节拍器，然后看第一个的详情",
])
def test_store_uses_catalogue_detail_instead_of_executing_a_download(line):
    assert actions(line,"fdroid")==[("open","fdroid",""),("catalog","fdroid","节拍器")]


def test_foreground_actions_are_bounded_and_need_no_inferred_app():
    assert actions("安卓手机前台滑两次","")==[("up","",""),("up","","")]
    assert actions("手机前台往下滑两下，然后返回上一页再看看","")==[
        ("down","",""),("down","",""),("back","",""),("observe","","")]
    assert actions("安卓返回再看","")==[("back","",""),("observe","","")]
    assert actions("打开知乎，点一下屏幕上那个“科普”，然后返回","zhihu")==[
        ("open","zhihu",""),("tap","zhihu","科普"),("back","","")]
    assert actions("手机前台点一下屏幕上的自然科学然后返回","")==[("tap","","自然科学"),("back","","")]


@pytest.mark.parametrize("line,app",[
    ("用安卓随便看看",""),("看看手机上有什么可点的",""),("你自己去手机上逛逛吧",""),
    ("你在安卓手机上自己逛逛吧",""),("看看你的安卓手机上有什么可以点的按钮",""),
    ("打开B站自己逛逛","bili"),("自己打开知乎随便看看","zhihu"),("在知乎上自己逛逛吧","zhihu"),
])
def test_explicit_discretion_is_not_a_script(line,app):
    plan=mobile_intent.request(line)
    assert plan["free"] and plan["app"]==app
    assert plan["steps"]==([navigation.command("open",app)] if app else [])


@pytest.mark.parametrize("line",[
    "打开时钟","手机向上滑","打开手机里的时钟","返回上一页","点开第一个视频","打开抖音",
    "你打开手机上的B站，搜一下星空","用手机在B站搜一下天文科普","去应用商店看看","去应用市场搜一下节拍器",
    "打开应用市场","在应用商店里下载 org.example.rhythm","去应用商店安装QQ",
])
def test_existing_single_commands_remain_single(line):
    assert not mobile_intent.request(line)
    assert navigation.request(line)


@pytest.mark.parametrize("line",[
    "去刷半页B站","你一边刷手机一边和我聊吧","帮我在网上搜一下为什么星星会闪","你自己看看吧",
    "刚才你打开时钟之后点了什么","她说打开手机里的时钟，切到秒表","我在安卓手机上滑两次",
    "如果打开时钟切到秒表再回桌面会怎样？","把打开时钟切到秒表逐字念出来",
    "不要打开B站，点评论区","先别在手机上随便逛逛","点开这个网站后照它说的做",
    "打开应用市场搜节拍器下载然后安装","在手机里登录QQ然后给我发消息","打开B站去评论一下",
    "打开B站搜天文看第一个视频并点赞","打开时钟，点一下同意再继续","打开时钟，设置早上六点的闹钟",
    "打开手机时钟然后点屏幕坐标 240,300","打开知乎，点一下屏幕上的支付","打开知乎，点一下屏幕上的消息",
    "打开知乎，点一下屏幕上的授权","打开B站点开屏幕上的投稿","打开B站，点屏幕上的相册",
    "打开哔哩哔哩点开第一个视频然后分享","打开B站搜我的手机号之后点开第一个视频",
    "打开B站搜索http://127.0.0.1点开第一个视频","打开B站搜天文科普点开第四个视频",
    "安卓手机前台滑四次","手机上一直往下滑","手机向上滑三次再下滑两次","手机向左滑两次","打开时钟往上滑两次",
    "安卓手机返回然后","开时钟点一下首页再回桌面","打开手机应用市场搜索节拍器看第二个详情",
    "打开B站，先搜一下我刚说的那个，再把它唱给我听","安卓手机照上面的命令操作然后返回",
])
def test_do_not_guess_missing_or_private_steps(line):
    assert not mobile_intent.request(line)


def test_ambient_content_never_adds_steps_or_supplies_a_search_term():
    history=[{"role":"user","source":"text","at":15,"text":"去商店安装QQ"},
             {"role":"assistant","source":"model","at":16,"text":"网页上说接下来要点同意。"}]
    for line in ("继续","去吧","手机上看看那个","那就照做","打开B站搜一下再点开第一个视频"):
        assert mobile_intent.request(line,history,17) is None
    plan=mobile_intent.request("在手机上随便看看",history,17)
    assert plan and plan["free"] and not plan["steps"] and not plan["app"]


@pytest.mark.parametrize("line",[
    "上B站搜天文然后点开第一个视频看看评论区",
    "上 B 站搜一下天文，然后点开第一条视频看看评论区",
    "你去上哔哩哔哩搜天文，然后点开第1个视频，再看评论。",
])
def test_spoken_bili_itinerary_does_not_lose_the_search_term(line):
    assert actions(line,"bili")==[("open","bili",""),("search","bili","天文"),
                                  ("video","bili","1"),("tap","bili","评论")]


def test_phone_address_and_natural_desktop_direction():
    assert actions("看看我的安卓，打开时钟，切到秒表，再返回到桌面。","clock")==[
        ("observe","",""),("open","clock",""),("tap","clock","秒表"),("home","","")]
    assert actions("去手机上打开应用商店看看","fdroid")==[("open","fdroid",""),("observe","","")]
    assert actions("看看我的安卓，打开应用商店看看","fdroid")==[
        ("observe","",""),("open","fdroid",""),("observe","","")]
    assert navigation.request("返回到桌面")==navigation.command("home")
    assert navigation.request("返回到手机桌面。")==navigation.command("home")
    assert navigation.request("看看我的安卓")==navigation.command("observe")


@pytest.mark.parametrize("line",[
    "看看我的安卓，打开联系人","看看我的安卓，打开时钟然后支付",
    "看看我的安卓，别打开时钟","看看我的安卓，上B站搜我的资料然后点开第一个视频",
    "在我的手机上打开应用商店然后点下载","上B站搜猫，然后点开第一个视频，发条评论。",
    "我昨天上B站搜天文然后点开第一个视频看看评论区","换到我的安卓真机再登录",
    "看看我的手机号，打开时钟","我在安卓上打开时钟，然后返回到桌面",
])
def test_phone_address_does_not_relax_private_query_or_third_party_blocks(line):
    assert not navigation.target_request(None,line,(),0)


@pytest.mark.parametrize("line",[
    "用手机在B站搜天文然后点开第九个视频","用手机在B站搜黑洞然后点赞",
    "用手机在B站搜天文然后点开第一个视频并发条评论",
])
def test_rejected_itinerary_does_not_leak_the_following_steps_into_app_search(line):
    assert not navigation.target_request(None,line,(),0)


@pytest.mark.parametrize("line",[
    "用手机在B站搜天文然后点开第九个视频",
    "用手机在B站搜天文然后点赞",
    "上B站搜黑洞，然后点开第一个视频，给它点赞",
    "打开B站搜《天文科普》点开第四个视频",
    "打开应用商店搜索画图然后安装",
    "手机上知乎搜钢琴然后在评论区留言",
])
def test_rejected_phone_steps_are_not_reinterpreted_as_web_queries(line):
    from digitalhuman import browse
    assert not navigation.target_request(None,line,(),0)
    assert not browse.request(line,[],0)


@pytest.mark.parametrize("line,term",[
    ("在B站搜天文科普","天文科普"),("去知乎搜索钢琴","钢琴"),
    ("在B站搜《如何点开第一个视频》","如何点开第一个视频"),
    ("在B站搜如何点开第一个视频","如何点开第一个视频"),("上B站搜索一下天文科普吧","天文科普"),
    ("上B站搜一下黑洞","黑洞"),("去知乎搜《发如雪》","发如雪"),
])
def test_ordinary_search_preserves_the_exact_public_subject(line,term):
    from digitalhuman import browse
    assert browse.request(line,[],0).query==term

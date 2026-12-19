"""Concurrent feelings and action tendencies for a fictional character.

Only closed vocabulary and strengths enter her memory. Neither another
person's probable intentions nor an unverified cause is a personal fact.
The weights and lifetimes below are character design, not psychometrics.
"""
from collections import defaultdict
import math
from . import routine, personality, social_mind, engagement

# Muscle / timbre channels, pleasant and unpleasant activation, tendency.
# Positive and negative activation remain independent, including at equal levels.
BASE={
    "平静":(.28,0.,"倾听"), "亲近":(.75,.04,"亲近"), "欣喜":(.96,0.,"分享"),
    "好奇":(.55,.08,"了解"), "担心":(.10,.69,"陪伴"), "难过":(0.,.84,"保留"),
    "困惑":(.10,.39,"求证"), "不耐烦":(0.,.64,"设限"), "生气":(.02,.91,"争辩"),
    "惊讶":(.26,.22,"求证"), "不安":(.04,.68,"求证"), "疲倦":(.03,.42,"休息"),
    "慌张":(.03,.86,"自护"), "害怕":(.01,.96,"自护"),
}
# Primary and secondary expressive components; seconds for the slower residue;
# characteristic impulse, and a vocal colour if the speaker did not select one.
NOTES={
    "心疼":("担心","亲近",720,"陪伴","轻声"),
    "牵挂":("担心","好奇",1100,"了解","试探"),
    "思念":("亲近","难过",1300,"亲近","轻声"),
    "依恋":("亲近","不安",1100,"亲近","轻声"),
    "不舍":("难过","亲近",900,"亲近","轻声"),
    "感动":("亲近","欣喜",780,"表达","轻声"),
    "感激":("亲近","平静",700,"表达","认真"),
    "安心":("平静","亲近",460,"倾听","释然"),
    "释然":("平静","欣喜",440,"表达","释然"),
    "欣慰":("欣喜","平静",660,"分享","释然"),
    "满足":("平静","欣喜",520,"独处","释然"),
    "期待":("好奇","欣喜",370,"了解","试探"),
    "雀跃":("欣喜","惊讶",180,"分享","打趣"),
    "惊喜":("惊讶","欣喜",150,"分享","惊住"),
    "得意":("欣喜","好奇",330,"玩闹","打趣"),
    "自豪":("欣喜","亲近",820,"分享","认真"),
    "骄傲":("欣喜","好奇",620,"分享","得意"),
    "自满":("欣喜","平静",360,"自夸","得意"),
    "好笑":("欣喜","困惑",140,"玩闹","打趣"),
    "敬佩":("亲近","惊讶",550,"了解","认真"),
    "敬畏":("惊讶","害怕",340,"求证","惊住"),
    "感慨":("平静","难过",560,"表达","轻声"),
    "怀念":("亲近","难过",920,"分享","轻声"),
    "害羞":("亲近","困惑",240,"保留","试探"),
    "羞怯":("亲近","不安",265,"保留","轻声"),
    "胆怯":("不安","害怕",340,"自护","试探"),
    "忐忑":("不安","好奇",265,"求证","试探"),
    "难堪":("难过","不安",465,"保留","轻声"),
    "尴尬":("困惑","不安",200,"保留","试探"),
    "犹豫":("困惑","担心",180,"求证","试探"),
    "心虚":("不安","困惑",330,"保留","试探"),
    "内疚":("难过","担心",850,"修复","轻声"),
    "懊恼":("不耐烦","难过",480,"修复","认真"),
    "遗憾":("难过","平静",740,"表达","轻声"),
    "委屈":("难过","生气",880,"表达","不服"),
    "失落":("难过","疲倦",770,"亲近","轻声"),
    "孤单":("难过","亲近",1120,"亲近","试探"),
    "挫败":("难过","不耐烦",480,"独处","认真"),
    "无奈":("疲倦","困惑",340,"表达","释然"),
    "吃醋":("不耐烦","不安",380,"求证","反问"),
    "别扭":("不耐烦","亲近",350,"保留","不服"),
    "气恼":("生气","困惑",400,"争辩","反问"),
    "反感":("生气","不耐烦",620,"设限","认真"),
    "戒备":("不安","生气",530,"自护","认真"),
    "紧张":("不安","惊讶",280,"求证","试探"),
    "后怕":("害怕","不安",430,"自护","轻声"),
    "无聊":("疲倦","好奇",210,"探索","打趣"),
    "发怵":("不安","害怕",130,"求证","试探"),
    "惊恐":("害怕","惊讶",185,"自护","惊惧"),
    "恐慌":("慌张","害怕",240,"自护","惊惧"),
    "战栗":("害怕","不安",235,"自护","颤声"),
    "无助":("难过","不安",620,"亲近","无力"),
    "灰心":("难过","疲倦",720,"休息","轻声"),
    "绝望":("难过","疲倦",980,"自护","无力"),
    "愤怒":("生气","不耐烦",520,"设限","严肃"),
    "嫌弃":("不耐烦","困惑",145,"设限","反问"),
    "酸涩":("难过","亲近",590,"保留","轻声"),
    "不甘":("生气","难过",580,"争辩","不服"),
    "窃喜":("欣喜","亲近",280,"玩闹","打趣"),
    "兴奋":("欣喜","好奇",290,"分享","雀跃"),
    "错愕":("惊讶","困惑",120,"求证","惊住"),
    "无语":("不耐烦","困惑",190,"保留","冷幽默"),
    "郑重":("平静","担心",180,"表达","严肃"),
    "玩心":("欣喜","好奇",135,"玩闹","打趣"),
}
# A kind expression need not feel pleasant (e.g. concern or separation).
# Semantic appraisal is independent of the face rig. The numbers are
# artistic priors for this role, not measured ratings of Chinese words.
VALENCE={
    "心疼":(.10,.73),"牵挂":(.12,.47),"思念":(.29,.51),"依恋":(.57,.21),"不舍":(.23,.71),
    "感动":(.80,.19),"感激":(.82,.02),"安心":(.63,.02),"释然":(.66,.09),"欣慰":(.81,.03),
    "满足":(.79,.01),"期待":(.73,.09),"雀跃":(.98,.02),"惊喜":(.91,.06),"得意":(.81,.06),
    "骄傲":(.89,.04),"自满":(.84,.06),"羞怯":(.35,.36),"胆怯":(.04,.73),"忐忑":(.17,.59),"难堪":(.01,.74),
    "自豪":(.93,.01),"好笑":(.83,.03),"敬佩":(.73,.02),"敬畏":(.33,.35),"感慨":(.29,.29),
    "怀念":(.49,.41),"害羞":(.41,.25),"尴尬":(.03,.62),"犹豫":(.08,.34),"心虚":(.02,.65),
    "内疚":(.01,.83),"懊恼":(.02,.78),"遗憾":(.04,.62),"委屈":(.01,.87),"失落":(.02,.77),
    "孤单":(.03,.76),"挫败":(.01,.82),"无奈":(.05,.54),"吃醋":(.04,.64),"别扭":(.12,.46),
    "气恼":(.02,.82),"反感":(.01,.91),"戒备":(.02,.64),"紧张":(.06,.63),"后怕":(.04,.84),
    "无聊":(.04,.39),"发怵":(.03,.55),"惊恐":(0.,.96),"恐慌":(.01,.94),"战栗":(.02,.90),
    "无助":(.01,.82),"灰心":(.03,.72),"绝望":(0.,.99),"愤怒":(.02,.96),"嫌弃":(.06,.59),
    "酸涩":(.21,.61),"不甘":(.04,.72),"窃喜":(.85,.09),"兴奋":(.96,.04),"错愕":(.09,.34),
    "无语":(.08,.46),"郑重":(.18,.16),"玩心":(.82,.05)
}
AIMS=("倾听","陪伴","了解","安抚","求证","表达","亲近","分享","玩闹","修复","争辩",
      "设限","保留","独处","休息","探索","创作","照料","自护","帮忙","自夸","反讽","坦白","逞强")
# Possible communicative acts. These are deliberately never written to SQLite.
BIDS=("倾诉","求陪伴","想被问","求助","求安慰","分享","讨论","邀约","试探","求关注","求证",
      "逗趣","埋怨","澄清","和好","只是听听","希望安静","暂不细说","换话题","告别","拒绝")
CONFLICTS=(("坦白","保留"),("坦白","自护"),("自夸","保留"),("反讽","修复"),("亲近","保留"),("表达","保留"),("了解","保留"),("陪伴","独处"),
           ("陪伴","设限"),("亲近","设限"),("表达","休息"),("安抚","争辩"),("玩闹","自护"),("分享","休息"),("探索","休息"))
# Reading can leave mixed feelings. Personal trust never changes because
# of an external article. Primary channels remain valid face/voice targets.
READING={
    "好笑":("欣喜","good_news",.43),"惊喜":("欣喜","good_news",.55),
    "敬佩":("亲近","curious",.37),"感动":("亲近","soothe",.48),
    "感慨":("平静","rain",.05),"遗憾":("难过","loss",-.33),
    "心疼":("担心","strain",-.39),"气恼":("生气","impatient",-.47),
    "不安":("不安","correction",-.42),"困惑":("困惑","puzzled",-.11),
    "失落":("难过","loss",-.46),"安心":("平静","soothe",.39),"好奇":("好奇","curious",.24)}
ENVIRONMENT={"monotony":"无聊","noticed":"好奇","read":"好奇","learn":"期待","work":"自豪","unfinished":"遗憾","setback":"挫败",
             "ease":"安心","journal":"感慨","sleep":"安心","meal":"满足","repair":"释然",
             "shower":"感慨","clearing":"释然","ponder":"好奇"}
# Semantic variants are collapsed only at this structured boundary. Free text
# from the actual conversation is not rewritten.
ALIASES={"恐惧":"害怕","惧怕":"害怕","震惊":"错愕","惊慌":"慌张","惊惧":"惊恐","慌乱":"慌张",
         "讶异":"惊讶","委屈了":"委屈","无望":"绝望","愤懑":"愤怒","发怒":"生气","不爽":"气恼","被冒犯":"反感","恼怒":"生气","火大":"愤怒","气愤":"愤怒","烦躁":"不耐烦","恼火":"气恼","认真":"郑重","愧疚":"内疚","欣喜若狂":"雀跃","难为情":"害羞","开心":"欣喜","关心":"牵挂",
         "自我感觉良好":"自满","沾沾自喜":"得意","怯懦":"胆怯","胆小":"胆怯","怯场":"胆怯","局促":"羞怯","羞涩":"羞怯","尴尬难堪":"难堪",
         "炫耀":"自夸","显摆":"自夸","自吹自擂":"自夸","说反话":"反讽","阴阳怪气":"反讽","阴阳怪调":"反讽","嘴硬":"逞强","吐露":"坦白",
         "弄清":"了解","陪聊":"陪伴","想聊天":"求陪伴","想被陪伴":"求陪伴","解释":"澄清",
         "安慰":"安抚","被理解":"倾诉","想被关注":"求关注","想被安慰":"求安慰","关怀":"陪伴"}

def bounded(x):
    return round(min(1.,max(0.,x)),3)


# Six anchors are descriptions of points along a continuous scale, not modes
# or diagnoses. Fear and loss of hope can occur together or separately.
GRADES={
    "害怕":("隐约发毛","有点发怵","害怕起来","心里发慌","惊恐","极度恐惧"),
    "绝望":("泄气","有些灰心","看不到办法","快没力气了","心灰意冷","深感绝望"),
    "生气":("不太舒服","有点恼","气不过","明显恼火","愤怒","怒不可遏"),
    "难过":("心里一沉","心里发酸","难过起来","伤心","悲痛","悲恸"),
    "欣喜":("有点甜","高兴","喜悦","兴奋","雀跃","欣喜若狂"),
    "好奇":("留了点心","有些好奇","想知道","很想弄懂","着迷","迫不及待"),
    "亲近":("不见外","有好感","觉得亲切","信赖","很亲近","深深依恋"),
    "惊讶":("有些意外","意外","吃惊","愣住","震惊","惊呆"),
    "不耐烦":("有些烦","不耐烦","烦躁","嫌烦","很烦","忍无可忍"),
    "担心":("有些挂心","放心不下","担忧","焦急","焦虑","心急如焚"),
    "疲倦":("有点乏","犯困","困倦","很困","直打瞌睡","睁不开眼"),
    "困惑":("有点疑惑","没听懂","纳闷","摸不着头脑","很费解","完全想不通"),
    "不安":("不踏实","忐忑","紧张","心神不宁","焦躁","坐立难安"),
    "慌张":("乱了一下","有点慌","心慌","慌乱","惊慌","慌得失措"),
    "平静":("缓过一点","稍平复","平稳","安静","安定","沉静"),
    # A shared expression channel doesn't mean the same thing to the speaker.
    # For example, gratitude doesn't turn into attachment as it grows stronger.
    "心疼":("心里一紧","有点心疼","心疼起来","挺心疼","很心疼","心疼得厉害"),
    "牵挂":("偶尔想起","有点挂念","时常惦记","放心不下","一直挂心","牵肠挂肚"),
    "思念":("偶尔念起","有点想念","挺想念","很想念","特别想念","思念得厉害"),
    "依恋":("有点留恋","想靠近些","觉得依恋","有些离不开","很依恋","深深依恋"),
    "不舍":("稍有留恋","有点不舍","舍不得","挺舍不得","特别不舍","很难割舍"),
    "感动":("心里一暖","有些触动","挺感动","很感动","深受触动","感动得说不出话"),
    "感激":("心领了","有些感谢","心存感激","很感谢","特别感激","感激不尽"),
    "安心":("稍微放心","松了口气","心里踏实些","挺安心","很踏实","彻底放心"),
    "释然":("松动了一点","稍稍想开","没那么纠结","想开了","放下了","如释重负"),
    "欣慰":("有点宽心","稍感欣慰","觉得欣慰","挺欣慰","很欣慰","倍感欣慰"),
    "满足":("有点知足","还算满足","心里挺满","很知足","很满足","心满意足"),
    "期待":("有点盼头","有些期待","挺期待","盼着呢","格外期待","等不及了"),
    "雀跃":("心头一跳","有点雀跃","心里雀跃","喜不自胜","欢欣雀跃","兴奋得坐不住"),
    "惊喜":("小小意外","有点惊喜","觉得惊喜","又惊又喜","很惊喜","喜出望外"),
    "得意":("略有得意","有点小得意","暗自得意","挺得意","得意洋洋","得意忘形"),
    "自豪":("有点成就感","有些自豪","挺自豪","很骄傲","格外自豪","无比自豪"),
    "骄傲":("有点底气","暗自骄傲","挺为自己高兴","颇感骄傲","很为自己骄傲","骄傲得藏不住"),
    "自满":("有点飘","有点沾沾自喜","渐渐自满","颇为自满","有些自视过高","自满到听不进劝"),
    "羞怯":("稍显拘谨","有点不好意思","有些羞怯","羞得不敢对视","很想躲开目光","羞怯得说不出话"),
    "胆怯":("有点顾忌","微微畏缩","心里打退堂鼓","有些不敢开口","很想退回来","胆怯得不敢出声"),
    "忐忑":("有点悬","心里没底","有些忐忑","忐忑不安","心里七上八下","坐立难安"),
    "难堪":("略有不自在","不太好意思","有点下不来台","挺难堪","很难堪","恨不得躲起来"),
    "好笑":("有点逗","有点想笑","挺好笑","忍不住想笑","快憋不住笑","笑得停不下来"),
    "敬佩":("有点佩服","觉得厉害","挺佩服","很敬佩","打心里佩服","佩服得五体投地"),
    "敬畏":("心里一凛","有些敬畏","心生敬畏","肃然起敬","深感敬畏","满怀敬畏"),
    "感慨":("略有感触","有些感慨","颇有感触","挺感慨","感触很深","感慨万千"),
    "怀念":("偶尔想起","有些怀念","挺怀念","常常想起","特别怀念","念念不忘"),
    "害羞":("有点不自在","有点羞","不好意思","挺害羞","羞得想躲","羞得说不出话"),
    "尴尬":("略不自然","有点尴尬","不知怎么好","挺尴尬","下不来台","无地自容"),
    "犹豫":("稍有迟疑","有些犹豫","拿不准","反复犹豫","左右为难","完全拿不定主意"),
    "心虚":("心里一顿","有点心虚","心里没底","挺心虚","心虚得很","心虚得想躲"),
    "内疚":("有点过意不去","有些愧疚","心里有愧","很内疚","深感愧疚","愧疚难当"),
    "懊恼":("一丝懊恼","有点懊恼","怪自己大意","挺懊恼","很懊恼","懊恼不已"),
    "遗憾":("稍有遗憾","有点可惜","觉得遗憾","很可惜","深感遗憾","遗憾得难以释怀"),
    "委屈":("有点不是滋味","有点委屈","觉得委屈","挺委屈","委屈得慌","委屈得想哭"),
    "失落":("空了一下","有点失落","心里空落落","挺失落","很失落","怅然若失"),
    "孤单":("少了点热闹","有些寂寞","觉得孤单","很孤单","格外孤单","孤独得难熬"),
    "挫败":("有点受挫","不太顺心","觉得受挫","挺挫败","很受打击","挫败感很重"),
    "无奈":("有点没辙","有些无奈","拿它没办法","挺无奈","很无奈","无可奈何"),
    "吃醋":("有点酸","酸了一下","有点吃醋","挺吃醋","醋意很浓","醋意翻涌"),
    "别扭":("不太顺心","有点别扭","心里发堵","挺别扭","很别扭","怎么都不自在"),
    "气恼":("稍有不快","有点气恼","有些来气","挺恼火","气得不轻","气恼不已"),
    "反感":("不大喜欢","有些反感","觉得抵触","挺反感","很厌烦","极其反感"),
    "戒备":("稍微留意","有点防备","心有戒备","提高警惕","很警觉","高度戒备"),
    "紧张":("有些绷着","有点紧张","心里打鼓","挺紧张","紧张得慌","紧张到发僵"),
    "后怕":("回想时一紧","有点后怕","想想还怕","心有余悸","越想越怕","至今心惊"),
    "无聊":("兴致不高","有点闲","有些无聊","挺没劲","很无聊","百无聊赖"),
    "发怵":("有些不对劲","有点发毛","心里发怵","挺怵的","怵得慌","怵得想退开"),
    "惊恐":("心头一惊","有些受惊","吓了一跳","惊恐起来","极度惊恐","惊恐万分"),
    "恐慌":("开始有点慌","心里发慌","慌了神","陷入恐慌","恐慌难抑","恐慌到失措"),
    "战栗":("一阵寒意","微微发颤","开始发抖","阵阵战栗","浑身发抖","止不住地颤抖"),
    "无助":("有点没底","不知道怎么办","感到无助","很无助","孤立无援","深感无助"),
    "灰心":("有点泄气","有些灰心","没了干劲","挺灰心","很灰心","心灰意冷"),
    "愤怒":("隐隐有气","有点动气","气愤","很愤怒","怒火中烧","怒不可遏"),
    "嫌弃":("不太中意","有点嫌弃","不太看得上","挺嫌弃","很嫌弃","嫌弃得不行"),
    "酸涩":("一点酸意","心里泛酸","心里发涩","满心酸涩","酸楚难言","酸涩得想哭"),
    "不甘":("不太甘心","有点不服","心有不甘","很不甘心","怎么也不服","极不甘心"),
    "窃喜":("心里一甜","偷偷高兴","有些窃喜","暗暗高兴","心里偷着乐","快藏不住笑"),
    "兴奋":("来了点劲","有点兴奋","兴致高涨","很兴奋","兴奋不已","兴奋得停不下来"),
    "错愕":("一时没反应过来","有些错愕","愣了一下","很错愕","一下愣住","错愕得说不出话"),
    "无语":("顿了一下","有点无语","不知说什么","挺无语","实在无语","彻底无语"),
    "郑重":("稍微认真","认真了点","想认真谈","很认真","非常郑重","极其认真"),
    "玩心":("有点兴致","有点想玩","想逗个趣","玩心起来了","玩兴正浓","玩心大起"),
}
FAMILY={"惊恐":"害怕","发怵":"害怕","发慌":"害怕","恐慌":"害怕","恐惧":"害怕",
        "无助":"绝望","灰心":"绝望","战栗":"害怕","惊惶":"害怕"}
STRENGTH={"微微":.10,"隐约":.12,"轻微":.23,"轻度":.29,"有点":.31,"微":.23,
          "中度":.51,"明显":.64,"重度":.80,"强烈":.86,"极度":.97,"非常":.86}
INTENSIFIED={prefix+label:(name,amount) for prefix,amount in STRENGTH.items()
             for label,name in {**{k:k for k in (*BASE,*NOTES)},"恐":"害怕","恐惧":"害怕","惊恐":"惊恐","惧怕":"害怕"}.items()}


def interpret(name,value):
    if name in INTENSIFIED:
        return INTENSIFIED[name]
    return ALIASES.get(name,name),value


def degree(name,value):
    family=FAMILY.get(name,NOTES[name][0] if name in NOTES else name)
    band=min(5,int(bounded(value)*6))
    return {"family":family,"level":band+1,"word":GRADES[name if name in GRADES else family][band]}


def vocal_state(view):
    moods=view["feelings"]
    def strength(*keys):
        return max((moods.get(k,0.) for k in keys),default=0.)
    fear=max(strength("害怕","惊恐","恐慌","战栗"),.58*strength("慌张","后怕","发怵"),
             .84*view.get("threat",0.))
    hollow=max(strength("绝望"),.69*strength("无助"),.38*strength("灰心"))
    return {"alarm":bounded(fear),"hollow":bounded(hollow),"control":view.get("control",.5),
            "depth":max(moods.values(),default=0.)}


def affect_color(view,layer):
    voice=layer.get("nuance",{})
    alarm=voice.get("alarm",0.)
    if voice.get("hollow",0)>.57 and voice["hollow"]>=alarm*.8:
        return "无力"
    if alarm>.72 and voice["control"]<.22 and "自护" in view["aims"]:
        return "僵住"
    if alarm>.64:
        return "惊惧"
    if alarm>.33:
        return "颤声"
    return ""


def top(values,n=4,threshold=.06):
    return {k:bounded(v) for k,v in sorted(values.items(),key=lambda r:-r[1])[:n] if v>=threshold}


def weights(raw,kind):
    allowed={"felt":BASE.keys()|NOTES.keys(),"aims":AIMS,"bids":BIDS}[kind]
    out={}
    if isinstance(raw,dict):
        for k,v in raw.items():
            if not isinstance(k,str) or type(v) not in (int,float) or not 0<v<=1:
                continue
            k,v=interpret(k,v) if kind=="felt" else (ALIASES.get(k,k),v)
            if k not in allowed:
                continue
            out[k]=max(out.get(k,0),v)
    return top(out,4 if kind=="felt" else 3)


def expressive(name):
    if name in NOTES:
        a,b=NOTES[name][:2]
        return {a:.64,b:.36}
    return {name:1.} if name in BASE else {}


def temperament(s,now,day):
    """A stable baseline and a situation-dependent expression of those traits."""
    mood=s["mood"]
    tired=mood["rest"]
    if s.get("life"):
        needs=routine.needs(s["life"],now)
        tired=max(tired,.78*needs["tired"]+.22*needs["hungry"])
    tension=(day.get("tension") or {}).get("strength",0)
    ease=day.get("balance",0)
    trust=mood["trust"]-.35
    defaults=personality.expression(s,tired,day)
    shifts={"好奇心":.26*(mood["curiosity"]-.52)-.15*tired,
            "体贴":.15*trust-.22*tension,
            "主见":.20*(mood["control"]-.64)+.17*tension,
            "敏感":.18*tension+.19*tired-.12*trust,
            "玩心":.24*ease+.20*trust-.29*tired-.42*tension}
    return {k:bounded(v+shifts.get(k,0)) for k,v in defaults.items()}


def frame(moment,now):
    """Compact turn record. No free text, quotes, inferred user state or instructions."""
    felt=weights(moment.felt,"felt")
    # An accompanying feeling must not erase the actor's stated primary one.
    primary,power=interpret(moment.feeling,moment.strength)
    onset={}
    if primary in BASE.keys()|NOTES.keys() and primary not in felt:
        if not felt or primary in (*FAMILY,"害怕","绝望") or primary in NOTES:
            felt[primary]=bounded(power)
        else:
            onset[primary]=bounded(power)
    aims=weights(moment.aims,"aims")
    if moment.want in AIMS:
        aims[moment.want]=max(aims.get(moment.want,0),.60*moment.strength)
    if not (felt or aims):
        return {}
    return dict(at=now,felt=top(felt),onset=onset,aims=top(aims,3),certainty=moment.certainty,
                agency=moment.agency,control=moment.control,
                surprise=moment.surprise,threat=moment.threat)


def breath_cue(s,moment,now):
    """Express a present feeling. A previous worry can colour a release, never cause it alone."""
    def level(*names):
        primary=moment.strength if moment.feeling in names else 0.
        return max(primary,*(moment.felt.get(n,0.) for n in names))

    if max(moment.surprise,level("惊讶","惊喜"))>=.8 or moment.threat>=.88:
        return "gasp",.83
    if level("无奈","失落")>=.72:
        return "release",.83
    relief=level("释然")
    # Being at ease in everyday conversation and becoming calm after a scare
    # can carry the same label. Only the transition warrants a soft exhale.
    ease=max(relief,level("安心"))
    if ease<.6:
        return None
    previous=next((row for row in s.get("_feelings",()) if not row.get("waiting")),None)
    if previous and 0<=now-previous["at"]<180:
        prior=previous["felt"]
        if max(prior.get("释然",0),prior.get("安心",0))>=.6:
            return None
        if max(prior.get(key,0) for key in ("担心","心疼","牵挂","紧张","不安","慌张","害怕"))>=.45:
            return "release",min(.83,ease)
    return ("release",min(.83,relief)) if relief>=.7 else None


def waiting(s,now=0,moment=None):
    """At most one passing reaction to silence. Never a user event or a belief."""
    rows=s.get("_feelings",[])
    if rows and rows[0].get("waiting"):
        rows=s["_feelings"]=rows[1:]
    if moment and s["retain"] and (item:=frame(moment,now)):
        # Missing speech does not identify the agent or cause of a pause.
        item.update(waiting=True,agency="未知")
        s["_feelings"]=[item,*rows]


def strengthen(values,key,amount):
    """Saturating union. Reinforcement is weaker than the original event."""
    prev=values.get(key,0.)
    major,minor=max(prev,amount),min(prev,amount)
    values[key]=major+.28*minor*(1-major)

def presentation(s,traits,values,aims,recent):
    """Strengths of potentially competing impulses, not a script or user labels.

    Derived only from current appraisal and decaying evidence. They never feed
    back as a fresh event. Quiet company can be comfortable even at high
    introversion; fear needs independent evidence.
    """
    def feel(*names):
        return max(values.get(k,0.) for k in names)
    def wish(*names):
        return max(aims.get(k,0.) for k in names)
    trust=bounded(s["mood"]["trust"])
    pride=max(feel("骄傲","自豪","自满"),.82*feel("得意"))
    boast=wish("自夸")
    if recent.get("agency") in ("自己","共同"):
        # A sense of achievement by itself says nothing about seeking praise.
        show=min(pride,max(recent.get("aims",{}).get(k,0.) for k in ("玩闹","分享","表达")))
        boast=max(boast,show*(.44+.42*traits["玩心"]+.31*trust-.26*personality.CHARACTER["modesty"]))
    timid=max(feel("胆怯"),.65*feel("羞怯"),.55*feel("发怵"),.44*feel("忐忑"))
    exposed=max(timid,feel("难堪","羞怯"),.77*feel("害羞","心虚","别扭"))
    restraint=max(wish("保留"),exposed*(.68+.45*traits["敏感"]-.31*trust),
                  min(wish("自护"),feel("不安","胆怯","难堪","紧张")))
    speak=max(wish("坦白","表达","分享"),boast,.74*wish("亲近"),.60*wish("逞强"))
    conflict=min(speak,restraint)
    awkward=max(feel("别扭"),min(conflict,feel("委屈","害羞","难堪","羞怯","忐忑")),min(wish("逞强"),exposed))
    # An ironic impulse is explicitly appraised. Irritation alone cannot
    # turn a sincere line into a sarcastic one.
    irony=wish("反讽")
    inward=traits["内向"]
    return {k:bounded(v) for k,v in (
        ("想表达",speak),("有顾虑",restraint),("骄傲",pride),("自夸",boast),
        ("别扭",awkward),("反讽",irony),("内向",inward),("胆怯",timid))}


def profile(s,now,day,*,pending=None):
    """Appraise concurrent, short-lived reactions against slower daily experiences."""
    traits=temperament(s,now,day)
    values={}
    # Keep effects of a page, an object or an unsuccessful action apart from
    # the relationship until after deriving the impulse to challenge someone.
    incidental={}
    aims={}
    rows=s.get("_feelings",[])
    if rows and rows[0].get("waiting") and now-rows[0]["at"]>=90:
        rows=rows[1:]
    if pending:
        rows=[pending,*rows]
    reconciled=[(e["at"],e["resolved"]) for e in s.get("_affect",())
                if e["cue"] in ("hurt","marks","rush","echo",*social_mind.PRESSURE) and e.get("resolved") is not None]
    recent={}
    for i,row in enumerate(rows[:10]):
        age=now-row["at"]
        if not 0<=age<10800:
            continue
        if not i and age<180:
            recent=row
        target=incidental if row.get("agency")=="处境" else values
        repair=any(start<=row["at"]<end for start,end in reconciled)
        # The broad onset colours live delivery. Specific reported feelings
        # remain the only evidence used for a later autobiographical recall.
        if i==0 and age<90 and not repair:
            for name,power in row.get("onset",{}).items():
                if name in BASE or name in NOTES:
                    strengthen(target,name,power*math.exp(-max(0,age-4)/22))
        for name,intensity in row["felt"].items():
            if name not in NOTES and name not in BASE:
                continue
            tau=NOTES[name][2] if name in NOTES else 240
            # A pronounced initial response, then a lower, longer residue.
            # Topic changes withdraw attention but never retroactively erase an event.
            fast=math.exp(-max(0,age-5)/min(45,tau/8))*.76**i
            slow=math.exp(-age/tau)*.90**i
            impact=intensity*(.71*fast+.29*slow)
            if repair and name in ("委屈","戒备","生气","气恼","愤怒","失落","不耐烦","别扭","反感","难堪","胆怯"):
                impact*=.26
            strengthen(target,name,impact)
        for name,size in row["aims"].items():
            if name in AIMS:
                if repair and name in ("争辩","设限","自护","反讽","逞强"):
                    size*=.26
                strengthen(aims,name,size*math.exp(-age/92)*.38**i)
    if s.get("routine_on") and s.get("life",{}).get("mode")=="awake":
        fatigue=max(0.,routine.needs(s["life"],now)["tired"]-.56)
        if fatigue:
            strengthen(values,"疲倦",min(.69,1.76*fatigue))
    mixed=s.get("blend",{})
    age=now-mixed.get("at",now)
    if 0<=age<180:
        for part in mixed.get("feelings",[]):
            if part in BASE:
                strengthen(values,part,.62*math.exp(-max(0.,age-7)/48))
    for i,entry in enumerate(s.get("home",{}).get("episodes",())[:4]):
        local=entry.get("response")
        age=now-entry["at"]
        if not local or not 0<=age<900:continue
        power=local["strength"]*.76**i*math.exp(-age/95)
        strengthen(incidental,local["feeling"],power)
        if entry.get("test",{}).get("next"):
            strengthen(aims,"探索",power)
            strengthen(incidental,"好奇",.6*power)
        elif not entry["ok"]:
            strengthen(aims,"求证",.6*power)
    if s.get("retain") and s.get("phone_on"):
        for i,n in enumerate(s.get("phone",{}).get("notes",())[:4]):
            if not n.get("reaction") or n.get("status")!="read":
                continue
            age=now-n["at"]
            if not 0<=age<2400:
                continue
            for j,name in enumerate(n.get("reaction",())[:2]):
                if name in READING:
                    strength=(.53 if not j else .34)*(.7**i)*math.exp(-age/310)
                    strengthen(incidental,name,strength)
    for e in day.get("day",[]):
        if e["cue"] in ENVIRONMENT:
            strengthen(incidental,ENVIRONMENT[e["cue"]],e["strength"]*.42)
    if issue:=day.get("tension"):
        if issue["cue"]=="hurt":
            strengthen(values,"委屈",issue["strength"]*.63)
            strengthen(values,"生气",issue["strength"]*(.43+.30*traits["主见"]))
        elif issue["cue"] not in social_mind.PRESSURE:
            strengthen(values,"不耐烦",issue["strength"]*.63)
    if recent:
        age=now-recent["at"]
        weight=math.exp(-age/45)
        certainty,control=recent["certainty"],recent["control"]
        if recent["agency"]=="自己":
            strengthen(aims,"修复",weight*values.get("内疚",0)*.82)
        if recent["agency"]=="处境":
            strengthen(aims,"陪伴",weight*incidental.get("心疼",0)*.86)
        strengthen(aims,"求证",weight*(1-certainty)*traits["好奇心"]*.70)
        strengthen(aims,"自护",weight*recent["threat"]*(1.04-control*.55))
        if control<.4:
            strengthen(aims,"倾听",weight*(.4-control)*.78)
            if "帮忙" in aims:
                aims["帮忙"]*=.56+control
    drowsy=routine.drowsiness(s,now)
    social=social_mind.read(s,now,traits,values,aims,drowsy)
    if (flash:=s.get("response")) and flash.get("name") in ("生气","惊讶","害怕","难过","欣喜","不耐烦"):
        age=now-flash["at"]
        if 0<=age<15 and not any(start<=flash["at"]<=end for start,end in reconciled):
            peak=flash.get("peak",0)*math.exp(-max(0,age-2)/4)
            target=incidental if flash.get("external") else values
            target[flash["name"]]=max(peak,target.get(flash["name"],0))
    if flash and flash.get("shift") and 0<=now-flash["at"]<12:
        target=incidental if flash.get("external") else values
        age=now-flash["at"]
        if flash.get("flash"):
            strengthen(target,"惊讶",flash["flash"]*math.exp(-age/1.1))
        strength=max(flash.get("peak",0),flash.get("flash",0))
        strengthen(target,flash["shift"],strength*.76*math.exp(-max(0,age-.8)/4))
    # Someone else's difficult moment can make her want to listen, even when
    # her own first impulse on feeling sad would be to withdraw.
    if flash and flash.get("heard") and 0<=now-flash["at"]<45:
        concern=(.24+.46*flash["peak"])*traits["体贴"]*math.exp(-max(0,now-flash["at"]-5)/17)
        strengthen(values,"心疼",concern)
        strengthen(aims,"倾听",concern)
    surroundings=engagement.view(s)
    if surroundings:
        # The source of this impatience is the activity, not the visitor.
        strengthen(incidental,"无聊",surroundings["bored"])
        strengthen(incidental,"挫败",.56*surroundings["friction"])
        strengthen(incidental,"不耐烦",surroundings["irritable"]*(.65+.4*traits["敏感"]))
        strengthen(aims,"探索",surroundings["explore"])
        strengthen(aims,"休息",surroundings["irritable"]*max(s["mood"]["rest"],drowsy))
    interpersonal=values.copy()
    for name,strength in incidental.items():
        strengthen(values,name,strength)
    # Affect offers impulses. A considered choice can outweigh them. No score
    # creates a command, social permission, memory about the visitor or a reply.
    for name,intensity in top(values,6).items():
        tendency=NOTES[name][3] if name in NOTES else BASE[name][2]
        if tendency in ("设限","争辩") and name in incidental:
            strengthen(aims,"探索",.48*incidental[name]*(1-drowsy))
            intensity=interpersonal.get(name,0)
        strengthen(aims,tendency,.65*intensity)
    bias={"了解":"好奇心","探索":"好奇心","求证":"好奇心","安抚":"体贴","陪伴":"体贴",
          "设限":"主见","争辩":"主见","表达":"主见","保留":"敏感","自护":"敏感","玩闹":"玩心",
          "亲近":"健谈","创作":"联想","分享":"坦率","修复":"守诺",
          "自夸":"玩心","坦白":"坦率","逞强":"主见","反讽":"主见"}
    for name in aims:
        if name in bias:
            aims[name]*=.68+.52*traits[bias[name]]
    presenting=presentation(s,traits,values,aims,recent)
    if presenting["自夸"]>.14:
        aims["自夸"]=presenting["自夸"]
    if presenting["有顾虑"]>.18:
        aims["保留"]=presenting["有顾虑"]
    feelings=top(values,5,.09)
    motives=top(aims,4,.12)
    competing=next(([a,b] for a,b in CONFLICTS if min(motives.get(a,0),motives.get(b,0))>=.26),[])
    output=defaultdict(float)
    plus=minus=0.
    for name,intensity in feelings.items():
        pleasant,unpleasant=VALENCE[name] if name in NOTES else BASE[name][:2]
        plus=max(plus,intensity*pleasant)
        minus=max(minus,intensity*unpleasant)
        for k,f in expressive(name).items():
            output[k]+=intensity*f
    # Preserve both pulls; an arithmetic mean would turn bittersweet news into calm.
    core={k:bounded(max(values.get(k,0),output[k])) for k in ("欣喜","生气","难过","害怕","惊讶","亲近","好奇","不耐烦")}
    core["生气"]=bounded(max(core["生气"],values.get("愤怒",0),.87*values.get("气恼",0)))
    return dict(feelings=feelings,aims=motives,conflict=competing,social=social,core=core,presentation=presenting,environment=surroundings,
                anger=core["生气"],pressure=max(interpersonal.get(k,0.) for k in ("不耐烦","生气","气恼","愤怒","委屈")),
                learned=s.get("_learned",{}),
                degrees={k:degree(k,v) for k,v in feelings.items()},control=recent.get("control",.5),
                threat=bounded(recent["threat"]*math.exp(-max(0,now-recent["at"]-5)/12)) if recent else 0.,
                positive=bounded(plus),negative=bounded(minus),traits=traits,
                channels=top(output,4,.06))


def guidance(view):
    """Content for the actor. Display and speech are different projections."""
    data={"此刻性格倾向":view["traits"],"平常和此刻":personality.influence(view)}
    if view["feelings"]:
        data["交织的感受"]=view["feelings"]
        data["细微程度，不用照着念"]=[v["word"] for v in view.get("degrees",{}).values()][:3]
    if view["aims"]:
        data["同时想做的事"]=view["aims"]
    if pulls:=top({k:v for k,v in view.get("presentation",{}).items() if k!="内向"},5,.22):
        data["表达冲动和顾虑，可以同时存在"]=pulls
    if env:=view.get("environment"):
        data["环境对自己的影响"]={"位置":env["place"],"停留秒":env["seconds"],
            "在做":env["activity"],"持续秒":env["duration"],"感觉":env["reason"],
            "新收获":env["gain"],"重复":env["repetition"],"受阻":env["friction"],
            "想换个做法":env["explore"],"归因":"这些感受来自活动本身，和对方的态度分开看。仅在相关时谈起。"}
        if env.get("recent"):
            data["环境对自己的影响"]["最近有结果的活动"]=env["recent"]
    if view.get("social"):
        data["刚才在意的事"]={k:v for k,v in view["social"].items() if k!="压力"}
    if view["conflict"]:
        data["有点拉扯"]=view["conflict"]
    return data


def performance(view):
    """How much of the private feeling slips into the voice and face."""
    channels=view["channels"]
    main=next(iter(view["feelings"]),"")
    if not main or max(channels.values(),default=0.)<.10:
        return {}
    aims=view["aims"]
    pulls=view.get("presentation",{})
    restraint=max(aims.get("保留",0),aims.get("自护",0),aims.get("独处",0),pulls.get("有顾虑",0))
    openness=max(aims.get("表达",0),aims.get("陪伴",0),aims.get("分享",0),pulls.get("想表达",0))
    reveal=bounded(.84+.15*openness-.56*restraint)
    # A very fresh startle can coexist with self-restraint, so only the
    # sustained channels are attenuated, never the initial reflex.
    return dict(blend={k:round(v*reveal,3) for k,v in channels.items()},
                reserved=round(restraint,3),shade=main,nuance=vocal_state(view),
                pride=bounded(pulls.get("骄傲",0)*reveal),
                hesitation=bounded(min(pulls.get("有顾虑",0),pulls.get("想表达",0))),
                timid=pulls.get("胆怯",0))


def tempo(view,question):
    """Motive-dependent patience. This scales an opportunity, not a deadline."""
    aims=view["aims"]
    listen=max(aims.get("倾听",0),aims.get("保留",0),aims.get("休息",0))
    approach=max(aims.get(k,0.) for k in ("亲近","了解","陪伴","修复","求证"))
    pulls=view.get("presentation",{})
    conflict=min(pulls.get("想表达",0),pulls.get("有顾虑",0))
    return (1.06 if question else .97)+.38*listen-.24*approach+.26*conflict+.16*pulls.get("胆怯",0)

def reach_for_company(moment,explicit):
    """Interpret a live invitation, without assuming that distress invites probing."""
    if not moment:
        return explicit
    bids,aims=moment.bids,moment.aims
    refusal=max((bids.get(k,0) for k in ("暂不细说","希望安静","换话题","拒绝","告别")),default=0)
    withdrawal=max((aims.get(k,0) for k in ("独处","设限","休息","保留")),default=0)
    opening=max(bids.get(k,0.) for k in ("求陪伴","想被问","求关注"))
    desire=max(aims.get(k,0.) for k in ("了解","陪伴","安抚","亲近","修复"))
    if refusal>=.53 or withdrawal>=max(.65,desire):
        return False
    return explicit or (opening>=.6 and desire>=.45 and moment.certainty>=.38)

def willingness(view,sleepy,text):
    """Weighing a social invitation. The offer and the decision stay separate."""
    feeling,aims=view["feelings"],view["aims"]
    closeness=max(aims.get("亲近",0),aims.get("陪伴",0),aims.get("分享",0))
    interest=max(aims.get("探索",0),aims.get("了解",0),feeling.get("好奇",0))
    reserved=max(feeling.get("害羞",0),feeling.get("难为情",0),feeling.get("尴尬",0),feeling.get("羞怯",0),feeling.get("胆怯",0))
    pressure=max(aims.get("设限",0),view.get("pressure",0))
    if any(cue in text for cue in ("快点","赶紧","你倒是","又没","你必须")):
        pressure=max(pressure,.28+.18*view["traits"].get("主见",.5))
    pulls={"想一探究竟":interest,"想陪他":closeness,"想缓一会儿":max(sleepy,aims.get("休息",0)),
           "想自己决定":pressure,"有点不好意思":reserved}
    return top(pulls,3,.18)

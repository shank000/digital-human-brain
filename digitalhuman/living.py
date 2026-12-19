"""Interruptible activities. This controller runs on the brain's existing event loop."""
import asyncio
import logging
import random
import re

from . import ambition, engagement, habitat, home, mind, phone, study
from .cloud import CloudError

log=logging.getLogger("digitalhuman")
THINKING=("planning","creating","studying")
MOOD={"欣喜":("good_news","smile"),"亲近":("success","smile"),"好奇":("curious","tilt"),
      "遗憾":("correction","pause"),"平静":("rain","nod")}


class Living:
    def __init__(self,brain):
        self.b=brain
        self.restore()

    def restore(self):
        s=self.b.s
        now=self.b.clock()
        s.setdefault("living_on",True)
        s.setdefault("background",True)
        if not s.get("home"):
            s["home"]=home.initial(now)
        h=s["home"]
        self.desk=study.Desk(self.b)
        h["study_at"]=max(now+75,h.get("study_at",now+240))
        # Older rooms kept only the latest unfinished question at room level.
        if h.get("question"):
            last=next((w for w in h["works"] if w.get("origin")=="plan"),None)
            if last and "question" not in last:
                last.update(question=h["question"],when="下次空闲")
            h.pop("question")
        # Never retroactively finish a cancelled action when loading a database.
        if h["job"] or s["activity"] in ("想自己的事","创作中","翻学习手记","查阅公开资料","写 Python 小练习","合上资料复习","试写代码"):
            h["job"]=None
            s.update(activity="安静陪伴",goal="整理心情")
        h["next_move"]=max(now+24,h["next_move"])
        h["next_plan"]=max(now+48,h["next_plan"])
        if s["life"]["mode"] in ("meal","sleep"):
            home.move(h,"bed" if s["life"]["mode"]=="sleep" else "kitchen",now)

    def snapshot(self,now):
        h=self.b.s["home"]
        view=home.public(h,now)
        view["inventory"]=habitat.inventory(self.b.s,now)
        view["pursuit"]=ambition.pursuit(self.b.s,now)
        view["study"]=self.desk.public()
        view["workshop"]=self.b.workshop.inventory()
        if h["plan"] and "browse" in h["plan"]["steps"]:
            view["actions"]["browse"]="查一查 · "+h["plan"]["topic"]
        return dict(**view,sites=ambition.PLATFORMS,plans_today=ambition.budget(h,now),
                    limit=ambition.LIMIT)

    def pause(self,now):
        b=self.b
        h=b.s["home"]
        if h["job"] or b.phase in THINKING or h["plan"]:
            h["paused_until"]=now+22
            if h["job"]:
                h.update(job=None,next_move=now+37)
                b.s["activity"]="倾听"
            if b.phase=="studying":
                h["study_at"]=now+180
                b.s.update(activity="倾听",goal="先聊一会儿")
            elif b.phase in THINKING and not h["plan"]:
                h["next_plan"]=now+random.randint(50,140)

    def step(self,op,now,origin,*,basis=0):
        b=self.b
        s=b.s
        h=s["home"]
        if (origin=="self" or origin=="plan" and h["plan"] and not h["plan"]["index"] and not h["plan"].get("asked")):
            if b.departure.consider(op,now,lambda t:self.step(op,t,origin,basis=basis)):
                return
        job=home.begin(h,op,now,origin)
        if basis:
            job["practice_basis"]=basis
        s.update(activity=job["label"],goal=h["plan"]["title"] if origin=="plan" else "做点自己的事")
        b.face("window" if op in ("window","listen","open","shut","chime") else "desk","look")
        s["focus"]=home.PLACES[h["place"]][0]
        b.last_choice="去"+s["focus"]+" · "+job["label"]
        b.notice("goal",b.last_choice)
        b.save()

    def effect(self,now):
        b=self.b
        s=b.s
        h=s["home"]
        basis=(h["job"] or {}).get("practice_basis",0)
        event=home.apply(h,now,s["world"]["rain"]["value"]=="on",s["world"]["light"]["value"])
        if not event:
            return
        if event["origin"]=="voluntary":
            b.enactment.finished(now,event=event)
        plan=h["plan"]
        if plan and event["origin"]=="plan":
            ambition.advance(plan,event,now)
        else:
            home.keepsake(h,event)
        b.last_choice=event["effect"]
        b.notice("learn" if event["lesson"] else "outcome",event["effect"])
        if event["origin"]=="self" and (not b.listeners or s["presence"]=="away"):
            h["next_move"]=now+random.randint(5*60,16*60)
        after={"open":"在窗边吹风","shut":"靠窗站一会儿","tea":"等茶凉一点","water":"在绿植旁歇一会","read":"回味刚读的几行字","window":"望着窗外",
               "listen":"在沙发上听雨" if s["world"]["rain"]["value"]=="on" else "坐在沙发上",
               "pendulum":"在想摆长跟时间的关系","longswing":"在想摆长跟时间的关系",
               "chime":"在窗边听了一会儿","sand":"看着沙子往下流","music":"回味刚才的调子","draw":"看看画里的颜色","write":"翻看写过的字"}
        s.update(activity=after.get(event["op"],"端详刚才的结果") if event["ok"] else "换个办法",
                 goal=plan["title"] if plan else "整理心情")
        feeling=mind.explore(s,event,now)
        op=event["op"]
        if op in ("taste","water"):
            b.practice.record("tea" if op=="taste" else "plant",bool(event["ok"]),used=basis)
        b.experience.add(s,now,feeling,ref=op)
        if s["phone_on"] and s["initiative"] and not s["phone"]["want"] and random.random()<.38:
            topic={"fan":"泡茶","taste":"泡茶","music":"音乐","draw":"光和影子","window":"夜空",
                   "plant":"植物","water":"植物","mix":"调色"}.get(op)
            if topic:
                phone.wonder(s["phone"],topic,"刚在屋里试过，想再查查原理",now)
        if event["origin"]=="request" and b.listeners and not mind.silence_reason(s,now,task=True):
            b.say(event["effect"],"room-result","nod" if event["ok"] else "tilt")
        b.save()

    def read_result(self,plan,now,note=None,error=""):
        """An unanswered question is still a result. Don't retry just to finish a story."""
        if plan is not self.b.s["home"]["plan"]:
            return
        if note:
            plan["note"]=note["id"]
            found="在"+phone.source(note["app"])+"读了一条「"+note["topic"]+"」的公开摘要，作为灵感。"
        else:
            found="没能从手机上找到可用的依据。"
            self.b.notice("restraint",error or found)
        ambition.advance(plan,dict(op="browse",ok=bool(note),effect=found),now)
        self.b.s["goal"]=plan["title"]

    def begin_thought(self,now,finishing=False,asked=False):
        b=self.b
        h=b.s["home"]
        b.generation+=1
        if not finishing:
            h.update(day=phone.date(now),plans=ambition.budget(h,now)+1,
                     next_plan=ambition.next_attempt(h,now,32,92))
        b.phase="creating" if finishing else "planning"
        h["last_error"]=""
        home.move(h,"desk" if finishing else random.choice(["sofa","window","shelf"]),now)
        b.s.update(activity="创作中" if finishing else "想自己的事",
                   goal=h["plan"]["title"] if finishing else "做点新鲜的事",focus=home.PLACES[h["place"]][0])
        b.last_choice="把观察变成作品" if finishing else "想想接下来要做什么"
        b.notice("goal",b.last_choice)
        b.thinking=asyncio.create_task(self._create(b.generation,finishing,asked))
        b.save()

    async def _create(self,gen,finishing,asked):
        b=self.b
        s=b.s
        h=s["home"]
        plan=h["plan"]
        error=""
        try:
            if finishing:
                result=await ambition.finish(b.model.api,plan,s["phone"])
            else:
                if b.harness.official:
                    result=await ambition.plan(b.model.api,s,b.clock(),delegate=lambda msg:b.harness.plan(msg,gen))
                else:
                    result=await ambition.plan(b.model.api,s,b.clock())
        except asyncio.CancelledError:
            return
        except CloudError as exc:
            error=str(exc)
        except Exception as exc:
            log.exception("project generation")
            error="这次创作未完成。"+type(exc).__name__
        if b.generation!=gen:
            return
        with b.store.db:
            b.thinking,b.phase=None,"idle"
            now=b.clock()
            may_say=asked and b.listeners and not mind.silence_reason(s,now,task=True) and not b.store.due(now)
            if error:
                h.update(last_error=error,plan=None,next_plan=now+720)
                engagement.result(s,now,"work",blocked=True)
                b.notice("failure",error)
                b.last_choice="这次先放一放"
                s.update(activity="停下来想想",goal="整理心情")
                if may_say:
                    b.say("刚才没想好，先缓一缓。","living","pause")
            elif not finishing:
                result.update(started=now,next=now+.8,asked=asked)
                ambition.choose_pursuit(h,result,now)
                h["plan"]=result
                platform=result["platform"]
                if platform and ambition.wish(h,platform,result["reason"],now):
                    b.notice("goal","想申请"+platform+"账号，等待你决定")
                b.last_choice=result["purpose"]
                b.notice("goal","打算做《"+result["title"]+"》")
                s.update(activity="准备动手",goal=result["title"])
                mind.react(s,"curious",now,.62)
                if may_say:
                    b.say(result["purpose"],"living","tilt")
            else:
                if result.get("corrected"):
                    b.notice("failure",result["corrected"]+"。重新生成正文后通过。")
                work=home.create(h,now,plan["kind"],plan["title"],result["body"],
                    tune=result["tune"] if plan["kind"]=="旋律" else [],source=plan["purpose"],evidence=plan["findings"])
                # Only executed observations can be the factual part of an experiment.
                if ambition.OBSERVATION.search(work["kind"]):
                    work["imagination"]=work["body"]
                    work["body"]="\n".join(work["evidence"])
                work.update(share=ambition.sharing(result,plan),feeling=result["feeling"],revisit=result["revisit"])
                work.update(question=result["next_question"],when=result["when"] or "下次空闲")
                if prior:=plan.get("earlier"):
                    work["earlier"]=prior
                    if work["question"]:
                        work["later"]=phone.date(now)
                    for w in h["works"]:
                        if w["id"]==prior["id"]:
                            w["continued_by"]=work["title"]
                            break
                curiosity=phone.relevant(result["next_question"])
                if s["phone_on"] and curiosity and not s["phone"]["want"]:
                    phone.wonder(s["phone"],curiosity,"做完《"+work["title"]+"》又有了疑问",now)
                if note:=ambition.reference(plan,s["phone"]):
                    work["reading"]=note["id"]
                h.update(plan=None,pending="",next_move=now+70)
                b.last_choice="做完了《"+work["title"]+"》"
                b.notice("outcome",b.last_choice)
                s.update(activity="看看刚完成的作品",goal="留给自己" if not may_say else "回应邀请",last_activity=now)
                feeling={"遗憾":"unfinished","好奇":"ponder"}.get(work["feeling"],"work")
                engagement.result(s,now,"work",new=True,meaningful=feeling!="unfinished")
                b.experience.add(s,now,feeling,ref=str(work["id"]))
                mind.appraise(s,"success",now,.85)
                cue,gesture=MOOD[work["feeling"]]
                mind.react(s,cue,now,.71)
                b.face("desk",gesture)
                if plan.get("tool") and not asked:
                    b.workshop.begin(plan["tool"],plan["purpose"]+plan["title"])
                if may_say:
                    self.share(work)
            b.save()

    def share(self,work):
        b=self.b
        now=b.clock()
        _,gesture=MOOD.get(work.get("feeling"),MOOD["亲近"])
        line=work.get("share","")
        if not line or now-work["at"]>300 or (work.get("reading") and
                not ambition.reference({"note":work["reading"]},b.s["phone"])):
            title="《"+work["title"]+"》"
            if work["kind"]=="旋律":
                line="我试了段小曲子，叫"+title+"。留在作品里了，想听的时候可以点开。"
            elif work["kind"]=="明信片":
                line="我把画板上的颜色做成了张明信片，给它起了个名字，"+title+"。"
            else:
                line="我写了个小东西，取名叫"+title+"。"
        b.say(line,"creation",gesture,"user")

    def autonomy(self,now):
        """A quiet private activity is independent of permission to interrupt a conversation."""
        b=self.b
        s=b.s
        h=s["home"]
        if (b.phase!="idle" or b.rhythm.stay(b,now) or b.pending_stimulus or b.missing or b.awaiting_light or s.get("project")
                or s["busy"] or s["quiet"] or not s["initiative"] or not s["retain"] or not s["living_on"]
                or b.attention.public(now)["stance"]=="倾听" or b.attention.public(now)["asking"]
                or now<h["paused_until"] or (not b.listeners and not s["background"])):
            return False
        idle=now-max(s["last_user"],s["last_spoke"])
        # The planning sentence has been acknowledged. Don't charge the character
        # another idle delay between her stated intention and her first action.
        continuing=h["plan"] and h["plan"].get("asked") and s["last_user"]<=h["plan"]["started"]
        exchange=s.get("exchange",{})
        ready=exchange.get("resume_at",0)
        if ready and ready<=now<exchange.get("space_until",0):
            exchange.pop("resume_at")
            b.notice("goal","先回到自己手上的事")
            if not h["plan"]:
                self.step(home.choose(h,now,s["world"]["rain"]["value"]=="on"),now,"self")
                return True
            continuing=True
        if not continuing and (idle<15 or (s["last_cue"] in ("loss","strain","hurt") and now-s["cue_at"]<100)):
            return False
        can_reason=bool(b.cfg.model and b.model.ready and not b.model.blocked)
        plan=h["plan"]
        if plan:
            if now-plan["started"]>86400:
                h["plan"]=None
                b.notice("restraint","隔天了，保留昨天的观察，暂时搁下原计划")
                b.save()
                return False
            if now<plan["next"]:
                return True
            if plan["index"]<len(plan["steps"]):
                op=plan["steps"][plan["index"]]
                if op=="browse":
                    blocked=not phone.available(s["phone"],plan["topic"],now)
                    problem="尊重你的阅读偏好" if blocked else b.start_reading(
                        plan["topic"],app=plan.get("app") or "auto",private=True,project=plan)
                    if problem:
                        self.read_result(plan,now,error=problem)
                        b.save()
                else:
                    self.step(op,now,"plan")
                return True
            if can_reason:
                self.begin_thought(now,True,asked=plan.get("asked",False))
                return True
            return False
        if (can_reason and self.desk.ready(now) and (now<h["next_plan"] or h["study_at"]<=h["next_plan"]) and s["life"]["mode"]=="awake"
                and not b.followup and not b.rhythm.waiting and not b.store.due(now) and b.typing_until<=now):
            self.desk.begin(now)
            return True
        # Unattended reading has no microphone, speech or account access. Shared later at most once.
        p=s["phone"]
        solitary=not b.listeners or s["presence"]=="away" or s["topics"]>=2
        if (can_reason and solitary and not engagement.change_of_scene(s) and phone.free_to_read(s,now) and not b.followup and not b.rhythm.waiting
                and now-s["last_activity"]>=(23 if phone.continuing(p,now) else 95)):
            return not b.start_reading(private=True)
        if can_reason and now>=h["next_plan"] and ambition.budget(h,now)<ambition.LIMIT:
            self.begin_thought(now)
            return True
        # Do not starve more time-sensitive speech, appointments or active observation.
        if now>=h["next_move"] and (b.listeners or now-s["last_activity"]>60):
            bias=b.practice.home_bias(h,now)
            weights=dict(bias)
            for op,multiplier in engagement.influence(s).items():
                weights[op]=bias.get(op,1.)*multiplier
            what=home.choose(h,now,s["world"]["rain"]["value"]=="on",aims=mind.feelings(s,now)["aims"],practice=weights)
            area={"water":"plant","taste":"tea"}.get(what)
            basis=b.practice.basis(area) if area and what in bias else 0
            self.step(what,now,"self",basis=basis)
            return True
        return False

    def command(self,action):
        b=self.b
        now=b.clock()
        s=b.s
        h=s["home"]
        if action=="stop":
            if b.phase in THINKING or h["job"] or b.phase=="reading":
                b.interrupt("先放下手里的事",False)
            h.update(job=None,plan=None,next_move=now+180,paused_until=now+180)
            if s["life"]["mode"]=="awake":
                s.update(activity="安静陪伴",goal="听你说")
            b.notice("restraint","搁置当前活动，保留已有的结果")
            b.save()
            return ""
        if b.phase!="idle" or b.floor_until>now or b.attention.holding or b.store.due(now):
            return "等这轮说完，或者处理完到期约定再试。"
        if s["life"]["mode"]!="awake":
            return "等我吃完或者醒了再试。"
        if not s["retain"]:
            return "临时对话不记录探索和作品，开启保留记录后再试。"
        if action=="self":
            if not s["living_on"] or not s["initiative"]:
                return "先在设置里打开主动互动和自主生活。"
            if not b.cfg.model or not b.model.ready:
                return "要连上 DeepSeek 才能认真构思。"
            if h["plan"]:
                return "我手头还有一个计划，做完再想新的。"
            if b.s["quiet"] or b.s["busy"]:
                return "等结束安静陪伴或忙碌状态，我再构思。"
            if h["job"]:
                self.pause(now)
            h["paused_until"]=0
            self.begin_thought(now,asked=True)
            return ""
        if action=="browse":
            return b.start_reading(requested=True)
        if action not in home.ACTIONS:
            return "还没有这个动作。"
        if h["job"]:
            self.pause(now)
        self.step(action,now,"request")
        return ""

    def reply(self,text,now):
        b=self.b
        h=b.s["home"]
        if not b.cfg.test_controls:
            # Let the same turn model express taste, hesitation or a refusal.
            # Exact readings still have a separate, deterministic path.
            if b.model.ready and home.ABOUT_WORK.search(text) and not home.PRECISE.search(text):
                b._think("对方随口问起你在忙什么。先把那件事说清，再看你有什么想说的。只说有依据的细节。")
                return True
            # A conversation is not a remote control for her body or accounts.
            if b.model.ready and re.search(r"假如|想象|如果|假设|要是|万一|比如|假装",text):
                return False
            if b.model.ready and (home.ABOUT_TASTE.fullmatch(text) or home.ABOUT_PLAN.search(text)):
                return False  # Supply her plan and preferences as evidence to the ordinary MAX turn.
            if found:=home.answer(h,text,now):
                b.say(found,"living","tilt")
                return True
            return False
        if ambition.account_question(text):
            names=ambition.account_names(text)
            name=names[0] if len(names)==1 else ""
            request=bool(re.search("帮你|你去|你可以|给你|为你|你自己|我想让你|请|想让你|申请|创建|注册一下|^注册",text))
            if name=="抖音" and b.creator.status()["authorized"]:
                b.say("我这边有抖音的创作授权。想发的我会挑出来，发之前还得让账号本人看一眼。","living","nod")
            elif (name and request and not re.search("别|不要|不许|不用|如果|假如|为什么|吗|有没有|不想",text)
                    and b.s["retain"] and ambition.wish(h,name,"你提议我在"+name+"给自己的作品留个地方。",now,origin="invited")):
                b.notice("goal",name+"账号申请待你决定")
                b.say("我把想用"+name+"做什么写到手机里了。还没注册，等你看看。","living","tilt")
            elif any(r["platform"]==name and r["status"]=="reported" for r in h["requests"]):
                b.say("你告诉我"+name+"那边已经办好了。我这里还没有登录，也没法独立核实。","living","nod")
            elif any(r["status"]=="pending" for r in h["requests"] if not name or name==r["platform"]):
                b.say("我手机里有个申请还没定下来。注册和验证得你自己来。","living","tilt")
            else:
                b.say("我没有登录个人账号。现在能读的是公开摘要，注册和验证得由你来。","living","tilt")
            return True
        if re.fullmatch(r"(?:暂停|搁置|停止|取消|放下)(?:你|自己的|你的|手上的|手头的|现在的|当前)?(?:活动|创作|计划|手里的事|这件事)",text):
            self.command("stop")
            b.say("好，我先搁下。","living")
            return True
        if b.prior_activity in {x[0] for x in home.ACTIONS.values()}|{"想自己的事","创作中"} and re.fullmatch(
                r"你(?:刚刚|刚才|现在|此刻|这会儿)?(?:在|正|正在)?(?:干什么|做什么|干嘛|忙啥|忙什么)(?:呢|呀|啊)?",text):
            b.say("刚才在"+home.PLACES[h["place"]][0]+"，打算"+b.prior_activity+"。" if b.prior_activity!="创作中" else "刚才在整理我那件作品。","living","tilt")
            return True
        if re.fullmatch(r"(?:数字人[，, ]*)?你(?:现在|最近|还|还有|有没有|心里|在|一直|有什么|什么|有没有什么){0,6}(?:惦记|想弄明白|想接着做|想继续试|想再试)(?:的|着|什么|事|事情|问题|吗|呢|呀|啊)*",text):
            prior=(h["plan"] or {}).get("earlier") or ambition.pursuit(b.s,now)
            if prior:
                line="做完《"+prior["title"]+"》之后，我一直在想，"+prior["question"]
            else:
                line="这会儿没什么特别惦记的。"
            b.say(line,"living","tilt")
            return True
        if found:=home.answer(h,text,now):
            b.say(found,"living","tilt")
            return True
        if action:=home.request(text):
            if problem:=self.command(action):
                b.say(problem,"living","pause")
            elif action in home.ACTIONS:
                b.say("嗯，我去"+home.ACTIONS[action][0]+"。","living","nod","desk")
            return True
        return False

"""How the room feels over time. Only elapsed waking time and actual outcomes count.

The coefficients set this character's pace. They are not population estimates.
No visitor's message, device text, or image is stored in this state.
"""
import math

from . import home, routine


def unit(x):
    return max(0.,min(1.,x))


def _state(s):
    if "_engagement" not in s:
        s["_engagement"]=dict(place="",activity="",stationary=0.,duration=0.,
            awake=0.,gain=0.,repetition=0.,friction=0.,bored=0.,irritable=0.,last="",returns={})
    return s["_engagement"]


def resume(s,now):
    """Preserve recent feelings across a restart, never count server downtime."""
    e=s.get("_engagement")
    if not e:return
    gap=now-e.get("at",now)
    if gap>1800 or gap<0:
        s.pop("_engagement",None)
    elif gap>30:
        for k in ("gain","repetition","friction","bored","irritable"):
            e[k]*=math.exp(-gap/500)
        e["duration"]=e["stationary"]=0.
    e["at"]=now


def result(s,now,op,*,new=False,repeat=False,blocked=False,meaningful=False):
    """Feedback, not an intention or a timer, is evidence of progress."""
    if s.get("life",{}).get("mode","awake")!="awake":return
    if now-s.get("_engagement",{}).get("at",now)>30:
        resume(s,now)
    e=_state(s)
    e["at"]=now
    if blocked:
        e["friction"]=unit(.76*e["friction"]+.41)
        e["irritable"]=unit(e["irritable"]+.24*e["friction"])
        credit=-.65
    elif new and op in ("weather","world"):
        # A change outside is worth noticing. It is not an accomplishment.
        e["gain"]=max(e["gain"],.26)
        e["bored"]*=.88
        return
    elif new:
        e["gain"]=unit(.56*e["gain"]+(.85 if meaningful else .50))
        e["repetition"]*=.46
        e["friction"]*=.46
        e["bored"]*=.59
        e["irritable"]*=.77
        credit=1. if meaningful else .65
    elif repeat:
        e["repetition"]=unit((.84 if op==e["last"] else .48)*e["repetition"]+.34)
        e["gain"]*=.5
        e["bored"]=unit(e["bored"]+.18*e["repetition"]*(1-e["gain"]))
        credit=-.36
    else:
        credit=.05
    # An action's contribution is learned only after its observed result.
    if op in home.ACTIONS or op=="phone":
        prior=e["returns"].get(op,0.)
        e["returns"][op]=round(.65*prior+.35*credit,3)
    e["last"]=op
    e["last_result"]=now


def advance(s,now,dt,*,reading=False,engaged=False,working=False):
    """Independent of rendering / number of connected clients."""
    mode=s["life"]["mode"]
    if mode=="sleep":
        s.pop("_engagement",None)
        return
    # A suspended room still runs the service clock. Inspect the last active
    # tick too, otherwise returning to the screen revives stale frustration.
    gap=now-s.get("_engagement",{}).get("at",now)
    if dt>30 or not 0<=gap<=30:
        resume(s,now)
    if not 0<dt<=30:return
    e=_state(s)
    h=s["home"]
    place=h["place"]
    activity=("用餐" if mode=="meal" else "交谈" if engaged else "看手机" if reading else
              "专心做事" if working or h.get("plan") else (h.get("job") or {}).get("label") or s["activity"])
    if place!=e["place"]:
        e["stationary"]=0.
        e["place"]=place
    if activity!=e["activity"]:
        e["duration"]=0.
        e["activity"]=activity
    e["stationary"]+=dt
    # Starting a second activity at the same desk creates a zero-distance
    # animation. It must not erase the time already spent there.
    if (path:=h.get("path")) and path["start_xy"]!=path["end_xy"]:
        e["stationary"]=min(e["stationary"],max(0.,now-path["start"]-path["duration"]))
    e["duration"]+=dt
    e["awake"]+=dt
    e["at"]=now
    for key,tau in (("gain",135),("repetition",430),("friction",250)):
        e[key]*=math.exp(-dt/tau)
    # Familiarity with one spot, the same activity and the room as a whole
    # are different. Walking to the other chair does not reset the whole day.
    familiar=(.35*unit((e["stationary"]-120)/540)+.44*unit((e["duration"]-80)/410)
              +.21*unit((e["awake"]-750)/2400))
    low=unit(familiar+.82*e["repetition"])
    obstacle=e["friction"]
    intent=(.94 if engaged or mode=="meal" else .65 if working or h.get("plan") else .31 if reading else 0.)
    # Rest can be welcome. It need not be cured by starting a conversation.
    e["rest"]=max(s["mood"]["rest"],.9*routine.drowsiness(s,now))
    relief=max(intent,unit((e["rest"]-.36)*1.5),e["gain"])
    demand=min(.89,unit(low*(1-relief)+.29*obstacle))
    if mode=="meal":demand=0.
    e["bored"]+=(demand-e["bored"])*(1-math.exp(-dt/(102 if demand>e["bored"] else 38)))
    irritant=min(.88,max(0.,e["bored"]-.24)*(.75+.4*e["repetition"])+.6*obstacle)
    e["irritable"]+=(irritant-e["irritable"])*(1-math.exp(-dt/(70 if irritant>e["irritable"] else 93)))


def view(s):
    e=s.get("_engagement")
    if not e or s.get("life",{}).get("mode")=="sleep":return {}
    bored,annoyed,gain,stuck=e["bored"],e["irritable"],e["gain"],e["friction"]
    rest=e.get("rest",s["mood"]["rest"])
    level=unit((bored+.34*stuck)*(1-.75*rest))
    reason=("几次尝试受阻" if stuck>.53 else "刚有新发现" if gain>.45 else "刚才没做成" if stuck>.3 else
            "反复做，收获渐少" if e["repetition"]>.43 else
            "在一处待得有点久" if bored>.31 and e["stationary"]>220 else
            "更想歇一歇" if rest>.73 else "想换件事做" if bored>.3 else
            "在专心做事" if e["activity"]=="专心做事" else "眼下还自在")
    latest=e["last"] if 0<=e.get("at",0)-e.get("last_result",0)<420 else ""
    recent=home.ACTIONS[latest][0] if latest in home.ACTIONS else {"phone":"看手机","work":"创作"}.get(latest,"")
    return dict(place=home.PLACES.get(e["place"],("画室",))[0],seconds=int(e["stationary"]),recent=recent,
                activity=e["activity"],duration=int(e["duration"]),reason=reason,
                bored=round(bored,3),irritable=round(annoyed,3),gain=round(gain,3),
                repetition=round(e["repetition"],3),friction=round(stuck,3),explore=round(level,3))


def influence(s):
    """Relative appeal of physically available actions, never a new permission."""
    e=s.get("_engagement")
    if not e:return {}
    want=view(s).get("explore",0.)
    if want<.18:return {}
    h=s["home"]
    return {op:(1+want*(1.65*(station!=h["place"])+.85*(op not in e["returns"])))
            *max(.12,1+want*e["returns"].get(op,0.))*(1-.8*want if op==e["last"] else 1.)
            for op,(_,station,_) in home.ACTIONS.items()}


def change_of_scene(s):
    e=s.get("_engagement")
    return bool(e and view(s).get("explore",0.)>.42 and
                (e["last"]=="phone" or e["returns"].get("phone",0)<-.14 or e["stationary"]>300))

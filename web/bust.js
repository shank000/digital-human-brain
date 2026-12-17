// Portrait coordinates in the rest pose (1024 × 1536). A positive z points to the viewer.
// The lip margins and eyelids have independent boundaries. No facial tracking or camera input.
const g=(x,w)=>Math.exp(-(x*x)/(w*w))
const sat=n=>Math.min(1,Math.max(0,n))
const blend=x=>sat(x)**2*(3-2*sat(x))
const curve=(x,points)=>{
  if(x<=points[0][0])return points[0][1]
  for(let i=1;i<points.length;i++)if(x<points[i][0]){
    const [l,a]=points[i-1],[r,b]=points[i]
    return a+(b-a)*(x-l)/(r-l)
  }
  return points.at(-1)[1]
}
// The two eyes have different canthus heights, iris centres and lash lines.
const upper=[[340,427],[389,424],[401,413],[411,407],[422,404.5],[433,404],[445,405.5],
  [455,410],[465,419],[471,422],[513,415],[563,407],[571,396],[584,385],[595,380],
  [605,378.5],[614,378.5],[624,381],[636,386],[644,387],[680,385]]
const lower=[[340,427],[389,424],[402,423],[420,424],[435,423],[455,420],[465,420],[471,422],
  [513,415],[563,407],[574,402],[592,400],[604,398.5],[617,395],[634,387],[644,387],[680,385]]
const seam=[[450,588],[469,588],[478,589],[489,592],[500,592],[525,590],[539,590],[548,589],
  [563,585],[580,580],[599,576],[608,572],[622,565],[628,562],[670,556]]

// Sculpt the cranium, hair mass, paired orbits, cheeks, nose bridge and neck in depth.
function depth(x,y){
  const nose=x-528-(y-490)*.128
  const skull=Math.max(.04,1-((x-506)/362)**2-((y-359)/415)**2)
  const cheek=g(Math.abs(nose)-104,72)*g(y-477,65)
  const orbit=g(Math.abs(nose)-84,62)*g(y-404+.138*nose,38)
  const face=232*Math.sqrt(skull)+33*g(nose,128)*g(y-562,155)
  const relief=16*cheek-16*orbit+46*g(nose,32)*g(y-461,76)+38*g(nose,44)*g(y-517,24)
  const torso=74+96*g(x-528,380)+22*g(y-935,185)
  return (face+relief)*(1-blend((y-650)/104))+torso*blend((y-650)/104)
}

export function bust(){
  const bones=[],faces=[]
  let rows=0
  for(let x=0;x<=1024;){
    const a=curve(x,upper),b=curve(x,lower),lip=curve(x,seam)
    const eye=(x<520?432:599),gap=Math.max(0,b-a)
    const col=bones.length
    const mouth=sat(1-((x-545)/80)**2)**1.54
    const iris=g(x-eye,30)**.8*sat(gap/9)
    const arc=x<520?424-.024*(x-389)+4.6*g(x-430,28):407-.247*(x-563)+5.4*g(x-605,25)
    const crease=(arc-b-.06*gap)*sat(gap/6)
    function add(y,lid=0,ball=false,side=0,cavity=false){
      const dx=x-545,dy=y-lip,half=side||Math.sign(dy)
      const pull=g(Math.abs(dx)-78,51)*g(dy,55)
      const cheek=g(Math.abs(dx)-109,55)*g(y-493+.127*(x-525),66)
      const mouthZone=g(dx,96)*g(dy,45)
      const orbit=g(x-eye,57)*g(y-a+41,24)
      const medial=g(Math.abs(x-515)-48,37)*g(y-a+43,27)
      const hair=g(Math.abs(x-512)-226,100)
      const head=1-blend((y-649-46*hair)/(165-40*hair))
      const shoulder=blend((y-726)/155)*(1-blend((y-970)/488))
      const jaw=blend((y-548)/112)*g(x-541,141)*(1-blend((y-659)/74))
      const hinge=half>0?1:0
      const margin=g(dy,half>0?53:35)*mouth
      const opening=((half>0?24:-8)+(589-.141*dx-lip)*.74)*margin
      bones.push({x,y,z:depth(x,y),head,shoulder,neck:1-blend((y-805)/490),orbit,medial,
        jaw,opening,margin,half,cheek,cavity,hinge,lateral:Math.sign(x-515),lipSide:Math.sign(dx),
        crease:crease*g(y-(a+b)*.5,26),corner:pull,rounding:1-g(dx,43),
        stretch:mouthZone*dx/74+Math.sign(dx)*pull*.27,pullX:Math.sign(dx)*pull*6,pullY:-13*pull-6*cheek,
        lid,iris:ball?iris:0,upper:ball?y-a:0,lower:ball?b-y:0,
        u:cavity?512+dx*3:x,v:cavity?1541+hinge*73:y})
    }
    for(let j=0;j<=16;j++)add((a-84)*j/16)
    for(const k of [66,54,43,34,26,20,15,11,8,5,3,0])add(a-k,1.06*gap*(1-blend((k-3)/33)))
    // Visible strip of each eyeball. Lash geometry slides over it when blinking.
    for(let j=0;j<=5;j++)add(a+gap*j/5,gap*(1.06-j/5),true)
    for(const k of [0,3,7,12,19,27,38])add(b+k,.06*gap*(1-blend(k/26)))
    for(let j=1;j<=11;j++)add(b+38+(lip-b-75)*j/11)
    for(const k of [29,21,14,8,4,1,0])add(lip-k,0,false,-1)
    add(lip,0,false,-1,true)
    add(lip,0,false,1,true)
    for(const k of [0,1,4,9,16,24,33,44])add(lip+k,0,false,1)
    for(let j=1;j<=15;j++)add(lip+44+(850-lip-44)*j/15)
    for(let j=1;j<=16;j++)add(850+(1536-850)*j/16)
    if(!rows)rows=bones.length
    if(col)for(let j=0;j<rows-1;j++){
      const k=col+j
      faces.push(k-rows,k,k+1,k-rows,k+1,k-rows+1)
    }
    if(x===1024)break
    x=Math.min(1024,x+(x>=366&&x<=660?3:x>=285&&x<767?8:17))
  }
  const points=new Float32Array(bones.length*4)
  function pose(p){
    const ca=Math.cos(p.yaw),sa=Math.sin(p.yaw),cb=Math.cos(p.pitch),sb=Math.sin(p.pitch)
    const cc=Math.cos(p.roll),sc=Math.sin(p.roll)
    const wink=p.skeptic||0,seal=p.seal||0,tooth=p.tooth||0
    const tension=Math.max(0,-p.inner-p.brow*.4)
    const smileEyes=Math.max(0,p.smile)
    const eyelid=Math.min(1,p.blink*1.047)-(p.aperture-.05*smileEyes)*(1-p.blink)
    const asymmetric=p.blink*(1-p.blink)*.084-.033*wink*(1-p.blink)
    const open=sat((p.jaw+.045*p.round-.043*p.wide)*(1-seal)*(1-.67*tooth)+.13*tooth)
    const swing=(.78*open+.22*p.jaw)*.112
    const lower=Math.sin(swing),chin=Math.cos(swing)-1
    const width=p.wide*9-p.round*23
    const arch=blend((open-.048)/.26)*(.83+.12*p.wide)*(1-.94*p.round)
    const edge=1572+7*p.round-24*Math.min(1,arch+.86*tooth)
    const inside=Math.min(1616,edge+Math.max(9,open*64))
    const retract=1+Math.max(-.09,-width*.012)
    const gazeX=p.lookX+2.8*(p.fixation||0)*(p.scanX||0)
    const gazeY=p.lookY+1.6*(p.fixation||0)*(p.scanY||0)
    for(let k=0,i=0;k<bones.length;k++,i+=4){
      const v=bones[k]
      // Jaw hinges in front of the ear. Lip protrusion follows rounding, independent of the jaw.
      const jawY=(v.z*lower+(v.y-436)*chin)*v.jaw
      const jawZ=(v.z*chin-(v.y-436)*lower)*v.jaw
      const blink=Math.min(1,eyelid+v.lateral*asymmetric)
      const smile=p.smile*(1-.26*p.round-.14*open)+v.lipSide*.19*wink
      const x=v.x+v.pullX*smile+v.stretch*width-2.6*v.medial*tension*v.lateral
      const y=v.y+v.lid*blink+v.pullY*smile-v.orbit*(10*p.brow+v.lateral*wink*5.8)
            -10*v.medial*p.inner+v.opening*open*(1-.84*v.rounding*p.round)+jawY
            +v.crease*p.blink-v.cheek*smileEyes*2.2+v.corner*(5*p.round+2.5*open)
            -v.margin*(tooth*3+seal*.9)
      const z=v.z+jawZ+v.margin*(p.round*12-p.wide*2.2-(v.half>0?tooth*4:0))
            -v.pullY*smile*.34+v.cheek*smileEyes*3.0
      // Local cervical joint: yaw, pitch, then roll. Hair and collar have distinct skin weights.
      const dx=x-510,dy=y-562,dz=z-22
      const ax=dx*ca+dz*sa,az=dz*ca-dx*sa
      const ay=dy*cb+az*sb
      const h=v.head
      points[i]=x+h*((ax*cc-ay*sc)*(1+p.lean)-dx)+v.neck*p.x+v.shoulder*(x-512)*(-p.chest*.00082)
      points[i+1]=y+h*((ax*sc+ay*cc)*(1+p.lean)-dy+p.y)+v.shoulder*p.chest
      // Upper teeth stay fixed to the skull as the jaw rotates, with the
      // opening acting as the moving aperture onto the arch and tongue.
      if(v.cavity){
        points[i+2]=512+(v.u-512)/retract
        points[i+3]=v.hinge?inside:edge
        continue
      }
      points[i+2]=v.u-v.iris*gazeX
      const shift=v.lid*blink-v.iris*gazeY
      points[i+3]=v.iris?v.v+Math.max(-v.upper,Math.min(v.lower,shift)):v.v
    }
    return points
  }
  return {pose,faces:new Uint16Array(faces),points}
}

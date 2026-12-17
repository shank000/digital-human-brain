import aruco from 'js-aruco2'

// Decode only the two printed cards. The frame buffer stays inside this worker.
const detector=new aruco.AR.Detector({maxHammingDistance:2})
self.onmessage=({data})=>{
  const cards={}
  for(const {id,corners} of detector.detect(data)){
    if(id!==14&&id!==27)continue
    const edge=corners.map((a,i)=>{
      const b=corners[(i+1)%4]
      return Math.hypot(a.x-b.x,a.y-b.y)
    })
    const w=edge.reduce((a,b)=>a+b)/4
    if(Math.min(...edge)<24||Math.max(...edge)>w*1.6||cards[id]?.size>w)continue
    cards[id]={x:corners.reduce((s,p)=>s+p.x,0)/4,y:corners.reduce((s,p)=>s+p.y,0)/4,size:w}
  }
  postMessage(cards)
}

// One skyline for daylight and night.
function skyline(ctx,w,day,compact){
 const center=Math.round(w*(compact ? .5 : .80)),sill=compact?Math.min(248,Math.max(230,40+Math.ceil(700*300/(scene.clientHeight*1.17)))):164
 const windows=[],beacons=[]
 function block(x,y,width,height,color){
  ctx.fillStyle=color
  ctx.fillRect(center+x,sill+y,width,height)
 }
 // Continuous hills descend from the right-hand ridge into the valley.
 const ground=x=>Math.round(-.30*x+1.25*Math.sin(x*.21))
 const road=x=>ground(x)+6+Math.round(1.8*Math.sin(.15*x))
 function pine(x,y,h,color){
  for(let i=0;i<h;i++){
   const r=Math.floor((i-(i%4===0?2:0))*.27)
   block(x-r,y-h+i,1+2*r,1,color)
  }
 }
 function hill(profile,colors){
  const fill=ctx.createLinearGradient(0,sill-12,0,sill+46)
  fill.addColorStop(0,colors[0])
  fill.addColorStop(1,colors[1])
  for(let x=-center;x<w-center;x++)block(x,profile(x),1,300,fill)
 }
 const back=x=>ground(x)-4+Math.round(1.6*Math.sin(x*.52))
 hill(back,day?['#549787','#206778']:['#38366c','#181a43'])
 for(let x=-center;x<w-center;x+=3){
  pine(x,back(x)+2,5+Math.abs(x*13%7),day?'#428579':'#29285a')
 }
 // Stagger the skyline against the slope. Only exposed windows can animate.
 const glass=day?['#3980ae','#367991','#586ca2']:['#29295b','#193358','#392e67']
 const rim=day?['#d4faff','#fef1cc','#bddbff']:['#74edff','#ffbf86','#ce9bff']
 const shadow=day?'#345481':'#131739'
 const scale=compact ? .69 : 1
 function tower(x,width,height,style,crown='flat'){
  const roof=ground(x+Math.floor(width/2))-Math.round(height*scale)
  const mid=x+Math.floor(width/2)
  const edge=rim[style]
  const depth=height+9
  block(x,roof,width,depth,glass[style])
  block(x,roof,2,depth,shadow)
  block(x+width-1,roof,1,depth,day?'#96daeb':'#474e88')
  if(crown==='spire'){
   block(x+1,roof-3,width-2,3,shadow)
   block(x+2,roof-5,width-4,2,glass[style])
   block(mid,roof-11,1,7,shadow)
   block(x+2,roof-3,width-4,1,edge)
   beacons.push([center+mid,sill+roof-11])
  }else if(crown==='slant'){
   for(let i=0;i<width;i++){
    const step=Math.floor(i/2)
    block(x+i,roof-step,1,step+1,glass[style])
    block(x+i,roof-step,1,1,edge)
   }
  }else{
   block(x+1,roof-2,Math.max(2,width-4),2,shadow)
  }
  if(crown!=='slant')block(x,roof,width,1,edge)
  if(crown==='spire')block(x+1,roof+1,1,Math.round(height*.5),edge)
  for(let y=roof+2;y<ground(x);y+=2){
   if(day){
    block(x+2,y,width-3,1,(y-roof)%8===0?'#d7f7fc':'#78c0db')
    continue
   }
   for(let col=x+2;col<x+width-1;col+=2){
    const n=Math.abs(Math.floor(Math.sin(col*77+y*31)*9317))%12
    if(n<5)block(col,y,1,1,n<2?'#ffd391':edge)
    else if(n===6&&y<roof+8)windows.push([center+col,sill+y])
   }
  }
 }
 // Distant office blocks, then the business district and low street fronts.
 for(let i=0;i<14;i++){
  const x=-36+i*5
  block(x,ground(x)-10-(i*7%9),5,28,day?'#699aba':'#44407c')
 }
 tower(-32,6,15,1)
 tower(-25,8,24,2,'slant')
 tower(-15,7,17,0)
 tower(-7,8,29,1)
 tower(2,6,22,2)
 tower(10,9,36,0,'spire')
 tower(21,8,23,2,'slant')
 tower(30,6,14,1)
 tower(-28,8,9,0)
 tower(-18,9,11,1)
 tower(-6,7,12,2)
 tower(3,9,10,0)
 tower(14,8,14,1)
 tower(24,7,8,0)
 hill(ground,day?['#77b471','#377275']:['#343366','#191c43'])
 for(let x=-center;x<w-center;x++){
  block(x,road(x),1,2,day?'#d8bc86':'#59507a')
 }
 for(const x of [-37,-33,-15,1,25,31,36]){
  pine(x,ground(x)+2,6+Math.abs(x%5),day?'#225f61':'#1a1a43')
 }
 const front=x=>Math.round(13-.12*x+5*Math.sin(x*.081)+1.4*Math.sin(x*.38))
 hill(front,day?['#318478','#195565']:['#20204e','#0e1230'])
 for(let x=-center;x<w-center;x+=3){
  const height=3+Math.abs(x*17%5)+Math.min(9,Math.max(0,Math.floor((Math.abs(x)-25)/2)))
  pine(x,front(x)+3,height,day?'#28766b':'#1b1c48')
 }
 if(!day)nightTraffic(ctx,center,sill,windows,beacons,road,front)
}
// Animate only the small strip containing the skyline on the far layer.
let cityTimer
function nightTraffic(ctx,center,sill,windows,beacons,road,front){
 const span=39,left=center-span

 const top=sill-56
 const still=ctx.getImageData(left-6,top,span*2+12,84)
 function light(x,y,color,alpha){
  ctx.fillStyle=color
  ctx.globalAlpha=alpha*.16
  ctx.fillRect(x-1,y-1,3,3)
  ctx.globalAlpha=alpha
  ctx.fillRect(x,y,1,1)
  ctx.globalAlpha=1
 }
 function paint(){
  const t=performance.now()/1000
  ctx.putImageData(still,left-6,top)
  windows.forEach(([x,y],i)=>{
   const intensity=Math.min(1,Math.max(0,.55+1.9*Math.sin(t*(.34+i%5*.06)+i*2.4)))
   light(x,y,['#ffca79','#7deafa','#ff9984'][i%3],intensity)
  })
  beacons.forEach(([x,y],i)=>light(x,y,'#ff667e',.24+.76*Math.pow(.5+.5*Math.cos(2*t+i*2),4)))
  for(let i=0;i<3;i++){
   const forward=i%2===0
   const offset=Math.floor((t*(forward?5:4)+i*span*.34)%(span*2-2))
   const x=forward?left+offset:center+span-1-offset
   const dx=x-center
   if(road(dx)+3>=front(dx)||Math.abs(dx)>35)continue
   const y=sill+road(dx)+(forward?0:1)
   light(x,y,forward?'#fff7bc':'#ff6859',1)
   light(x+(forward?-1:1),y,forward?'#ffe493':'#ff7652',.55)
  }
 }
 paint()
 if(!matchMedia('(prefers-reduced-motion: reduce)').matches&&!document.hidden)
  cityTimer=setInterval(paint,125)
}
// Draw each mountain range once at pixel-art resolution.
function drawLandscape(){
 clearInterval(cityTimer)
 const day=document.documentElement.dataset.theme==='light'
 const layers=Array.from(scene.children)
 const h=300,w=Math.max(1,Math.round(h*scene.clientWidth/(scene.clientHeight*1.17)))
 for(const canvas of layers){canvas.width=w;canvas.height=h}
 let ctx=layers[0].getContext('2d')
 let seed=193
 const rand=n=>(seed=seed*16807%2147483647)%n
 function gradient(stops){
  const fill=ctx.createLinearGradient(0,0,0,h)
  for(const [y,color] of stops)fill.addColorStop(y/h,color)
  return fill
 }
 ctx.fillStyle=gradient(day ? [[0,'#77c9fa'],[76,'#ace4ff'],[130,'#e1f5fa'],[172,'#fff1c9']] : [[0,'#090d25'],[65,'#171742'],[109,'#34317b'],[144,'#7752b2'],[164,'#d57bab'],[187,'#ffc38c']])
 ctx.fillRect(0,0,w,h)
 if(day){
  const phone=sky.clientWidth<=700
  const sx=Math.round(w*(phone ? .87 : (document.body.dataset.page ? .55 : .78))),sy=phone ? Math.round((92+sky.clientWidth*.18)*h/sky.clientHeight) : 46
  const radius=phone ? Math.max(4,Math.round(23*h/sky.clientHeight)) : 14
  const halo=ctx.createRadialGradient(sx,sy,radius,sx,sy,radius*3)
  halo.addColorStop(0,'#fff9bdc2')
  halo.addColorStop(1,'#fff9bd00')
  ctx.fillStyle=halo
  ctx.fillRect(0,0,w,120)
  for(let y=-radius;y<=radius;y++){
   const dx=Math.round(Math.sqrt((radius+.35)**2-y*y))
   ctx.fillStyle=y>radius*.55?'#ffce66':'#ffe488'
   ctx.fillRect(sx-dx,sy+y,dx*2+1,1)
  }
  function cloud(x,y,size){
   const blocks=[[-31,-2,66,3],[-22,-5,46,4],[-15,-9,27,5],[-9,-13,15,5],[7,-7,11,5],[25,-3,5,3],[-39,3,15,1],[16,4,25,1]]
   ctx.fillStyle='#ffffffcf'
   for(const [a,b,c,d] of blocks)ctx.fillRect(Math.round(w*x+a*size),Math.round(y+b*size),Math.ceil(c*size),Math.ceil(d*size))
  }
  cloud(.08,52,.92)
  cloud(.38,84,.6)
  cloud(.94,71,1.07)
  cloud(.59,107,.82)
  cloud(.24,121,1.2)
 }else{
 for(let i=0;i<w*.29;i++){
  const x=rand(w),y=rand(125)
  ctx.fillStyle=['#9486cf','#635da3','#d7d5ff','#7168a9'][rand(4)]
  ctx.fillRect(x,y,1,1)
  if(i%19===0){
   ctx.fillStyle='#a09af6'
   ctx.fillRect(x-1,y,3,1)
   ctx.fillRect(x,y-1,1,3)
   ctx.fillStyle='#fff'
   ctx.fillRect(x,y,1,1)
  }
 }
 for(const [p,y] of [[.54,48],[.965,34]]){
  for(let a=0;a<14;a++){
   ctx.fillStyle='rgba(182,196,255,'+(.85-a*.06)+')'
   ctx.fillRect(Math.floor(p*w)+a,Math.floor(y-a*.55),2,1)
  }
 }
 for(let i=0;i<w/42;i++){
  const x=rand(w),y=105+rand(53)
  ctx.fillStyle='#fda3d526'
  for(let j=0;j<5;j++)ctx.fillRect(x+rand(35)-15,y+rand(5),6+rand(33),1+rand(2))
 }
 }

 // Broken slopes keep the silhouettes irregular at every aspect ratio.
 function ridge(layer,points,stops,edge){
  ctx=layers[layer].getContext('2d')
  const fill=gradient(stops)
  let segment=1
  for(let x=0;x<w;x++){
   const t=x/w
   while(t>points[segment][0])segment++
   const [a,y0]=points[segment-1], [b,y1]=points[segment]
   const rough=Math.sin(x*.38+layer)*1.15+Math.sin(x*.93)*.65+Math.cos(x*.17)*1.7
   const y=Math.round(y0+(y1-y0)*(t-a)/(b-a)+rough)
   ctx.fillStyle=fill
   ctx.fillRect(x,y,1,h-y)
   if(edge && y1>y0){
    ctx.fillStyle=edge
    ctx.fillRect(x,y,1,Math.floor((1-(t-a)/(b-a))*(3+rand(4))))
   }
  }
 }
 ridge(1,[[0,119],[.08,143],[.14,131],[.29,169],[.38,151],[.43,157],[.55,121],[.59,134],[.62,130],[.74,166],[.83,142],[.87,149],[.97,116],[1,128]],day?[[112,'#769fc8'],[180,'#bbd6e6']]:[[112,'#443888'],[180,'#8462af']],day?'#fffcee':'#c485db88')
 ridge(1,[[0,147],[.12,168],[.22,145],[.31,161],[.39,143],[.54,178],[.63,158],[.7,172],[.8,152],[.88,165],[1,133]],day?[[132,'#5287ab'],[195,'#95c5ca']]:[[132,'#2a2867'],[195,'#504286']],day?'#c6e4e2':'#8772d050')
 const compact=w<240
 if(!compact)skyline(ctx,w,day,false)
 ridge(2,[[0,153],[.13,190],[.25,166],[.44,208],[.56,172],[.76,209],[.87,175],[.9,180],[1,154]],day?[[142,'#39898a'],[230,'#82bc9d']]:[[142,'#191d50'],[230,'#282452']])
 ridge(2,[[0,180],[.21,228],[.31,210],[.47,234],[.62,202],[.75,238],[.88,217],[1,184]],day?[[175,'#257172'],[266,'#5c9e83']]:[[175,'#111634'],[266,'#0c1028']])
 if(compact)skyline(ctx,w,day,true)
}
const scene=document.getElementById('landscape')
if(scene){
 const motion=matchMedia('(prefers-reduced-motion: reduce)')
 const layers=Array.from(scene.children)
 let frame=0
 function position(){
  frame=0
  const y=Math.max(0,window.scrollY)
  const distance=motion.matches?0:scene.clientHeight*.16*y/(y+800)
  layers.forEach((el,i)=>{
   el.style.transform=distance?'translate3d(0,'+(-distance*[.16,.52,1][i])+'px,0)':'none'
  })
 }
 function schedule(){if(!frame)frame=requestAnimationFrame(position)}
 addEventListener('scroll',schedule,{passive:true})
 motion.addEventListener('change',()=>{drawLandscape();schedule()})
 document.addEventListener('visibilitychange',()=>{if(document.hidden)clearInterval(cityTimer);else drawLandscape()})
 new MutationObserver(drawLandscape).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']})
 new ResizeObserver(()=>{drawLandscape();position()}).observe(scene)
}

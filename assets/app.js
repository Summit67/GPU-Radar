'use strict'
const $=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)],params=new URLSearchParams(location.search),en=document.body.dataset.lang==='en'
const storage={get(k,f=''){try{return localStorage.getItem(k)||f}catch{return f}},set(k,v){try{localStorage.setItem(k,v)}catch{}}}
const root=document.documentElement
$('#theme').onclick=()=>{root.dataset.theme=root.dataset.theme==='light'?'dark':'light';storage.set('theme',root.dataset.theme)}
$('#menu').onclick=e=>e.currentTarget.setAttribute('aria-expanded',$('#nav').classList.toggle('open'))
document.addEventListener('click',e=>all('details[open]').forEach(x=>{if(!x.contains(e.target))x.open=false}))
document.addEventListener('keydown',e=>{if(e.key==='Escape'){all('details[open]').forEach(x=>x.open=false);$('#nav').classList.remove('open');$('#menu').setAttribute('aria-expanded','false')}})
all('select[name]').forEach(s=>{if([...s.options].some(o=>o.value===params.get(s.name)))s.value=params.get(s.name)})
const message=$('[role=alert]')
if(message){
const field=document.getElementsByName(message.textContent.split(' · ').pop())[0]
if(field?.labels?.length){message.textContent=message.textContent.split(' · ')[0]+' · '+field.labels[0].firstChild.textContent;field.setAttribute('aria-invalid','true')}
}
const estimate=$('#estimate')
if(estimate){
 function update(){
 const task=estimate.elements.task?.value||'llm'
 all('[data-for]').forEach(box=>{
 box.hidden=!box.dataset.for.split(' ').includes(task)||(box.id==='params'&&task==='llm'&&!!estimate.elements.model.value)
 box.querySelectorAll('input,select').forEach(el=>el.disabled=box.hidden)
 })
 }
 estimate.onchange=update;update()
}
if($('#unknown'))$('#unknown').textContent=$('#unknown').textContent.split(', ').map(k=>document.getElementsByName(k)[0].parentNode.firstChild.textContent).join(', ')
let selected=(params.get('ids')??storage.get('compare')).split(',').filter(x=>/^\d+$/.test(x)).slice(0,4)
function refresh(){
 storage.set('compare',selected.join(','))
 all('.compare').forEach(c=>{c.checked=selected.includes(c.value);c.disabled=!c.checked&&selected.length>=4})
 const tray=$('#tray')
 if(tray){tray.hidden=!selected.length;tray.href='/'+document.body.dataset.lang+'/compare?ids='+selected.join(',');tray.querySelector('span').textContent=selected.length+' / 4'}
}
if(document.body.dataset.page==='compare'&&!params.has('ids')&&selected.length)location.replace(location.pathname+'?ids='+selected.join(','))
all('.compare').forEach(c=>c.onchange=()=>{selected=c.checked?[...selected,c.value]:selected.filter(v=>v!==c.value);refresh()
 if(document.body.dataset.page==='compare') location.search='?ids='+selected.join(',')
})
refresh()
all('form').forEach(form=>form.addEventListener('submit',()=>{form.setAttribute('aria-busy','true')}))
window.addEventListener('pageshow',()=>all('form').forEach(f=>f.removeAttribute('aria-busy')))
const {ga,ym}=document.body.dataset
if(ga||ym){
 const dialog=$('#consent')
 $('#cookies').onclick=()=>dialog.hidden=false
 if(!storage.get('analytics'))dialog.hidden=false
 dialog.onclick=e=>{if(e.target.value){storage.set('analytics',e.target.value);location.reload()}}
 if(storage.get('analytics')==='yes'){
 const load=src=>{let s=document.createElement('script');s.src=src;s.async=true;document.head.append(s)}
 const event=params.has('run')||params.has('rate')?'calculate':''
 if(ga){window.dataLayer=[];function g(){window.dataLayer.push(arguments)}g('js',new Date());g('config',ga);if(event)g('event',event);load('https://www.googletagmanager.com/gtag/js?id='+ga)}
 if(ym){window.ym=function(){(window.ym.a=window.ym.a||[]).push(arguments)};window.ym.l=Date.now();window.ym(+ym,'init',{clickmap:false,trackLinks:false,webvisor:false});if(event)window.ym(+ym,'reachGoal',event);load('https://mc.yandex.ru/metrika/tag.js')}
 }
}
for(let k of ['utm_source','utm_medium','utm_campaign']){
 try{if(params.has(k))sessionStorage.setItem(k,params.get(k).slice(0,70))
 const v=sessionStorage.getItem(k);if(v)all('.outgoing').forEach(a=>{let u=new URL(a.href);u.searchParams.set(k,v);a.href=u})}catch{}
}

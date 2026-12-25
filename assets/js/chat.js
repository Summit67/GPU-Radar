(() => {
 const bot=document.getElementById('assistant')
 const form=document.getElementById('composer')
 const input=form.elements.q
 const log=document.getElementById('thread')
 const reset=document.getElementById('restart')
 const starter=document.getElementById('starter')
 const sendButton=form.querySelector('[type=submit]')
 const lang=document.documentElement.lang
 const tr=(ru,en)=>lang==='ru'?ru:en
 const placeholder=input.placeholder
 let state='',pending
 function bubble(message,mine=false){
  const el=document.createElement('div')
  el.className=mine?'bubble mine':'bubble'
  el.textContent=message
  log.append(el)
  return el
 }
 function showLast(){
  log.scrollTop=log.scrollHeight
  const last=log.lastElementChild
  if(last?.querySelector('.market-quotes')&&last.offsetHeight>log.clientHeight){
   log.scrollTop+=last.getBoundingClientRect().top-log.getBoundingClientRect().top-5
  }
  if(form.getBoundingClientRect().bottom>innerHeight)form.scrollIntoView({block:'nearest'})
 }
 function busy(on){
  sendButton.disabled=on
  bot.classList.toggle('waiting',on)
  form.setAttribute('aria-busy',String(on))
 }
 const key='radar-chat-'+lang+'-'+bot.dataset.currency
 let history=[]
 function display(response,answer){
   state=answer.state
   response.textContent=answer.message
   if(answer.quotes?.length){
    const group=document.createElement('div')
    group.className='market-quotes'
    for(const q of answer.quotes){
     const card=document.createElement('article')
     const title=document.createElement('strong')
     title.textContent=q.count+' × '+q.gpu+' · '+q.ram+' MB'
     const cost=document.createElement('b')
     cost.textContent='$'+q.rate+tr('/ч','/h')+' · $'+q.total+tr(' всего',' total')
     const meta=document.createElement('span')
     meta.textContent=[q.location,tr('Надёжность ','Reliability ')+q.reliability+'%', 'Machine ID '+q.machine,'#'+q.id].filter(Boolean).join(' · ')
     card.append(title,cost,meta)
     group.append(card)
    }
    response.append(group)
    const age=document.createElement('small')
    const mark=()=>{age.textContent=tr('Снимок рынка старше 45 секунд. Обновите цены перед выбором.','Snapshot older than 45 seconds. Refresh before choosing.')}
    const remaining=answer.checked_at*1000+45000-Date.now()
    if(remaining<=0)mark()
    else setTimeout(mark,remaining)
    response.append(age)
   }
   if(answer.notice){
    const note=document.createElement('small')
    note.textContent=answer.notice
    response.append(note)
   }
   const actions=document.createElement('div')
   actions.className='answers'
   for(const text of answer.choices){
    const btn=document.createElement('button')
    btn.type='button'
    btn.textContent=text
    btn.onclick=()=>ask(text)
    actions.append(btn)
   }
   for(const link of answer.links){
    if(!/^\/(?:go|en|ru)\//.test(link.url))continue
    const a=document.createElement('a')
    a.textContent=link.label
    a.href=link.url
    if(link.url.startsWith('/go/')){
     a.rel='noopener noreferrer nofollow'
     if(link.partner){a.rel+=' sponsored';a.textContent+=tr(' · Партнёрская ссылка',' · Affiliate link')}
     const url=new URL(a.href)
     for(const k of ['utm_source','utm_medium','utm_campaign']){
      try{const v=sessionStorage.getItem(k);if(v)url.searchParams.set(k,v)}catch{}
     }
     a.href=url.href
    }
    actions.append(a)
   }
   if(actions.children.length)response.append(actions)
   if(!answer.choices.length&&answer.links.length)bot.classList.add('solved')
 }
 try{
  const stored=JSON.parse(sessionStorage.getItem(key))
  if(stored&&Date.now()-stored.time<3600000){
   history=stored.history
   bot.classList.add('dialogue')
   log.hidden=reset.hidden=false
   starter.hidden=true
   for(const item of history){
    log.querySelectorAll('.answers button').forEach(el=>el.remove())
    bubble(item.message,true)
    display(bubble(''),item.answer)
   }
   if(log.lastElementChild?.querySelector('.market-quotes'))showLast()
   else log.scrollTop=log.scrollHeight
  }else sessionStorage.removeItem(key)
 }catch{}
 async function ask(message,task){
  if(!message||pending){form.removeAttribute('aria-busy');return}
  bot.classList.add('dialogue')
  bot.classList.remove('solved')
  log.hidden=reset.hidden=false
  starter.hidden=true
  log.querySelectorAll('.answers button').forEach(el=>el.remove())
  bubble(message,true)
  input.value=''
  input.style.height=""
  input.placeholder=tr('Ваш ответ или уточнение…','Reply or refine your request…')
  const response=bubble(tr('Проверяю…','Checking…'))
  const controller=new AbortController()
  pending=controller
  busy(true)
  showLast()
  const timer=setTimeout(()=>controller.abort(),25000)
  try{
   const r=await fetch('/api/chat',{method:'POST',signal:controller.signal,
    headers:{'Content-Type':'application/json','X-CSRFToken':form.dataset.token},
    body:JSON.stringify({lang,message,task,state,currency:bot.dataset.currency})})
   if(!r.ok)throw new Error(String(r.status))
   const answer=await r.json()
   if(pending!==controller)return
   display(response,answer)
   history.push({message,answer})
   history=history.slice(-10)
   try{sessionStorage.setItem(key,JSON.stringify({history,time:Date.now()}))}catch{}
  }catch(e){
   if(pending!==controller)return
   response.textContent=e.message==='400'?tr('Проверьте числа и единицы. Если диалог устарел, начните заново.','Check values and units. Start over if the chat expired.'):tr('Не удалось получить ответ. Повторите запрос чуть позже.','Unable to reply. Please retry shortly.')
   if(!input.value)input.value=message
  }finally{
   clearTimeout(timer)
   if(pending===controller){
    pending=null
    busy(false)
    showLast()
    if(innerWidth>700)input.focus({preventScroll:true})
   }
  }
 }
 form.addEventListener('submit',e=>{e.preventDefault();ask(input.value.trim())})
 input.addEventListener('input',()=>{input.style.height='auto';input.style.height=Math.min(180,input.scrollHeight)+'px'})
 input.addEventListener('keydown',e=>{
  if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!pending)form.requestSubmit()}
 })
 starter.querySelectorAll('[data-task]').forEach(a=>a.onclick=e=>{
  if(e.ctrlKey||e.metaKey||e.shiftKey)return
  e.preventDefault()
  ask(a.textContent.trim(),a.dataset.task)
 })
 reset.onclick=()=>{
  pending?.abort()
  pending=null
  busy(false)
  state=''
  history=[]
  try{sessionStorage.removeItem(key)}catch{}
  log.replaceChildren()
  log.hidden=reset.hidden=true
  starter.hidden=false
  bot.classList.remove('dialogue','solved')
  input.value=''
  input.style.height=""
  input.placeholder=placeholder
  input.focus({preventScroll:true})
 }
})()


export const $ = (s, root=document) => root.querySelector(s)
export const $$ = (s, root=document) => Array.from(root.querySelectorAll(s))
export const html = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]))
export const checked = yes => yes ? 'checked' : ''
export const disabled = yes => yes ? 'disabled' : ''
export const app = $('#app')
export const dialog = $('#dialog')
export const state = {user:{}, health:{}, works:[], task:null, photos:[], tab:'manual', mode:'search', matches:[], search:'', searchError:'',
  entry:{title:'',variant:'',fact:'',product_id:'',rights:false}, page:'new', phase:1, part:'cover', view:'video', version:0,
  checks:new Set(), opened:new Set(), dirty:false, playing:null, busy:false}
export const taskPath = () => '/api/tasks/'+state.task.id
export const file = name => taskPath()+'/media/'+encodeURIComponent(name)
export const run = () => state.task.runs.at(-1)
export const current = () => (state.version && state.task.versions.find(v=>v.version===state.version)) || state.task
export const at = key => key.split('.').reduce((d,k)=>d?.[k],state.task.draft)
export const source = value => ({sample:'示例商品',mock:'本地商品',manual:'自有商品',alliance:'精选联盟'}[value] || '示例商品')
export const status = {draft:'草稿',running:'制作中',approved:'可下载',review:'待核对',unknown:'待确认',waiting:'待取回',length:'时长待确认',failed:'可重试'}
export const seconds = n => Number(Number(n).toFixed(2))+' 秒'
export const stamp = time => new Date(time*1000).toLocaleString('zh-CN',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false})
export const touched = () => state.entry.title || state.entry.fact || state.entry.product_id || state.entry.variant || state.photos.length
const paths = {
  sparkle:'<path d="m10 4 2.3 6L19 12.5l-6.7 2.4L10 22l-2.3-7.1-6-2.4 6-2.5zM19 2v6m-3-3h6"/>',
  film:'<rect x="3" y="3" width="18" height="18" rx="4"/><path d="m10 8 6 4-6 4z"/>',
  grid:'<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
  help:'<circle cx="12" cy="12" r="9.5"/><path d="M9.2 9a2.8 2.8 0 0 1 5.6-.3c0 2.3-2.8 2.4-2.8 4.3m0 3.6h.01"/>',
  bookmark:'<path d="M5 5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16l-7-5-7 5z"/>',
  msg:'<path d="M20.5 14a4 4 0 0 1-4 4H10l-5 3v-4.3a4 4 0 0 1-2-3.5V8a4 4 0 0 1 4-4h10a3.5 3.5 0 0 1 3.5 4z"/><path d="M7.5 9H16m-8.5 4h5"/>',
  person:'<circle cx="12" cy="8" r="4"/><path d="M4 21a8 7 0 0 1 16 0"/>',
  plus:'<path d="M12 5v14M5 12h14"/>',
  upload:'<path d="M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5"/>',
  image:'<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="9" cy="9" r="2"/><path d="m4 19 5-5 3 3 4-5 5 6"/>',
  bag:'<path d="M5 7h14l2 14H3L5 7zM9 10V6a3 3 0 0 1 6 0v4"/>',
  script:'<rect x="4" y="3" width="16" height="18" rx="3"/><path d="M8 8h8m-8 4h8m-8 4h4"/>',
  video:'<rect x="2" y="5" width="14" height="14" rx="3"/><path d="m16 10 6-4v12l-6-4z"/>',
  play:'<path d="M7 4.8q0-1.3 1.3-.6l12 7.2q.9.6 0 1.2l-12 7.2q-1.3.7-1.3-.6Z" fill="currentColor" stroke="none"/>',
  pause:'<path stroke-width="4" d="M8 5v14M16 5v14"/>',
  download:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
  arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>',
  back:'<path d="M20 12H4m6 6-6-6 6-6"/>',
  right:'<path d="m9 5 7 7-7 7"/>',
  down:'<path d="m5 9 7 7 7-7"/>',
  close:'<path d="M6 6l12 12M18 6 6 18"/>',
  check:'<path d="m4 12 5 5L20 6"/>',
  done:'<circle cx="12" cy="12" r="10"/><path d="m7 12 3 3 7-7"/>',
  mobile:'<rect x="5" y="2" width="14" height="20" rx="3"/><path d="M10 18h4"/>',
  refresh:'<path d="M4 4v6h6M20 20v-6h-6M4 10a8 8 0 0 1 15-3M20 14a8 8 0 0 1-15 3"/>',
  microphone:'<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v1a7 7 0 0 0 14 0v-1M12 18v4"/>',
  speaker:'<path d="M3 8h4l5-4v16l-5-4H3zM16 8a6 6 0 0 1 0 8M19 5a10 10 0 0 1 0 14"/>',
  clock:'<circle cx="12" cy="12" r="9.5"/><path d="M12 6.5V12l4 2"/>',
  trash:'<path d="M3 6h18M9 6V3h6v3M5 6l1.6 15h10.8L19 6M10 10v7m4-7v7"/>',
  pencil:'<path d="m5 14 12-12 5 5-12 12-7 2zM14 5l5 5M13 21h8"/>',
  copy:'<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M5 17H3V5a2 2 0 0 1 2-2h12v2"/>',
  shield:'<path d="m12 2 9 4v5c0 5-5 9-9 11-4-2-9-6-9-11V6zM8 12l3 3 5-6"/>',
  lock:'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/>',
  expand:'<path d="M4 9V4h5M4 15v5h5M20 9V4h-5m5 11v5h-5"/>',
  search:'<circle cx="10" cy="10" r="7"/><path d="m16 16 5 5"/>',
  more:'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  layers:'<path d="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5"/>'
}
export const icon = name => '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24">'+paths[name]+'</svg>'
export const note = (text,tone='') => '<div class="note '+tone+'">'+html(text)+'</div>'
export const link = (action,text,cls='',value='',attrs='') => '<button type="button" class="'+cls+'" data-action="'+action+'" data-value="'+html(value)+'" '+attrs+'>'+text+'</button>'
export const tab = (action,value,label,active) => link(action,label,'tab'+(value===active?' selected':''),value,'aria-pressed="'+(active===value)+'"')
export const tip = (action,name,title,value='')=>link(action,icon(name),'icon-only',value,'title="'+title+'" aria-label="'+title+'"')
export const close = () => dialog.close()
export function modal(title,content,style=''){
  dialog.className=style
  $('#dialog-body').innerHTML='<div class="line split dialog-heading"><h2 id="dialog-title">'+html(title)+'</h2>'+tip('close','close','关闭')+'</div>'+content+'<div class="dialog-error" role="alert" hidden></div>'
  if(!dialog.open) dialog.showModal()
  dialog.scrollTop=0
}
export const actions = (...buttons) => '<div class="dialog-actions">'+buttons.join('')+'</div>'
let toastTimer
export function notify(text,error=false){
  if(error && dialog.open){
    const el=$('.dialog-error')
    el.hidden=false
    el.textContent=text
    el.scrollIntoView({block:'nearest'})
    return
  }
  const el=$('#toast')
  el.textContent=text
  el.className=error?'error':''
  el.hidden=false
  clearTimeout(toastTimer)
  toastTimer=setTimeout(()=>el.hidden=true,error?6200:3000)
}
export async function api(path,data,method,options={}){
  const body=data instanceof FormData?data:data==null?undefined:JSON.stringify(data)
  let response
  try{
    const headers=typeof body==='string'?{'Content-Type':'application/json'}:{}
    if(state.user.invited&&state.user.space)headers['X-Euler-Space']=state.user.space
    response=await fetch(path,{method:method || (body?'POST':'GET'),headers,body,...options})
  }catch(e){
    if(e.name==='AbortError') throw e
    throw new Error('暂时连不上工作台，请检查网络后再试。')
  }
  const result=await response.json().catch(()=>({}))
  if(!response.ok){
    const error=new Error(result.error || '工作台暂时繁忙，请稍后重试。')
    error.status=response.status
    if(response.status===401 && path!=='/api/login' && !result.catalog) document.dispatchEvent(new Event('expired'))
    throw error
  }
  return result
}
export function setTitle(title){
  document.title=title
}
export const pill = (label,theme='')=>'<span class="pill '+theme+'">'+html(label)+'</span>'

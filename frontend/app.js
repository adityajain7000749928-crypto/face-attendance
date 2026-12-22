const $=id=>document.getElementById(id), say=t=>$('msg').textContent=t;
const wait=ms=>new Promise(r=>setTimeout(r,ms));
let stream;
async function start(facingMode){
  stream?.getTracks().forEach(t=>t.stop());
  try{stream=await navigator.mediaDevices.getUserMedia({video:{facingMode,width:{ideal:1920},height:{ideal:1080}}});$('video').srcObject=stream;say('Camera is on')}
  catch(e){say('Camera did not open. Allow camera access in the browser.')}
}
function snap(){
  const v=$('video');
  if(!v.videoWidth){say('Open the camera first');throw Error('no camera')}
  const c=document.createElement('canvas');c.width=v.videoWidth;c.height=v.videoHeight;
  c.getContext('2d').drawImage(v,0,0);
  return c.toDataURL('image/jpeg',0.92);
}
async function call(path,body,method){
  const r=await fetch('/api/'+path,{method:method||(body?'POST':'GET'),headers:{'Content-Type':'application/json','X-Key':sessionStorage.getItem('key')||''},body:body&&JSON.stringify(body)});
  if(!r.ok){const d=await r.json().catch(()=>({}));const m=typeof d.detail=='string'?d.detail:'Fill in all the fields';say(m);throw Error(m)}
  return r;
}
async function send(path,body){say('Working...');say((await (await call(path,body)).json()).message)}
const session=()=>localStorage.getItem('session')||'';
let running=false;
const colors={present:'#22c55e',checking:'#facc15',unknown:'#f97316',fake:'#ef4444'};
async function register(){await send('students',{roll:$('roll').value.trim(),name:$('name').value.trim(),image:snap()});students()}
async function cctv(){await send('cctv',{session:session(),url:$('url').value.trim()});list()}
function draw(boxes){
  const c=$('overlay'),g=c.getContext('2d');
  c.width=$('video').videoWidth;c.height=$('video').videoHeight;
  g.lineWidth=Math.max(3,c.width/250);g.font='bold '+Math.max(18,c.width/40)+'px sans-serif';
  for(const b of boxes){g.strokeStyle=g.fillStyle=colors[b.status];g.strokeRect(b.x,b.y,b.w,b.h);g.fillText(b.label+(b.status=='present'?' ✓':''),b.x,Math.max(24,b.y-8))}
}
async function list(){
  const rows=await (await call('present?session='+encodeURIComponent(session()))).json();
  if(!$('count'))return;
  $('count').textContent=rows.length;
  $('list').replaceChildren(...rows.map(r=>{const li=document.createElement('li');li.textContent=`${r.roll} ${r.name}, ${r.time}`;return li}));
}
async function toggle(){
  if(running){running=false;return}
  if(!session())return say('Enter the class name first');
  if(!stream)await start('user');
  running=true;$('auto').textContent='Stop attendance';say('Attendance is running. Look at the camera.');
  try{
    while(running){
      if($('video').videoWidth){
        const d=await (await call('scan',{session:session(),image:snap()})).json();
        if(running){draw(d.boxes);await list()}
      }
      await wait(150);
    }
  }catch(e){}
  running=false;draw([]);$('auto').textContent='Start attendance';
}
async function report(){
  const r=await call('report?session='+encodeURIComponent(session())+'&day='+$('day').value);
  const a=document.createElement('a');a.href=URL.createObjectURL(await r.blob());a.download='attendance.xlsx';a.click();say('Report downloaded');
}
const make=(tag,text)=>{const e=document.createElement(tag);e.textContent=text;return e};
const summary=async day=>(await call('summary?session='+encodeURIComponent(session())+'&day='+(day||''))).json();
function save(){
  if(!$('key').value||!$('session').value.trim())return say('Enter both the teacher key and the class');
  sessionStorage.setItem('key',$('key').value);localStorage.setItem('session',$('session').value.trim());dashboard().then(()=>say('Class opened'));
}
async function dashboard(){
  const rows=await summary(), p=rows.filter(r=>r.time).length, pc=rows.length?Math.round(p*100/rows.length):0;
  $('total').textContent=rows.length;$('present').textContent=p;$('absent').textContent=rows.length-p;
  $('bar').value=pc;$('percent').textContent=pc+'% attendance in '+session();
}
async function students(){
  const rows=await (await call('students')).json();
  $('list').replaceChildren(...rows.map(r=>{
    const li=make('li',r.roll+' '+r.name+' '), b=make('button','Delete');
    b.onclick=async()=>{if(confirm('Delete '+r.name+' and their attendance?')){await call('students/'+encodeURIComponent(r.roll),null,'DELETE');students()}};
    li.append(b);return li}));
}
async function table(){
  const find=$('find').value.toLowerCase(), want=$('filter').value;
  const rows=(await summary($('day').value)).map(r=>({...r,status:r.time?'Present':'Absent'}))
    .filter(r=>(r.roll+' '+r.name).toLowerCase().includes(find)&&(!want||r.status==want));
  $('rows').replaceChildren(...rows.map(r=>{const tr=make('tr','');tr.className=r.status;tr.append(...[r.roll,r.name,r.status,r.time||''].map(t=>make('td',t)));return tr}));
}
const page=document.body.dataset.page;
document.querySelector(`nav a[href="${page}.html"]`).className='on';
if(page=='index')$('session').value=session();
if(sessionStorage.getItem('key')&&session())({index:dashboard,register:students,attendance:list,reports:table})[page]();
else if(page!='index')location.href='index.html';

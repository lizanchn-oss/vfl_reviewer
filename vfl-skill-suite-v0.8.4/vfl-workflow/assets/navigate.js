// Enabling Excel requires a server-rendered, authenticated loopback page.
const excelNav=(()=>{
  const session=__VFL_SESSION__;
  let busy=false,connected=!!session;
  const controls=$('excel-controls'),status=$('excel-status');
  function say(text,error=false){
    status.textContent=text;
    status.classList.toggle('nav-error',error);
  }
  async function send(route,data){
    const response=await fetch('./'+route,{method:'POST',redirect:'error',cache:'no-store',
        credentials:'omit',headers:{'Content-Type':'application/json','X-VFL-Session':session.key},
        body:JSON.stringify(data)});
    const reply=await response.json();
    if(!response.ok)throw new Error(reply.error||'请重新启动增强报告。');
    return reply;
  }
  const offline=r=>jumpSource(r.sheet,r.coordinate);
  function disconnect(){
    connected=false;
    $('excel-name').textContent='已断开 Excel';
    for(const el of document.querySelectorAll('button.d-ref.live')){
      el.classList.remove('live');el.title='打开原表快照';
    }
    for(const el of document.querySelectorAll('#d-detail .d-tip')){
      if(el.textContent.startsWith('点击绿色坐标'))el.textContent='当前坐标仅打开原表快照。';
    }
    say('坐标改为查看快照，Excel 保持打开。');
    $('excel-stop').hidden=true;
  }
  async function open(r){
    if(!connected)return offline(r);
    if(busy){say('正在等待 Excel 响应，请勿重复点击。');return}
    busy=true;
    say('正在核对 '+refString(r)+' …');
    try{
      const result=await send('goto',{sheet:r.sheet,coordinate:r.coordinate});
      say((result.reused?'已复用':'已打开')+' Excel · '+r.sheet+'!'+result.coordinate+'  '+result.warning,!!result.warning);
    }catch(err){
      if(err instanceof TypeError || err instanceof SyntaxError){
        disconnect();
        say('定位服务已断开，已切回快照。可用 Open-VFL.cmd 重新启动。',true);
        return offline(r);
      }
      say(err.message,true);
      status.append(' ',linkButton('查看原表快照',()=>offline(r),'nav-alt'));
    }finally{busy=false}
  }
  function init(){
    if(!session){
      controls.hidden=true;
      return;
    }
    controls.hidden=false;
    $('excel-name').textContent='Excel 直达  ·  '+session.name;
    say('点击坐标定位原表，网页对照可随时使用。');
    $('excel-stop').onclick=async()=>{
      if(busy){say('请等待本次定位结束后再退出。');return}
      busy=true;
      try{
        await send('stop',{});
        disconnect();
      }catch{say('未能确认服务状态，可继续使用网页对照。',true)}
      finally{busy=false}
    };
    $('d-store').textContent='本机服务重启后地址会变化，关闭前请导出核对记录。';
  }
  function loaded(){
    if(connected)send('loaded',{}).catch(()=>{});
  }
  return {init,open,offline,loaded,enabled:()=>connected};
})();

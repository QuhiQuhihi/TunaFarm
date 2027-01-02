const field=$('#ma-field'),canvas=$('canvas'),ctx=canvas.getContext('2d');
let W,H,marks=[],frame=0,scale=1,pan=null;
const pos=g=>[W/2+state.dx+g.x*scale,H/2+9+state.dy+g.y*scale];
function level(){return state.zoom<1.38?'a':state.zoom<2.32||state.month?'f':'x'}
function mapItems(){
  const sel=state.sel,k=level();
  let groups=cur()[k];
  if(state.filter!=='all')groups=filtered(state.filter);
  else if(k==='a'&&!state.month){
    // Overlay one leading example per visible change type before the user zooms.
    const featured=[],used=new Set();
    for(const g of filtered('all')){
      const p=phase(g);
      if(!p||used.has(p)||g===sel||g===match(sel))continue;
      featured.push(g);used.add(p);
    }
    const covered=new Set(featured.concat(sel||[]).map(g=>overlaps(g,cur().a)[0]?.g));
    groups=groups.filter(g=>!covered.has(g)).concat(featured);
  }
  if(sel){
    const other=match(sel);
    groups=groups.filter(g=>g!==sel&&g!==other);
    groups=groups.concat(sel);
  }
  return groups;
}
function stroke(x,y,r,t,c,w=1){
  ctx.beginPath();ctx.arc(x,y,r,0,2*Math.PI);
  if(t){ctx.fillStyle=t;ctx.fill()}
  if(c){ctx.lineWidth=w;ctx.strokeStyle=c;ctx.stroke()}
}
function line(x,y,u,v,c,width=1){
  ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(u,v);ctx.strokeStyle=c;ctx.lineWidth=width;ctx.stroke();
}
function relief(){
  // Isolines of projected listing density. The field does not encode returns.
  const grid=5,nx=Math.ceil(W/grid)+1,ny=Math.ceil(H/grid)+1;
  const a=new Float32Array(nx*ny), map=document.createElement('canvas');
  map.width=nx;map.height=ny;
  const c=map.getContext('2d'),im=c.createImageData(nx,ny);
  for(const g of cur().f){
    let [x,y]=pos(g);x/=grid;y/=grid;
    const width=(1.9+.32*Math.sqrt(g.m.length))*Math.min(2,Math.pow(state.zoom,.55))*Math.max(.76,Math.min(W,H)/540);
    const delta=width*3,weight=.62+Math.max(0,g.r);
    for(let j=Math.max(0,Math.floor(y-delta));j<Math.min(ny,y+delta);j++)
      for(let i=Math.max(0,Math.floor(x-delta));i<Math.min(nx,x+delta);i++)
        a[i+nx*j]+=weight*Math.exp(-((x-i)**2+(y-j)**2)/(2*width*width));
  }
  const max=Math.max(.5,a.reduce((m,v)=>Math.max(m,v),0));
  for(let u=0;u<a.length;u++){
    const z=Math.min(1,a[u]/max*1.25),x=(u%nx)/nx;
    im.data.set([7+z*(13-x*9),24+z*(58+45*x),43+z*(102-10*x),255],4*u);
  }
  c.putImageData(im,0,0);ctx.drawImage(map,-grid/2,-grid/2,nx*grid,ny*grid);
  for(const t of [.045,.085,.14,.21,.30,.41,.54,.7,.86]){
    const v=t*max;
    ctx.beginPath();
    for(let j=0;j<ny-1;j++)for(let i=0;i<nx-1;i++){
      const ix=i+j*nx;
      const p=a[ix],q=a[ix+1],r=a[ix+nx+1],s=a[ix+nx];
      if(Math.min(p,q,r,s)>v||Math.max(p,q,r,s)<v)continue;
      const pairs=[];
      if((p<v)!==(q<v))pairs.push([i+(v-p)/(q-p),j]);
      if((q<v)!==(r<v))pairs.push([i+1,j+(v-q)/(r-q)]);
      if((r<v)!==(s<v))pairs.push([i+(v-s)/(r-s),j+1]);
      if((s<v)!==(p<v))pairs.push([i,j+(v-p)/(s-p)]);
      for(let k=1;k<pairs.length;k+=2){
        ctx.moveTo(pairs[k-1][0]*grid,pairs[k-1][1]*grid);
        ctx.lineTo(pairs[k][0]*grid,pairs[k][1]*grid);
      }
    }
    ctx.strokeStyle='rgba(116,213,233,'+(.11+.21*t)+')';ctx.lineWidth=.85;ctx.stroke();
  }
  ctx.fillStyle='#b3e6f521';
  for(let i=13;i<W;i+=25)for(let j=12;j<H;j+=25)ctx.fillRect(i,j,1.1,1.1);
}
function glyph(x,y,g,active,dim=false){
  const r=3+Math.sqrt(g.m.length)*.95;
  const p=g.k==='a'||state.month?'':phase(g);
  const hue=active?'#93ffdf':colors[p]||'#97deef';
  ctx.save();
  ctx.globalAlpha=dim?.35:1;
  stroke(x,y,r+1,hue+'1f',hue+'5c');
  if(p||active){
    ctx.setLineDash(p==='split'?[3,3]:[]);
    stroke(x,y,r+4,null,hue,active?1.8:1.1);
    ctx.setLineDash([]);
    if(p==='merge'||p==='both'||active)stroke(x,y,r+7,null,hue+'88');
  }
  ctx.globalAlpha*=Math.max(.48,Math.min(1,.42+g.r*.95));
  ctx.shadowColor=hue;ctx.shadowBlur=active?18:9;stroke(x,y,r*.61,hue);
  ctx.restore();
  stroke(x,y,1.6,active?'#fff':'#d4fcffbf');
  return r;
}
function draw(){
  if(state.mode==='flow')return;
  W=field.clientWidth;H=field.clientHeight;if(!W||!H)return;
  const ratio=Math.min(devicePixelRatio||1,2);
  canvas.width=W*ratio;canvas.height=H*ratio;
  ctx.setTransform(ratio,0,0,ratio,0,0);
  scale=Math.min((W-68)/2,(H-107)/2)*state.zoom;
  const k=level(),list=mapItems(),sel=state.sel;
  const stocks=state.zoom>=3.6&&sel;
  const area=$('#ma-marks');area.replaceChildren();
  marks=[];
  relief();
  const collision=[[0,0,Math.min(245,W*.58),65],[W-148,0,W,66],[W-60,H-172,W,H],[0,H-35,W,H]];
  function pinAt(a,title,kind,extra,force=false){
    const {x,y,r,g,stock}=a;
    if(!force&&(x<-8||x>W+8||y<44||y>H-24))return;
    const btn=document.createElement('button');
    btn.className='pin '+kind;
    btn.innerHTML=esc(title)+(extra?'<b>'+esc(extra)+'</b>':'');
    if(stock!=null)btn.dataset.stock=stock;
    else btn.dataset.mark=g.id;
    area.append(btn);
    const w=btn.offsetWidth,h=btn.offsetHeight;
    const candidates=[[x-w/2,y-r-h-5],[x-w/2,y+r+6],[x+r+6,y-h/2],[x-r-w-6,y-h/2]];
    let chosen;
    for(let [u,v] of candidates){
      u=Math.max(6,Math.min(W-w-6,u));v=Math.min(H-h-32,Math.max(v,6));
      if(!collision.some(([a,b,c,d])=>u<c&&v<d&&u+w>a&&v+h>b)){chosen=[u,v];break}
    }
    if(!chosen&&force)chosen=[Math.max(5,Math.min(W-w-6,x-w/2)),Math.max(65,Math.min(H-h-40,y-r-h-7))];
    if(!chosen){btn.remove();return}
    const [u,v]=chosen;
    collision.push([u-6,v-4,u+w+6,v+h+4]);
    btn.style.left=u+'px';btn.style.top=v+'px';
    if(Math.abs(u+w/2-x)>16||kind==='parent')line(x,y,u+w/2,v+h/2,'#a2cddd80');
  }
  if(stocks){
    // This is a constituent inspection layout, not a distance matrix for stocks.
    ctx.fillStyle='#05172cb8';ctx.fillRect(0,0,W,H);
    const n=sel.m.length,rad=Math.min(W*.42,(H-130)*.46);
    for(const [j,stock] of sel.m.entries()){
      const a=j*2.39996,r=rad*Math.sqrt((j+1)/(n+1));
      const x=W/2+Math.cos(a)*r,y=H/2+8+Math.sin(a)*r;
      const focus=stock===state.focusStock;
      line(W/2,H/2+8,x,y,'#8bdfeb26');stroke(x,y,focus?9:5,focus?'#ffc76f':'#78e2d7','#d5fffbad');
      marks.push({x,y,r:7,g:sel,stock});
    }
    for(const a of marks.slice().sort((a,b)=>+(b.stock===state.focusStock)-+(a.stock===state.focusStock)))
      pinAt(a,n>16?sec(a.stock):company(a.stock).length<12?company(a.stock):sec(a.stock),a.stock===state.focusStock?'picked':'',null,a.stock===state.focusStock);
    stageTitle(name(sel),'구성 종목 '+n+'개 · 중심성 순서로 펼침');
  }else{
    for(const g of cur().f){
      const [x,y]=pos(g);
      if(k==='a'||state.filter!=='all')stroke(x,y,1.6,'#c9fffe77');
    }
    // Show exact individual stock counts as a deterministic halo of members.
    const fine=k!=='a';
    for(const g of list){
      let [x,y]=pos(g);
      if(x<-50||x>W+50||y<-45||y>H+45)continue;
      if(state.filter==='all'){
        const adj=cur()[g.k][g.rank];
        if(adj&&g.dist<.49)line(x,y,...pos(adj),'#a7e6ee2b');
        for(let j=0;j<g.m.length;j++){
          const a=(g.m[j]+1)*2.399963,jr=3+Math.sqrt(j+1)*(fine?3:2.2);
          stroke(x+Math.cos(a)*jr,y+Math.sin(a)*jr,.78,'#c5ffff87');
        }
      }
      const r=glyph(x,y,g,g===sel);
      marks.push({x,y,r,g});
    }
    const picked=marks.find(a=>a.g===sel);
    if(picked){
      pinAt(picked,name(sel),'picked',sel.m.length+'종목',true);
      const hist=historyOf(sel),lead=hist[0];
      const sources=state.month?[]:parents(lead).filter(a=>major(lead,a));
      if(lead.event&&sources.length){
        for(const src of sources.slice(0,3)){
          const [x,y]=pos(src.g),[bx,by]=pos(lead);
          ctx.setLineDash([4,4]);line(x,y,bx,by,'#ffcb82c9',1.7);ctx.setLineDash([]);
          stroke(x,y,7,'#392c24','#ffc580',2);
          const a={x,y,r:7,g:src.g,origin:true};marks.push(a);
          pinAt(a,ym(src.g.n).slice(2)+' 출처','parent',src.g.m.length+'종목');
        }
        for(let i=1;i<hist.length;i++){
          line(...pos(hist[i-1]),...pos(hist[i]),'#a8ffe4d6',1.8);
          stroke(...pos(hist[i-1]),3,'#a8ffe4');
        }
      }
    }
    const visible=new Set();
    const ordered=marks.filter(m=>!m.origin&&m.g!==sel).sort((a,b)=>{
      const importance=g=>g.k==='a'?g.r*6+Math.log(g.m.length+2):rank(g);
      return importance(b.g)-importance(a.g);
    });
    for(const a of ordered){
      const g=a.g;
      if(!g.name&&state.filter==='all'&&!fine)continue;
      const label=name(g);
      if(visible.has(label)&&state.zoom<1.95)continue;
      if(visible.size>=Math.max(8,Math.min(22,Math.floor(W*H/18800))))break;
      const before=collision.length;
      pinAt(a,label,visible.size<7?'loud':'',state.filter!=='all'||fine?g.m.length:'');
      if(collision.length>before&&k==='a'&&g.k!=='a'&&phase(g))area.lastChild.insertAdjacentHTML('afterbegin',tag(phase(g)));
      if(collision.length>before)visible.add(label);
    }
    const grouped=state.filter==='all';
    stageTitle(grouped?'미국 시장 · '+keys[k]:filterName(state.filter)+' · '+list.length+'개',
      (grouped?cur().n.toLocaleString()+'종목':'해당 시점 기준')+'  ·  '+(state.month?'월말':'분기말')+'  ·  '+Math.round(state.zoom*100)+'%');
  }
  $('#ma-legend').innerHTML=stocks?'<span>종목 위치는 거리와 무관합니다</span>':
   '<span><b>● ◉</b> 종목 수</span><span><b>░ ▓</b> 동조성</span><span>가까울수록 유사 · 2D 근사</span>';
  $('[data-zoom="1"]').disabled=state.zoom>=4;
  $('[data-zoom="-1"]').disabled=state.zoom<=1;
}
function schedule(){cancelAnimationFrame(frame);frame=requestAnimationFrame(draw)}
function zoom(f,x=W/2,y=H/2){
  const before=state.zoom;
  const z=Math.min(state.sel?4:3.35,Math.max(1,before*f));
  const [ox,oy]=[W/2,H/2+9];
  state.dx=x-ox-(x-ox-state.dx)*z/before;state.dy=y-oy-(y-oy-state.dy)*z/before;
  state.zoom=z;
  if(z===1)resetMap();
  $('#ma-tip').hidden=true;schedule();
}
function center(g,z){
  state.zoom=z;const scale=Math.min((W-68)/2,(H-107)/2)*z;
  state.dx=-g.x*scale;state.dy=-g.y*scale;schedule();
}
function chooseMark(a){
  if(a.stock!=null){state.focusStock=a.stock;state.tab='members';panel();schedule();return}
  const g=a.g;stop();
  if(a.origin||g.n!==state.n){jump(g);return}
  if(g===state.sel){center(g,state.zoom<1.38?1.65:state.zoom<2.32?2.62:4);return}
  setSelection(g,{reset:false});
  if(g.k==='a')center(g,1.65);
  render();
}
const relative=e=>{const r=canvas.getBoundingClientRect();return [e.clientX-r.left,e.clientY-r.top]};
function hit(x,y){
  let best=null,min=Infinity;
  for(const a of marks){
    const d=Math.hypot(a.x-x,a.y-y);
    if(d<Math.max(12,a.r+4)&&d<min){min=d;best=a}
  }
  return best;
}
function tip(a){
  const box=$('#ma-tip');
  box.hidden=!a;
  if(!a)return;
  const g=a.g;
  box.innerHTML=a.stock!=null?stockText(a.stock):
    '<strong>'+esc(name(g))+'</strong><small>'+ym(g.n)+' · '+cl(g)+' · '+g.m.length+'종목</small><small>내부 상관 '+fmt(g.r)+' · '+esc(g.m.slice(0,3).map(sec).join(' · '))+'</small>';
  box.style.left=Math.max(4,Math.min(W-box.offsetWidth-6,a.x+15))+'px';
  box.style.top=Math.max(4,Math.min(H-box.offsetHeight-5,a.y+14))+'px';
}
canvas.onpointerdown=e=>{
  if(state.mode!=='map')return;
  pan={x:e.clientX,y:e.clientY,u:state.dx,v:state.dy};canvas.setPointerCapture(e.pointerId);tip(null);
};
canvas.onpointermove=e=>{
  if(!pan){const a=hit(...relative(e));tip(a);canvas.style.cursor=a?'pointer':'grab';return}
  if(state.zoom<=1||state.zoom>=3.6)return;
  const lim=Math.min(W,H)*state.zoom*.46;
  state.dx=Math.max(-lim,Math.min(lim,pan.u+e.clientX-pan.x));
  state.dy=Math.max(-lim,Math.min(lim,pan.v+e.clientY-pan.y));schedule();
};
canvas.onpointerup=e=>{
  if(!pan)return;
  const moved=Math.hypot(pan.x-e.clientX,pan.y-e.clientY);pan=null;
  if(moved<5){const a=hit(...relative(e));if(a)chooseMark(a)}
};
canvas.onpointercancel=()=>pan=null;
canvas.onpointerleave=()=>tip(null);
field.addEventListener('wheel',e=>{
  if(state.mode==='flow'||e.ctrlKey)return;
  e.preventDefault();zoom(Math.exp(Math.max(-.38,Math.min(.38,-e.deltaY*.0028))),...relative(e));
},{passive:false});
$('#ma-marks').onpointerover=e=>{
  const b=e.target.closest('[data-mark]');if(b)tip(marks.find(m=>m.g.id===b.dataset.mark));
};
$('#ma-marks').onpointerout=()=>tip(null);

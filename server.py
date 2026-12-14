#!/usr/bin/env python3
"""Classroom artillery game. Python standard library only."""
import json, math, os, random, secrets, socket, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from pathlib import Path

ROOT=Path(__file__).resolve().parent
PORT=int(os.environ.get('PORT','8765')); W=1200; H=650; STEP=6; MAX_PLAYERS=32
HOST=secrets.token_urlsafe(32); LOCK=threading.RLock()
TEACHER_PASSWORD=os.environ.get('TEACHER_PASSWORD',''); CLASS_CODE=os.environ.get('CLASS_CODE','')
if len(TEACHER_PASSWORD)<12 or len(CLASS_CODE)<8:
    raise SystemExit('Set TEACHER_PASSWORD (12+ characters) and CLASS_CODE (8+ characters).')
COLORS=['#4bc9ff','#ff727e','#ffcf52','#a795ff','#63e6ad','#fa9e56','#e585cb','#b0d7ee']
MAPS={'island':'황혼의 협곡','snow':'설원의 요새','desert':'붉은 사막'}
G={'phase':'lobby','players':{},'order':[],'turn':None,'turn_no':0,'deadline':0,'wind':0,'terrain':[], 'map':'island','mode':'team','seconds':20,'shot':None,'pending':None,'winner':None,'log':[],'rev':0}

def now(): return time.time()
def log(s): G['log']=(G['log']+[s])[-7:]
def bump(): G['rev']+=1
def terrain_y(x):
    a=G['terrain']; v=max(0,min(W,float(x)))/STEP; i=min(len(a)-2,int(v)); return a[i]+(a[i+1]-a[i])*(v-i)
def make_terrain(kind):
    rng=random.Random(random.randrange(10**9)); off=rng.uniform(0,6); out=[]
    for x in range(0,W+1,STEP):
        z=x/W
        if kind=='snow': y=430+42*math.sin(z*math.pi*4+off)+27*math.sin(z*math.pi*8+off)+35*math.cos(z*math.pi*2)
        elif kind=='desert': y=455+66*math.sin(z*math.pi*3+off)+30*math.cos(z*math.pi*7)+13*math.sin(z*math.pi*13)
        else: y=438+55*math.cos(z*math.pi*4+off)+32*math.sin(z*math.pi*7)+32*math.sin(z*math.pi*2)
        out.append(round(max(345,min(535,y)),1))
    return out

def live(): return [i for i in G['order'] if G['players'][i]['hp']>0]
def check_win():
    a=live()
    if not a: winner='무승부'
    elif G['mode']=='team' and len({G['players'][i]['team'] for i in a})==1: winner=('블루팀' if G['players'][a[0]]['team']==0 else '레드팀')+' 승리!'
    elif G['mode']=='ffa' and len(a)==1: winner=G['players'][a[0]]['name']+' 승리!'
    else: return False
    G.update(phase='over',turn=None,deadline=0,winner=winner,shot=None,pending=None); log(winner); bump(); return True

def next_turn():
    if check_win(): return
    a=G['order']; prev=G['turn']; idx=a.index(prev) if prev in a else -1
    for j in range(1,len(a)+1):
        i=a[(idx+j)%len(a)]; p=G['players'][i]
        if p['hp']>0:
            G.update(phase='turn',turn=i,deadline=now()+G['seconds'],wind=random.randint(-8,8),shot=None,pending=None,turn_no=G['turn_no']+1)
            p['move']=75; log(p['name']+'의 차례'); bump(); return

def start(data):
    ids=list(G['players']);
    if len(ids)<2: raise ValueError('학생 2명 이상 접속해야 합니다.')
    G['map']=data.get('map','island') if data.get('map') in MAPS else 'island'
    G['mode']='ffa' if data.get('mode')=='ffa' else 'team'; G['seconds']=max(10,min(60,int(data.get('seconds',20))))
    random.shuffle(ids); G['order']=ids; G['terrain']=make_terrain(G['map']); G['log']=[]
    # Alternating teams and interleaved start positions keep both teams in the action.
    for j,i in enumerate(ids):
        p=G['players'][i]; x=45+(W-90)*j/max(1,len(ids)-1); team=j%2
        p.update(hp=100,x=round(x,1),team=team,color=COLORS[team] if G['mode']=='team' else COLORS[j%len(COLORS)],angle=45 if x<W/2 else 135,power=55,move=75,heavy=2,score=0)
    G.update(turn=None,turn_no=0,phase='turn',winner=None,shot=None,pending=None); log('전투 시작!'); next_turn()

def reset():
    for p in G['players'].values(): p.update(hp=100,score=0,heavy=2)
    G.update(phase='lobby',turn=None,turn_no=0,deadline=0,winner=None,shot=None,pending=None,terrain=[],order=[],log=[]); bump()

def resolve_shot():
    q=G['pending'];
    if not q: return
    impact=q['impact']; shooter=G['players'].get(q['shooter']); hits=[]
    if impact:
        x,y=impact; radius=q['radius']; damage=q['damage']; crater=q['crater']
        for i,p in G['players'].items():
            if p['hp']<=0: continue
            dist=math.hypot(p['x']-x,terrain_y(p['x'])-12-y)
            if dist<radius:
                d=max(4,round(damage*(1-dist/radius)**.65)); actual=min(d,p['hp']); p['hp']-=actual
                if shooter and i!=q['shooter'] and (G['mode']=='ffa' or p['team']!=shooter['team']): shooter['score']+=actual
                hits.append(p['name']+' -'+str(actual)+(' (격파)' if p['hp']==0 else ''))
        for j,old in enumerate(G['terrain']):
            dx=j*STEP-x
            if abs(dx)<crater:
                depth=math.sqrt(max(0,crater**2-dx**2))*.74
                G['terrain'][j]=round(min(H-28,max(old,y+depth)),1)
    log(' · '.join(hits) if hits else '포탄이 빗나갔습니다.'); next_turn()

def tick():
    if G['phase']=='projectile' and now()>=G['deadline']: resolve_shot()
    elif G['phase']=='turn' and now()>=G['deadline']:
        p=G['players'].get(G['turn']); log((p['name'] if p else '')+' 시간 초과'); next_turn()

def require_turn(token):
    tick()
    if G['phase']!='turn' or G['turn']!=token: raise ValueError('지금은 자신의 차례가 아닙니다.')
    return G['players'][token]

def fire(token,data):
    p=require_turn(token); angle=max(5,min(175,float(data.get('angle',45)))); power=max(10,min(100,float(data.get('power',55))))
    if not math.isfinite(angle) or not math.isfinite(power): raise ValueError('잘못된 조준 값')
    heavy=data.get('weapon')=='heavy';
    if heavy and p['heavy']<=0: raise ValueError('강력탄을 모두 사용했습니다.')
    if heavy: p['heavy']-=1
    p.update(angle=angle,power=power); a=math.radians(angle); x=p['x']+math.cos(a)*23; y=terrain_y(p['x'])-22-math.sin(a)*23
    speed=power*5.3; vx=math.cos(a)*speed; vy=-math.sin(a)*speed; wind=G['wind']*4.1; path=[[round(x,1),round(y,1)]]; impact=None
    dt=.025
    for k in range(420):
        vx+=wind*dt; vy+=185*dt; x+=vx*dt; y+=vy*dt
        if k%4==0: path.append([round(x,1),round(y,1)])
        if x<0 or x>W or y>H+60: break
        direct=False
        if k>5:
            for i,q in G['players'].items():
                if q['hp']>0 and (i!=token or k>18) and math.hypot(q['x']-x,terrain_y(q['x'])-14-y)<16: direct=True; break
        if direct or (y>=terrain_y(x) and y>=0):
            impact=[round(x,1),round(min(y,terrain_y(x)),1)]; path.append(impact); break
    else: impact=None
    if not impact: path.append([round(x,1),round(y,1)])
    duration=max(.7,min(3.6,len(path)*.062)); t=now(); G.update(phase='projectile',deadline=t+duration+.55,shot={'id':G['turn_no'],'path':path,'start':t,'duration':duration,'impact':impact,'heavy':heavy},pending={'impact':impact,'shooter':token,'radius':80 if heavy else 60,'damage':78 if heavy else 57,'crater':66 if heavy else 43}); log(p['name']+(' 강력탄 발사!' if heavy else ' 포탄 발사!')); bump()

def state(token):
    tick(); players=[]
    for i,p in G['players'].items():
        players.append({k:v for k,v in p.items() if k!='seen'}|{'id':p['id'],'online':now()-p['seen']<9,'you':i==token})
    if token != HOST and token not in G['players']:
        return {'phase':'lobby','turn_no':0,'deadline':0,'wind':0,'terrain':[],'map':'island','mode':'team','seconds':20,'shot':None,'winner':None,'log':[],'rev':0,'players':[],'turn':None,'server_time':now(),'host':False,'self':None,'max_players':MAX_PLAYERS}
    return {k:G[k] for k in ['phase','turn_no','deadline','wind','terrain','map','mode','seconds','shot','winner','log','rev']}|{'players':players,'turn':G['players'].get(G['turn'],{}).get('id'),'server_time':now(),'host':token==HOST,'self':G['players'].get(token,{}).get('id'),'max_players':MAX_PLAYERS}

def handle(action,d):
    token=d.get('token',''); tick()
    if action=='teacher':
        if not secrets.compare_digest(str(d.get('password','')).encode(),TEACHER_PASSWORD.encode()): raise ValueError('교사 비밀번호가 올바르지 않습니다.')
        return {'token':HOST}
    if action=='join':
        if not secrets.compare_digest(str(d.get('code','')).encode(),CLASS_CODE.encode()): raise ValueError('참가 코드가 올바르지 않습니다.')
        if G['phase']!='lobby': raise ValueError('전투가 진행 중입니다. 다음 판에 참여하세요.')
        if len(G['players'])>=MAX_PLAYERS: raise ValueError('방이 가득 찼습니다.')
        name=' '.join(str(d.get('name','')).split())[:12]
        if not name: raise ValueError('닉네임을 입력하세요.')
        if any(p['name']==name for p in G['players'].values()): raise ValueError('이미 사용 중인 닉네임입니다.')
        token=secrets.token_urlsafe(20); G['players'][token]={'id':secrets.token_hex(5),'name':name,'seen':now(),'hp':100,'x':0,'team':len(G['players'])%2,'color':COLORS[len(G['players'])%2],'angle':45,'power':55,'move':75,'heavy':2,'score':0}; bump(); return {'token':token}
    if action in ('start','reset','skip','kick'):
        if token!=HOST: raise ValueError('교사 권한이 필요합니다.')
        if action=='start':
            if G['phase'] not in ('lobby','over'): raise ValueError('전투 진행 중입니다.')
            start(d)
        elif action=='reset': reset()
        elif action=='skip':
            if G['phase']=='turn': next_turn()
        elif action=='kick':
            if G['phase']!='lobby': raise ValueError('대기실에서만 내보낼 수 있습니다.')
            for i,p in list(G['players'].items()):
                if p['id']==d.get('id'): del G['players'][i]; bump(); break
        return {'ok':True}
    if token not in G['players']: raise ValueError('다시 접속해 주세요.')
    G['players'][token]['seen']=now()
    if action=='fire': fire(token,d)
    elif action=='move':
        p=require_turn(token); delta=max(-15,min(15,float(d.get('dx',0))));
        if not math.isfinite(delta): raise ValueError('잘못된 이동 값')
        if abs(delta)>p['move']: delta=math.copysign(p['move'],delta)
        x=max(20,min(W-20,p['x']+delta));
        if any(q is not p and q['hp']>0 and abs(q['x']-x)<28 for q in G['players'].values()): raise ValueError('다른 탱크가 막고 있습니다.')
        p['move']=round(p['move']-abs(x-p['x']),1); p['x']=round(x,1); bump()
    elif action=='pass': require_turn(token); log(G['players'][token]['name']+' 턴 넘김'); next_turn()
    else: raise ValueError('알 수 없는 요청')
    return {'ok':True}

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def reply(self,obj,status=200):
        b=json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode(); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u=urlparse(self.path)
        try:
            if u.path=='/api/state':
                t=self.headers.get('X-Game-Token','')
                with LOCK:
                    if t in G['players']: G['players'][t]['seen']=now()
                    s=state(t)
                self.reply(s)
            elif u.path in ('/','/index.html'):
                b=(ROOT/'index.html').read_bytes(); self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
            else: self.send_error(404)
        except (BrokenPipeError,ConnectionResetError): pass
    def do_POST(self):
        try:
            n=int(self.headers.get('Content-Length',0));
            if n<0 or n>12000: return self.reply({'error':'요청이 너무 큽니다.'},400)
            d=json.loads(self.rfile.read(n)); action=urlparse(self.path).path.removeprefix('/api/')
            with LOCK: ans=handle(action,d)
            self.reply(ans)
        except (ValueError,TypeError,KeyError,AttributeError) as e: self.reply({'error':str(e)},400)
        except (BrokenPipeError,ConnectionResetError): pass

def ips():
    result=set()
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('192.0.2.1',80)); result.add(s.getsockname()[0]); s.close()
    except OSError: pass
    try: result.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError: pass
    return sorted(x for x in result if not x.startswith('127.'))

def main():
    srv=Server(('0.0.0.0',PORT),Handler)
    print(f'SKY SIEGE listening on port {PORT}',flush=True)
    def ticker():
        while True:
            with LOCK: tick()
            time.sleep(.15)
    threading.Thread(target=ticker,daemon=True).start()
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
    finally: srv.server_close()
if __name__=='__main__': main()

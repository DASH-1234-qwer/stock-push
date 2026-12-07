#!/usr/bin/env python3
"""daily_push.py — GitHub Actions 云端盘中推送(自包含, 直连东财JSON接口)

修复要点:
1. 模式判断统一在本脚本，用北京时间判断，不再依赖 shell 拼接；
2. schedule 触发时强制交易时段保护，收盘/周末不推送，避免迟到的空白消息；
3. 推送内容统一用纯文本，不用 Markdown 表格，避免微信端渲染成空白；
4. 数据为空时不推送，避免无内容消息。
"""
import os, sys, json, time, datetime, urllib.request, urllib.parse
from zoneinfo import ZoneInfo

BJ = ZoneInfo('Asia/Shanghai')
MODE = ''
EVENT = 'workflow_dispatch'
TOKEN = os.environ.get('PUSHPLUS_TOKEN','')
PUSH_API='https://www.pushplus.plus/send'
EM_API='https://push2.eastmoney.com/api/qt/clist/get'

def now_bj():
    return datetime.datetime.now(BJ)

def parse_args():
    global MODE, EVENT
    args=sys.argv[1:]
    i=0
    while i<len(args):
        if args[i]=='--event' and i+1<len(args): EVENT=args[i+1]; i+=2
        elif args[i]=='--mode' and i+1<len(args): MODE=args[i+1].strip().lower(); i+=2
        else: i+=1

def trading_ok(dt):
    """schedule 触发只允许 A 股交易时段；手动触发不限制，方便测试。"""
    if EVENT=='workflow_dispatch':
        return True,'手动触发'
    if dt.weekday()>=5:
        return False,f'周末({dt.strftime("%A")})不推送'
    hm=dt.strftime('%H:%M')
    if '09:25'<=hm<='11:40':
        return True,'上午盘中'
    if '13:00'<=hm<='15:10':
        return True,'下午盘中'
    return False,f'非交易时段({hm}北京时间)不推送'

def get(url,timeout=20):
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))

def fmt(v,dec=1,sign=False):
    try:
        x=float(v); return ('+' if sign and x>=0 else '')+f'{x:.{dec}f}'
    except: return str(v)

def num(v):
    try: return float(v)
    except: return 0.0

def realtime():
    """东财全市场实时行情 f12代码 f14名称 f2最新价 f3涨幅 f8换手 f10量比"""
    params={'pn':1,'pz':6000,'po':1,'np':1,'fltt':2,'invt':2,
            'fid':'f3','fs':'m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23',
            'fields':'f12,f14,f2,f3,f8,f10,f15,f16'}
    url=EM_API+'?'+urllib.parse.urlencode(params)
    d=get(url)
    diff=(d.get('data') or {}).get('diff') or []
    rows=[]
    for it in diff:
        rows.append({'c':str(it.get('f12') or ''),'n':str(it.get('f14') or ''),
                     'pct':it.get('f3'),'turn':it.get('f8'),'qvr':it.get('f10')})
    if len(rows)<100:
        raise RuntimeError(f'实时行情数据异常: 仅{len(rows)}条')
    return rows

def am_content():
    rows=realtime()
    hits=[r for r in rows if r['c'].startswith(('60','00'))
          and 6<=num(r['pct'])<=9.9 and 3<=num(r['turn'])<=25 and num(r['qvr'])>=1.5]
    hits.sort(key=lambda x:-num(x['qvr']))
    hits=hits[:8]
    dt=now_bj()
    L=[f'【上午抓涨停 {dt.strftime("%H:%M")}】','']
    if not hits:
        L.append('当前无符合“冲板途中+换手充分”的标的。')
    else:
        L.append('冲板换手板(可挂单):')
        for i,h in enumerate(hits,1):
            bp='现价挂单' if (10-num(h['pct']))>1.5 else '涨停排队'
            L.append(f"{i}. {h['n']} {h['c']} | 涨{fmt(h['pct'])}% 换手{fmt(h['turn'])}% 量比{fmt(h['qvr'])} | {bp}")
    L+=['','纪律: 竞价高开<1%放弃; 涨停+换手5-20%才真强势; 一字封死不追; 门控RED/AMBER日不追。']
    return '\n'.join(L)

def pm_content():
    """趋势: 东财历史K线算均线多头排列。"""
    rows=realtime()
    pool=[r for r in rows if r['c'].startswith(('60','00')) and 1<=num(r['pct'])<=8][:60]
    results=[]
    hist_api='https://push2his.eastmoney.com/api/qt/stock/kline/get'
    for r in pool:
        code=r['c']; market='1' if code.startswith('6') else '0'
        params={'secid':f'{market}.{code}','klt':101,'fqt':1,
                'beg':0,'end':20500101,'lmt':30,
                'fields1':'f1','fields2':'f51,f52,f53,f54,f55,f56'}
        try:
            d=get(hist_api+'?'+urllib.parse.urlencode(params),timeout=10)
            kl=(d.get('data') or {}).get('klines') or []
            if len(kl)<25: continue
            closes=[float(x.split(',')[2]) for x in kl[-25:]]
            ma5=sum(closes[-5:])/5; ma10=sum(closes[-10:])/10; ma20=sum(closes[-20:])/20
            if ma5>ma10>ma20 and closes[-1]>=ma5:
                results.append({'c':code,'n':r['n'],'pct':num(r['pct']),
                                'gap':(ma5/ma20-1)*100})
        except Exception:
            continue
    results.sort(key=lambda x:-x['gap'])
    results=results[:8]
    dt=now_bj()
    L=[f'【下午抓趋势 {dt.strftime("%H:%M")}】','']
    if not results:
        L.append('当前无符合“均线多头排列+站上MA5”的标的。')
    else:
        L.append('均线多头+资金持续:')
        for i,x in enumerate(results,1):
            L.append(f"{i}. {x['n']} {x['c']} | 涨{fmt(x['pct'])}% MA发散{fmt(x['gap'])}%")
        L.append('')
        L.append('首选: '+', '.join(f"{x['n']}({x['c']})" for x in results[:3]))
    L+=['','纪律: 趋势票沿MA5持有; 跌破MA5止损; 冲高+3%兑现; 不过夜。']
    return '\n'.join(L)

def push(title,content):
    if not TOKEN:
        raise RuntimeError('未配置 PUSHPLUS_TOKEN')
    if not content or not content.strip():
        raise RuntimeError('推送内容为空，拒绝发送')
    payload=json.dumps({'token':TOKEN,'title':title,'content':content,
                        'template':'txt'}).encode('utf-8')
    req=urllib.request.Request(PUSH_API,data=payload,
        headers={'Content-Type':'application/json'},method='POST')
    last=''
    for i in range(3):
        try:
            with urllib.request.urlopen(req,timeout=20) as r:
                res=json.loads(r.read().decode())
            if res.get('code')==200:
                print('✅ 推送成功')
                return True
            raise RuntimeError(f"PushPlus失败: {res.get('msg')}")
        except Exception as e:
            last=str(e); time.sleep(1*(i+1))
    raise RuntimeError(f'推送异常: {last}')

def main():
    parse_args()
    dt=now_bj()
    # schedule 时由北京时间决定模式；手动触发用输入模式或默认 am
    if EVENT=='workflow_dispatch' and MODE in ('am','pm'):
        mode=MODE
    else:
        mode='am' if dt.hour<12 else 'pm'
    ok,why=trading_ok(dt)
    print(f"北京时间 {dt.strftime('%Y-%m-%d %H:%M:%S')} | event={EVENT} | mode={mode} | {why}")
    if not ok:
        print('🛑 已跳过推送')
        return 0
    content=am_content() if mode=='am' else pm_content()
    print(content)
    push(f"{'上午抓涨停' if mode=='am' else '下午抓趋势'} {dt.strftime('%H:%M')}",content)
    return 0

if __name__=='__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print(f'❌ {e}')
        sys.exit(1)

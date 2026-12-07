#!/usr/bin/env python3
"""daily_push.py — GitHub Actions 云端盘中推送(自包含, 直连东财JSON接口)
模式: am(上午抓涨停) / pm(下午抓趋势)
推送: PushPlus, token 从环境变量 PUSHPLUS_TOKEN 读取(GitHub Secrets 注入)
依赖: requests (轻量, 比 akshare 稳)
"""
import os, sys, json, time, datetime, urllib.request, urllib.parse

MODE = sys.argv[1] if len(sys.argv)>1 else 'am'
TOKEN = os.environ.get('PUSHPLUS_TOKEN','')
PUSH_API='https://www.pushplus.plus/send'
EM_API='https://push2.eastmoney.com/api/qt/clist/get'

def get(url,timeout=20):
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))

def fmt(v,dec=1,sign=False):
    try:
        x=float(v); return ('+' if sign and x>=0 else '')+f'{x:.{dec}f}'
    except: return str(v)

def realtime():
    """东财全市场实时行情 f12代码 f14名称 f2最新价 f3涨幅 f8换手 f10量比 f15最高"""
    params={'pn':1,'pz':6000,'po':1,'np':1,'fltt':2,'invt':2,
            'fid':'f3','fs':'m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23',
            'fields':'f12,f14,f2,f3,f8,f10,f15,f16'}
    url=EM_API+'?'+urllib.parse.urlencode(params)
    d=get(url)
    rows=[]
    for it in (d.get('data') or {}).get('diff',[]):
        rows.append({'c':it.get('f12'),'n':it.get('f14'),'price':it.get('f2'),
                     'pct':it.get('f3'),'turn':it.get('f8'),'qvr':it.get('f10'),
                     'high':it.get('f15'),'low':it.get('f16')})
    return rows

def num(v):
    try: return float(v)
    except: return 0.0

def am_content():
    rows=realtime()
    hits=[r for r in rows if r['c'] and str(r['c']).startswith(('60','00'))
          and 6<=num(r['pct'])<=9.9 and 3<=num(r['turn'])<=25 and num(r['qvr'])>=1.5]
    hits.sort(key=lambda x:-num(x['qvr']))
    hits=hits[:8]
    L=['### 🔥 上午抓涨停 · 冲板换手板','']
    if not hits: L.append('当前无符合"冲板途中+换手充分"的标的。')
    else:
        L+=['|代码|名称|涨幅|换手|量比|','|---|---|---|---|---|']
        for h in hits:
            L.append(f"|{h['c']}|{h['n']}|+{fmt(h['pct'])}%|{fmt(h['turn'])}%|{fmt(h['qvr'])}|")
    L+=['','纪律：竞价高开<1%放弃 · 涨停+换手5-20%才是真强势 · 一字封死不追 · 门控RED/AMBER日不追']
    return '\n'.join(L),'上午抓涨停'

def pm_content():
    """趋势: 东财历史K线算均线多头排列。取涨幅温和的主板票, 批量算MA"""
    rows=realtime()
    pool=[r for r in rows if r['c'] and str(r['c']).startswith(('60','00'))
          and 1<=num(r['pct'])<=8]
    pool=pool[:60]  # 控制请求量
    results=[]
    hist_api='https://push2his.eastmoney.com/api/qt/stock/kline/get'
    for r in pool:
        code=r['c']
        market='1' if code.startswith('6') else '0'
        params={'secid':f'{market}.{code}','klt':101,'fqt':1,
                'beg':0,'end':20500101,'lmt':30,'fields1':'f1','fields2':'f51,f52,f53,f54,f55,f56'}
        try:
            d=get(hist_api+'?'+urllib.parse.urlencode(params),timeout=10)
            kl=(d.get('data') or {}).get('klines',[])
            if len(kl)<25: continue
            closes=[float(x.split(',')[2]) for x in kl[-25:]]
            ma5=sum(closes[-5:])/5; ma10=sum(closes[-10:])/10; ma20=sum(closes[-20:])/20
            price=closes[-1]
            if ma5>ma10>ma20 and price>=ma5:
                results.append({'c':code,'n':r['n'],'pct':num(r['pct']),'gap':(ma5/ma20-1)*100})
        except Exception:
            continue
    results.sort(key=lambda x:-x['gap'])
    results=results[:8]
    L=['### 📈 下午抓趋势 · 均线多头','']
    if not results: L.append('当前无符合"均线多头排列+站上MA5"的标的。')
    else:
        L+=['|代码|名称|涨幅|MA发散|','|---|---|---|---|']
        for x in results:
            L.append(f"|{x['c']}|{x['n']}|+{fmt(x['pct'])}%|{fmt(x['gap'])}%|")
        L+=['','首选：'+'、'.join(f"{x['n']}({x['c']})" for x in results[:3])]
    L+=['','纪律：趋势票沿MA5持有 · 跌破MA5止损 · 冲高+3%兑现 · 不过夜']
    return '\n'.join(L),'下午抓趋势'

def push(title,content):
    if not TOKEN: print('❌ 未配置 PUSHPLUS_TOKEN'); return False
    payload=json.dumps({'token':TOKEN,'title':title,'content':content,'template':'markdown'}).encode()
    req=urllib.request.Request(PUSH_API,data=payload,headers={'Content-Type':'application/json'},method='POST')
    for i in range(3):
        try:
            with urllib.request.urlopen(req,timeout=20) as r:
                res=json.loads(r.read().decode())
            if res.get('code')==200: print('✅ 推送成功'); return True
            print('❌ 推送失败:',res.get('msg')); return False
        except Exception as e:
            time.sleep(1*(i+1))
    print('❌ 推送异常'); return False

def main():
    content,tag=(pm_content() if MODE=='pm' else am_content())
    title=f"{tag} {datetime.datetime.now().strftime('%H:%M')}"
    push(title,content)

if __name__=='__main__': main()

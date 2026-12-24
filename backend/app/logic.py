import json, math, time
from typing import Any

def ema(values, period):
    if not values: return []
    alpha=2/(period+1); out=[float(values[0])]
    for x in values[1:]: out.append(float(x)*alpha+out[-1]*(1-alpha))
    return out

def rsi(values, period=14):
    if len(values)<period+1: return 50.0
    changes=[values[i]-values[i-1] for i in range(1,len(values))]
    gains=[max(x,0) for x in changes[-period:]]; losses=[max(-x,0) for x in changes[-period:]]
    avg_g=sum(gains)/period; avg_l=sum(losses)/period
    if avg_l==0: return 100.0
    rs=avg_g/avg_l
    return 100-(100/(1+rs))

def line_price(line: dict, timestamp: int) -> float:
    t1,t2=int(line['t1']),int(line['t2']); p1,p2=float(line['p1']),float(line['p2'])
    if t1==t2: return p2
    return p1+(p2-p1)*(timestamp-t1)/(t2-t1)

def crossed(prev_close, close, prev_line, current_line, direction, buffer_pct=0):
    b=float(buffer_pct)/100
    if direction=='below': return prev_close >= prev_line*(1-b) and close < current_line*(1-b)
    return prev_close <= prev_line*(1+b) and close > current_line*(1+b)

def strategy_signal(candles: list[dict], config: dict) -> tuple[str|None,str]:
    if len(candles)<22: return None,'Need at least 22 candles for EMA/RSI checks.'
    closes=[float(c['close']) for c in candles]
    fast=ema(closes,int(config.get('ema_fast',9))); slow=ema(closes,int(config.get('ema_slow',21)))
    r=rsi(closes,int(config.get('rsi_period',14)))
    volume_ok=float(candles[-1]['volume'])>float(candles[-2]['volume'])
    buy=fast[-2]<=slow[-2] and fast[-1]>slow[-1] and r>float(config.get('rsi_buy',55)) and volume_ok
    sell=fast[-2]>=slow[-2] and fast[-1]<slow[-1] and r<float(config.get('rsi_sell',45)) and volume_ok
    if buy: return 'BUY',f'EMA{config.get("ema_fast",9)} crossed above EMA{config.get("ema_slow",21)}; RSI={r:.1f}; volume confirmed.'
    if sell: return 'SELL',f'EMA crossover down; RSI={r:.1f}; volume confirmed.'
    return None,f'No strategy signal. RSI={r:.1f}; volume confirmation={volume_ok}.'

def ai_review(action: str, candles: list[dict], confirmation: str='none') -> tuple[str,str]:
    # Safe deterministic baseline. Replace with a separately evaluated model adapter if desired.
    if len(candles)<3: return 'WAIT','Insufficient candles for independent context review.'
    last=candles[-1]; prev=candles[-2]
    body=abs(float(last['close'])-float(last['open']))
    spread=max(float(last['high'])-float(last['low']),1e-9)
    body_ratio=body/spread
    if confirmation=='volume' and float(last['volume'])<=float(prev['volume']):
        return 'WAIT','Volume confirmation failed.'
    if body_ratio<0.15: return 'WAIT','Latest candle has a small real body; possible indecision.'
    return 'PASS',f'Basic context check passed; candle body is {body_ratio:.0%} of its range. This is not a predictive guarantee.'

def risk_check(price: float, quantity: int, stop_pct: float, cash: float, max_risk_pct: float, daily_loss_pct: float, daily_pnl: float):
    if price<=0 or quantity<=0: return False,'Price and quantity must be positive.'
    risk=price*quantity*stop_pct/100
    if risk>cash*max_risk_pct/100: return False,f'Estimated trade risk {risk:.2f} exceeds configured per-trade limit.'
    if daily_pnl <= -cash*daily_loss_pct/100: return False,'Daily loss limit reached; new entries blocked.'
    if price*quantity>cash: return False,'Insufficient simulated cash for this paper order.'
    return True,f'Risk accepted. Estimated stop risk: {risk:.2f}.'

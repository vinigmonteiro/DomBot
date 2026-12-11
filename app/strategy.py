from statistics import mean
from .config import settings


def _atr(candles, period=14):
    trs = []
    for i in range(1, len(candles)):
        cur, prev = candles[i], candles[i - 1]
        trs.append(max(cur['high'] - cur['low'], abs(cur['high'] - prev['close']), abs(cur['low'] - prev['close'])))
    return mean(trs[-period:]) if trs else 0.0


def _rsi(closes, period=14):
    if len(closes) <= period:
        return None
    changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(x, 0) for x in changes[-period:]]
    losses = [max(-x, 0) for x in changes[-period:]]
    avg_gain, avg_loss = mean(gains), mean(losses)
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def evaluate(symbol, candles, equity_usd, available_notional_usd, *, stop_atr_multiple=None, target_rr=None):
    """Retorna sinal (se houver) e diagnóstico das condições, sem alterar filtros."""
    diag = {'symbol': symbol, 'signal': None, 'reasons': [], 'warnings': []}
    if symbol != 'xHYPE':
        diag['reasons'].append('Ativo fora da lista permitida.')
        return None, diag
    data = candles[:-1]  # candle em formação excluído
    if len(data) < 50:
        diag['reasons'].append(f'Histórico insuficiente: {len(data)}/50 candles fechadas.')
        return None, diag

    last = data[-1]
    closes = [c['close'] for c in data]
    sma20, sma50 = mean(closes[-20:]), mean(closes[-50:])
    atr = _atr(data)
    rsi = _rsi(closes)
    recent = data[-21:-1]
    recent_high = max(c['high'] for c in recent)
    avg_vol = mean(c['volume'] for c in recent)
    vol_ratio = (last['volume'] / avg_vol) if avg_vol > 0 else None
    uptrend = sma20 > sma50
    price_above_sma20 = last['close'] > sma20
    breakout_price = last['close'] > recent_high
    # Rompimento exige volume válido e >= 1,15x a média.
    # Média ausente/zero não deve liberar o gatilho por falta de dados.
    volume_ok = avg_vol > 0 and last['volume'] >= avg_vol * 1.15
    pullback_touch = last['low'] <= sma20
    pullback_reclaim = last['close'] > sma20 and last['close'] > last['open']
    breakout_gap_pct = ((recent_high / last['close']) - 1) * 100 if last['close'] else 0
    sma_gap_pct = ((sma20 / sma50) - 1) * 100 if sma50 else 0
    atr_pct = (atr / last['close']) * 100 if last['close'] else 0

    diag.update({
        'price': last['close'], 'sma20': sma20, 'sma50': sma50,
        'trend': 'ALTA' if last['close'] > sma20 > sma50 else ('BAIXA' if last['close'] < sma20 < sma50 else 'LATERAL/MISTA'),
        'rsi': rsi, 'atr': atr, 'atr_pct': atr_pct,
        'volume_ratio': vol_ratio, 'sma_gap_pct': sma_gap_pct,
        'breakout_gap_pct': breakout_gap_pct,
        'checks': {
            'tendência SMA20>SMA50': uptrend,
            'preço acima SMA20': price_above_sma20,
            'rompimento máxima 20 candles': breakout_price,
            'volume >= 1,15x média': volume_ok,
            'pullback tocou SMA20': pullback_touch,
            'pullback fechou comprador acima SMA20': pullback_reclaim,
        }
    })

    signal_kind = None
    reason = ''
    if breakout_price and price_above_sma20 and uptrend and volume_ok:
        signal_kind, reason = 'BREAKOUT', 'Rompimento, tendência positiva e volume confirmado.'
    elif uptrend and pullback_touch and pullback_reclaim:
        signal_kind, reason = 'PULLBACK', 'Reteste da SMA20 com fechamento comprador.'

    if not uptrend:
        diag['reasons'].append('Tendência não confirmada: SMA20 não está acima da SMA50.')
    if not breakout_price:
        diag['reasons'].append(f'Rompimento não confirmado; faltam {max(0, breakout_gap_pct):.3f}% até a máxima recente.' if last['close'] <= recent_high else 'Sem rompimento válido.')
    if breakout_price and not volume_ok:
        diag['reasons'].append(f'Volume abaixo do filtro: {vol_ratio:.2f}x a média; exigido 1.15x.' if vol_ratio is not None else 'Volume médio indisponível; rompimento não pode ser confirmado.')
    if last['volume'] <= 0:
        diag['warnings'].append('Volume do último candle fechado veio zerado; conferir a fonte de OHLCV antes de confiar na confirmação de rompimento.')
    elif avg_vol <= 0:
        diag['warnings'].append('Média de volume indisponível/zerada; confirmação de rompimento desabilitada por segurança.')
    if uptrend and not (pullback_touch and pullback_reclaim):
        diag['reasons'].append('Pullback não confirmado: precisa tocar SMA20 e fechar comprador acima dela.')

    if uptrend and (breakout_gap_pct <= 0.50 or (pullback_touch and not pullback_reclaim)):
        diag['warnings'].append('Há configuração próxima de um gatilho; filtros podem estar seletivos, mas ainda não há confirmação.')
    if rsi is not None and rsi >= 70:
        diag['warnings'].append('RSI elevado (>=70): possível sobre-extensão; evitar afrouxar filtros sem teste.')
    elif rsi is not None and rsi <= 30:
        diag['warnings'].append('RSI baixo (<=30): pressão vendedora; estratégia atual é somente compradora.')
    if not signal_kind:
        return None, diag

    if equity_usd <= 0 or available_notional_usd <= 0:
        diag['reasons'].append('Sem patrimônio xHYPE disponível para dimensionar posição.')
        return None, diag
    if atr <= 0:
        diag['reasons'].append('ATR inválido.')
        return None, diag
    entry = last['close']
    stop_multiple = settings.stop_atr_multiple if stop_atr_multiple is None else float(stop_atr_multiple)
    stop_distance = stop_multiple * atr
    if stop_distance >= entry:
        diag['reasons'].append('Stop calculado maior ou igual ao preço de entrada.')
        return None, diag
    risk_budget = equity_usd * settings.risk_pct
    quantity = min(risk_budget / stop_distance, available_notional_usd / entry)
    notional, actual_risk = quantity * entry, quantity * stop_distance
    rr = (max(settings.min_rr, min(settings.max_rr, 2.75)) if target_rr is None else float(target_rr))
    target = entry + rr * stop_distance
    if quantity <= 0 or notional <= 0 or actual_risk > risk_budget + 0.01:
        diag['reasons'].append('Dimensionamento da posição inválido.')
        return None, diag

    signal = {'side': 'BUY', 'symbol': symbol, 'kind': signal_kind, 'entry': entry, 'stop': entry-stop_distance,
              'target': target, 'quantity': quantity, 'notional': notional, 'risk': actual_risk,
              'rr': rr, 'reason': reason, 'candle_time': last['time']}
    diag['signal'] = signal_kind
    return signal, diag


def analyze(symbol, candles, equity_usd, available_notional_usd):
    """Compatibilidade: retorna apenas o sinal; use evaluate para diagnóstico."""
    signal, _ = evaluate(symbol, candles, equity_usd, available_notional_usd)
    return signal


def evaluate_sell(candles, *, stop_atr_multiple=None, target_rr=None):
    """Sinal de VENDA spot: reduz xHYPE em frações; nunca abre short."""
    data = candles[:-1]
    if len(data) < 50:
        return None, {'reasons': ['Histórico insuficiente para avaliar venda.'], 'checks': {}}
    last = data[-1]
    closes = [c['close'] for c in data]
    sma20, sma50 = mean(closes[-20:]), mean(closes[-50:])
    atr = _atr(data)
    recent = data[-21:-1]
    recent_low = min(c['low'] for c in recent)
    avg_vol = mean(c['volume'] for c in recent)
    vol_ratio = last['volume'] / avg_vol if avg_vol > 0 else None
    volume_ok = avg_vol > 0 and last['volume'] >= avg_vol * 1.15
    rsi = _rsi(closes)
    downtrend = sma20 < sma50
    breakdown = last['close'] < recent_low and volume_ok
    rejection = last['high'] >= sma20 and last['close'] < sma20 and last['close'] < last['open'] and downtrend
    signal_kind = 'BREAKDOWN' if downtrend and breakdown else ('REJEICAO_SMA20' if rejection else None)
    diag = {
        'trend': 'BAIXA' if downtrend and last['close'] < sma20 else ('ALTA' if last['close'] > sma20 > sma50 else 'LATERAL/MISTA'),
        'price': last['close'], 'sma20': sma20, 'sma50': sma50, 'atr': atr, 'rsi': rsi,
        'atr_pct': (atr / last['close'] * 100) if last['close'] else 0,
        'volume_ratio': vol_ratio, 'recent_low_20': recent_low, 'average_volume': avg_vol,
        'last_volume': last['volume'], 'last_open': last['open'], 'last_high': last['high'],
        'checks': {'SMA20<SMA50': downtrend, 'perda da mínima 20 candles + volume': breakdown,
                   'rejeição bearish na SMA20': rejection},
        'reasons': [], 'warnings': [],
    }
    if not signal_kind:
        if not downtrend: diag['reasons'].append('Venda aguardando tendência de baixa: SMA20 precisa ficar abaixo da SMA50.')
        if downtrend and not (breakdown or rejection): diag['reasons'].append('Sem rompimento vendedor confirmado ou rejeição bearish da SMA20.')
        if avg_vol <= 0: diag['warnings'].append('Volume médio indisponível; rompimento vendedor desabilitado.')
        return None, diag
    if atr <= 0 or last['close'] <= 0:
        diag['reasons'].append('ATR/preço inválido para dimensionar venda.')
        return None, diag
    stop_multiple = settings.stop_atr_multiple if stop_atr_multiple is None else float(stop_atr_multiple)
    stop_distance = stop_multiple * atr
    if stop_distance <= 0:
        return None, diag
    rr = (max(settings.min_rr, min(settings.max_rr, 2.75)) if target_rr is None else float(target_rr))
    entry = last['close']
    reason = ('Fechamento abaixo da mínima dos 20 candles anteriores, com SMA20 abaixo da SMA50 e volume >= 1,15x a média.'
              if signal_kind == 'BREAKDOWN' else
              'Candle tocou/rejeitou a SMA20, fechou abaixo dela e foi bearish, com SMA20 abaixo da SMA50.')
    signal = {'side': 'SELL', 'kind': signal_kind, 'entry': entry,
              'stop': entry + stop_distance, 'target': max(0.00000001, entry - rr * stop_distance),
              'quantity': 0.0, 'notional': 0.0, 'risk': 0.0, 'rr': rr,
              'candle_time': last['time'], 'reason': reason}
    diag['signal'] = signal_kind
    return signal, diag

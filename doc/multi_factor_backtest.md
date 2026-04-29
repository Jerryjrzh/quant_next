下面给出一种 **“波段‑指标‑组合”** 的回测思路，核心思想是：

1. **先用技术指标（MA、MACD、KDJ、RSI）在全局上找出可能的 **顶部 / 底部** 区间**（即一段时间内的 **高点 / 低点**）。  
2. 再用 **交叉、阈值、趋势过滤** 等二次确认，得到 **“可靠的顶部信号”** 与 **“可靠的底部信号”**。  
3. 把这些信号转化为 **“买入”**（在底部信号出现后）和 **“卖出”**（在顶部信号出现后） 的 **离散事件**，而不是每天都在判断。  
4. 按照事件的时间顺序 **逐笔成交**，计算每笔交易的盈亏、累计净值、最大回撤等绩效指标。

下面的代码实现了完整的 **从数据获取 → 指标计算 → 波段检测 → 交易生成 → 回测** 流程，并且提供了 **参数网格搜索** 的框架，方便你在不同的 MA / MACD / KDJ / RSI 组合下寻找最优方案。

> **⚠️** 代码仅作教学示例，实际使用时请自行加入  
> - **交易成本、滑点**（已提供最简模型）  
> - **止损 / 止盈**、**仓位管理**（示例中默认全仓）  
> - **滚动窗口 / 样本外验证**（防止过拟合）  

---

## 0️⃣ 环境准备

```bash
conda create -n swing_backtest python=3.11 -y
conda activate swing_backtest
pip install yfinance pandas pandas_ta tqdm numpy scipy matplotlib
```

> `pandas_ta` 已实现 MA、MACD、KDJ、RSI；`scipy.signal.find_peaks` 用来做 **波峰/波谷** 检测。

---

## 1️⃣ 数据获取 & 基础预处理

```python
import pandas as pd
import yfinance as yf

def get_daily(symbol: str,
              start: str = "2015-01-01",
              end: str   = "2025-12-31",
              adj: bool = True) -> pd.DataFrame:
    """
    下载日线行情，返回包含复权收盘价的 DataFrame。
    """
    df = yf.download(symbol, start=start, end=end, progress=False)
    if df.empty:
        raise ValueError(f"无法获取 {symbol} 的行情数据")
    df = df.rename(columns=lambda x: x.strip())
    if adj:
        factor = df["Adj Close"] / df["Close"]
        df["Open"]  = df["Open"]  * factor
        df["High"]  = df["High"]  * factor
        df["Low"]   = df["Low"]   * factor
        df["Close"] = df["Adj Close"]
    df = df[["Open","High","Low","Close","Volume"]]
    df["Return"] = df["Close"].pct_change()
    df = df.dropna()
    return df
```

---

## 2️⃣ 指标计算（一次性算完所有参数组合）

```python
import pandas_ta as ta

def calc_indicators(df: pd.DataFrame,
                    ma_list: list,
                    macd_cfg: tuple,
                    kdj_cfg: tuple,
                    rsi_list: list) -> pd.DataFrame:
    """
    为 df 添加所有技术指标列，列名统一为：
        MA_{period}
        MACD, MACD_sig, MACD_hist
        K, D, J
        RSI_{period}
    """
    # ---- MA ----
    for p in ma_list:
        df[f"MA_{p}"] = ta.sma(df["Close"], length=p)

    # ---- MACD ----
    fast, slow, signal = macd_cfg
    macd = ta.macd(df["Close"], fast=fast, slow=slow, signal=signal)
    df["MACD"]      = macd[f"MACD_{fast}_{slow}_{signal}"]
    df["MACD_sig"]  = macd[f"MACDs_{fast}_{slow}_{signal}"]
    df["MACD_hist"] = macd[f"MACDh_{fast}_{slow}_{signal}"]

    # ---- KDJ (Stochastic) ----
    k, d, smooth_k, smooth_d = kdj_cfg   # 这里把 KDJ 参数拆成 4 个
    stoch = ta.stoch(df["High"], df["Low"], df["Close"],
                     k=k, d=k, smooth_k=smooth_k, smooth_d=smooth_d)
    df["K"] = stoch["STOCHk_{}_{}_{}".format(k, smooth_k, smooth_d)]
    df["D"] = stoch["STOCHd_{}_{}_{}".format(k, smooth_d, smooth_d)]
    df["J"] = 3 * df["K"] - 2 * df["D"]

    # ---- RSI ----
    for p in rsi_list:
        df[f"RSI_{p}"] = ta.rsi(df["Close"], length=p)

    df = df.dropna()
    return df
```

> **为什么一次性算完？**  
> - 只需要一次遍历即可得到所有指标，后面做波段检测时不必重复计算。  
> - 方便后续 **网格搜索**：只要把不同的参数列表传进去，函数会自动生成对应列。

---

## 3️⃣ 波段（高点 / 低点）检测

### 3.1 思路概述

| 步骤 | 目的 | 关键实现 |
|------|------|----------|
| **① 先找出价格的局部极值** | 用 `scipy.signal.find_peaks` 在收盘价上找出 **波峰**（潜在顶部）和 **波谷**（潜在底部） | `distance` 参数控制最小间隔（防止噪声），`prominence` 控制显著性 |
| **② 用指标过滤** | 只保留 **“指标同时发出信号”** 的极值点，提升信号可靠性 | - **顶部过滤**：MACD 形成死叉、KDJ 金叉向下、RSI 超买（>70）<br>- **底部过滤**：MACD 金叉、KDJ 金叉向上、RSI 超卖（<30） |
| **③ 合并相邻的同类信号** | 防止同一波段产生多次买/卖信号（只保留最近一次） | 通过 `last_signal_date` 记录上一次成交日期，若两次信号间隔 < `min_gap_days` 则舍弃后者 |
| **④ 生成交易事件** | 把 **底部 → 买入**、**顶部 → 卖出** 形成 **(date, price, direction)** 列表 | 方向 `1` 为买入，`-1` 为卖出，价格取信号当天收盘价或次日开盘价（可自行修改） |

### 3.2 代码实现

```python
import numpy as np
from scipy.signal import find_peaks
from datetime import timedelta

def detect_swings(df: pd.DataFrame,
                  top_prominence: float = 0.03,
                  bot_prominence: float = 0.03,
                  min_distance: int = 15,
                  min_gap_days: int = 5,
                  macd_cfg: tuple = (8,21,6),
                  kdj_cfg: tuple = (21,3,3),
                  rsi_low: float = 30,
                  rsi_high: float = 70) -> pd.DataFrame:
    """
    返回一个 DataFrame，列为：
        ['date','price','signal']   signal=1（买入） / -1（卖出）
    """
    price = df["Close"].values
    dates = df.index

    # ---------- 1. 找出原始波峰/波谷 ----------
    # 这里使用相对高度（prominence）过滤掉小波动
    peaks, _ = find_peaks(price, distance=min_distance, prominence=price.max()*top_prominence)
    troughs, _ = find_peaks(-price, distance=min_distance, prominence=price.max()*bot_prominence)

    # ---------- 2. 用指标二次过滤 ----------
    # 取出需要的指标列
    macd = df["MACD"]; macd_sig = df["MACD_sig"]
    k = df["K"]; d = df["D"]
    rsi = df["RSI_6"]   # 这里默认使用最短的 RSI 进行过滤

    # 顶部信号：MACD 死叉、KDJ 金叉向下、RSI 超买
    top_idx = []
    for i in peaks:
        # MACD 死叉：MACD 从上向下穿过 signal
        if macd.iloc[i] < macd_sig.iloc[i] and macd.iloc[i-1] > macd_sig.iloc[i-1]:
            # KDJ 金叉向下：K > D 且 K > 80（超买）且随后出现 K < D
            if k.iloc[i] > d.iloc[i] and k.iloc[i] > 80:
                # RSI 超买
                if rsi.iloc[i] > rsi_high:
                    top_idx.append(i)

    # 底部信号：MACD 金叉、KDJ 金叉向上、RSI 超卖
    bot_idx = []
    for i in troughs:
        if macd.iloc[i] > macd_sig.iloc[i] and macd.iloc[i-1] < macd_sig.iloc[i-1]:
            if k.iloc[i] < d.iloc[i] and k.iloc[i] < 20:
                if rsi.iloc[i] < rsi_low:
                    bot_idx.append(i)

    # ---------- 3. 合并成时间顺序的买卖事件 ----------
    events = []
    last_signal_date = None

    # 先把所有信号放进同一个列表，按日期排序
    for i in bot_idx:
        events.append((dates[i], df["Close"].iloc[i], 1))   # 买入
    for i in top_idx:
        events.append((dates[i], df["Close"].iloc[i], -1))  # 卖出
    events.sort(key=lambda x: x[0])   # 按时间升序

    # 过滤掉间隔太短的重复信号（同方向连续出现时只保留第一次）
    filtered = []
    for dt, price, sig in events:
        if last_signal_date is None:
            filtered.append((dt, price, sig))
            last_signal_date = dt
        else:
            if (dt - last_signal_date).days >= min_gap_days:
                filtered.append((dt, price, sig))
                last_signal_date = dt
            else:
                # 同方向信号太近，直接舍弃
                continue

    # 转成 DataFrame
    sig_df = pd.DataFrame(filtered, columns=["date","price","signal"])
    sig_df = sig_df.set_index("date")
    return sig_df
```

> **参数解释**  
> - `top_prominence / bot_prominence`：控制波峰/波谷的显著性（相对价格的百分比），防止把细碎波动误判为信号。  
> - `min_distance`：相邻波峰/波谷之间的最小天数（默认 15 天），对应常见的 **中短线波段**。  
> - `min_gap_days`：两笔交易之间的最小间隔，防止同一波段产生多次买卖。  
> - `macd_cfg / kdj_cfg / rsi_low / rsi_high`：指标过滤阈值，可随意调节。

---

## 4️⃣ 交易生成 & 回测引擎（基于离散事件）

```python
def backtest_events(df_price: pd.DataFrame,
                    signals: pd.DataFrame,
                    initial_cash: float = 100_000,
                    commission: float = 0.0005,
                    slippage: float = 0.0005) -> dict:
    """
    只依据 `signals`（买卖事件）进行回测。
    - `signals` 必须已经是时间顺序的 DataFrame，列: ['price','signal']，signal=1买入，-1卖出
    - 采用 **全仓**（买入时用全部现金买入，卖出时全部平仓）模型
    返回 dict 包含 equity_curve、trades、performance
    """
    cash = initial_cash
    position = 0          # 持仓股数（正数多头，负数空头）
    equity_curve = []   # 每日净值
    dates = []
    trades = []

    # 为了能够在非交易日也能得到净值曲线，先生成完整的日期序列
    all_days = df_price.loc[signals.index.min():signals.index.max()].index

    # 逐日遍历
    for cur_date in all_days:
        price = df_price.loc[cur_date, "Close"]
        # ---- 检查是否有信号 ----
        if cur_date in signals.index:
            sig = signals.loc[cur_date, "signal"]
            # 计算实际成交价（加上滑点）
            exec_price = price * (1 + slippage) if sig == 1 else price * (1 - slippage)
            # 计算需要买/卖的股数
            target_qty = int(cash // exec_price) if sig == 1 else -int(cash // exec_price)
            trade_qty = target_qty - position
            if trade_qty != 0:
                trade_cost = abs(trade_qty) * exec_price
                commission_fee = trade_cost * commission
                cash -= trade_qty * exec_price + commission_fee
                position = target_qty
                trades.append({
                    "date": cur_date,
                    "qty": trade_qty,
                    "price": exec_price,
                    "commission": commission_fee,
                    "cash_after": cash,
                    "position": position
                })
        # ---- 当日持仓市值 + 现金 ----
        market_val = position * price
        total_equity = cash + market_val
        equity_curve.append(total_equity)
        dates.append(cur_date)

    equity_series = pd.Series(equity_curve, index=dates)

    # ----------------- 绩效指标 -----------------
    total_ret = equity_series.iloc[-1] / initial_cash - 1
    days = (equity_series.index[-1] - equity_series.index[0]).days
    annual_ret = (1 + total_ret) ** (365 / days) - 1

    # 最大回撤
    roll_max = equity_series.cummax()
    drawdown = (equity_series - roll_max) / roll_max
    max_dd = drawdown.min()

    # 夏普比率（无风险利率 0）
    daily_ret = equity_series.pct_change().dropna()
    sharpe = np.sqrt(252) * daily_ret.mean() / daily_ret.std() if daily_ret.std() != 0 else np.nan

    performance = {
        "total_return": total_ret,
        "annual_return": annual_ret,
        "max_drawdown": max_dd,
        "sharpe_ratio": sharpe,
        "trades": len(trades)
    }

    return {
        "equity_curve": equity_series,
        "trades": trades,
        "performance": performance
    }
```

---

## 5️⃣ 参数网格搜索（自动遍历所有指标组合）

```python
from itertools import product
from tqdm import tqdm

def grid_search(symbol: str,
                ma_pool: list,
                macd_pool: list,
                kdj_pool: list,
                rsi_pool: list,
                start: str = "2015-01-01",
                end: str   = "2025-12-31",
                **search_cfg) -> pd.DataFrame:
    """
    对所有可能的参数组合进行一次回测，返回 DataFrame 汇总绩效。
    为了演示，这里只遍历 **每类参数的前 2~3 项**，实际使用时自行扩大。
    """
    raw = get_daily(symbol, start=start, end=end)

    # 只取子集，防止组合爆炸（实际可自行调大）
    ma_sub   = ma_pool[:3]          # 13,30,45
    macd_sub = list(product(macd_pool[:2], macd_pool[:2], macd_pool[:2]))   # (8,21,6) 等
    kdj_sub  = list(product(kdj_pool[:2], kdj_pool[:2], kdj_pool[:2]))     # (21,3,3) 等
    rsi_sub  = rsi_pool[:2]        # 6,12

    results = []
    total_iter = len(ma_sub) * len(macd_sub) * len(kdj_sub) * len(rsi_sub)
    print(f"共计 {total_iter} 组参数，将逐一回测...")

    for ma, macd_cfg, kdj_cfg, rsi in tqdm(product(ma_sub, macd_sub, kdj_sub, rsi_sub),
                                          total=total_iter):
        # 1) 计算指标
        df_ind = calc_indicators(raw.copy(),
                                 ma_list=[ma],
                                 macd_cfg=macd_cfg,
                                 kdj_cfg=kdj_cfg,
                                 rsi_list=[rsi])

        # 2) 检测波段信号
        sig = detect_swings(df_ind,
                            top_prominence=0.03,
                            bot
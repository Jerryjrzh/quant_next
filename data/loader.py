"""
本地 TDX 数据加载模块
支持日线、5分钟线的读取，以及多周期 resample 和复权处理。

vipdoc 目录结构：
  {base_path}/{market}/lday/{code}.day      日线
  {base_path}/{market}/fzline/{code}.lc5    5分钟线
  market: sh=上海, sz=深圳, bj=北京, ds=港股
"""

import os
import struct
from pathlib import Path
import pandas as pd
from datetime import datetime
from typing import Optional, Dict

# Python 3.14 兼容性：移除硬编码路径，使用环境变量或相对路径
DEFAULT_VIPDOC = os.environ.get(
    "QUANT_DATA_PATH", 
    str(Path.home() / ".local/share/tdxcfv/drive_c/tc/vipdoc")
)

# ── 市场识别 ──────────────────────────────────────────────────────────────────

def _get_market(stock_code: str) -> str:
    """根据股票代码推断市场目录名"""
    if '#' in stock_code:
        return 'ds'
    prefix = stock_code[:2].lower()
    if prefix in ('sh', 'sz', 'bj'):
        return prefix
    # 纯数字代码：按首位判断
    if stock_code.startswith('6') or stock_code.startswith('9'):
        return 'sh'
    if stock_code.startswith(('0', '3', '2')):
        return 'sz'
    if stock_code.startswith(('4', '8')):
        return 'bj'
    return 'sh'


def _normalize_code(stock_code: str) -> str:
    """去掉市场前缀，返回纯代码"""
    for prefix in ('sh', 'sz', 'bj'):
        if stock_code.lower().startswith(prefix) and len(stock_code) > 2:
            return stock_code[2:]
    return stock_code


def _build_paths(stock_code: str, base_path: str = None):
    """返回 (market, daily_path, min5_path)"""
    base = base_path or DEFAULT_VIPDOC
    market = _get_market(stock_code)
    code = _normalize_code(stock_code)
    # TDX 文件名带市场前缀（如 sh600519.day）
    file_code = f"{market}{code}" if '#' not in code else code
    daily = os.path.join(base, market, 'lday', f'{file_code}.day')
    min5  = os.path.join(base, market, 'fzline', f'{file_code}.lc5')
    return market, daily, min5


# ── 日线解析 ──────────────────────────────────────────────────────────────────

def get_daily_data(file_path: str, stock_code: str = None) -> Optional[pd.DataFrame]:
    """
    从 .day 文件读取日线数据。
    自动识别 A股（价格整数/100）和港股（价格浮点）两种格式。
    """
    is_hk = stock_code and '#' in stock_code
    record_size = 32

    if is_hk:
        fmt = '<IfffffIi'   # date, O, H, L, C, amount, volume, reserved
    else:
        fmt = '<IIIIIfII'   # date, O, H, L, C, amount, volume, reserved
    fmt_size = struct.calcsize(fmt)
    divisor = 1.0 if is_hk else 100.0

    data = []
    with open(file_path, 'rb') as f:
        while True:
            chunk = f.read(record_size)
            if len(chunk) < record_size:
                break
            try:
                row = struct.unpack(fmt, chunk[:fmt_size])
                date_int = row[0]
                open_p  = row[1] / divisor
                high_p  = row[2] / divisor
                low_p   = row[3] / divisor
                close_p = row[4] / divisor
                amount  = row[5]
                volume  = row[6]
                if open_p <= 0:
                    continue
                data.append({
                    'date':   datetime.strptime(str(date_int), '%Y%m%d'),
                    'open':   open_p,
                    'high':   high_p,
                    'low':    low_p,
                    'close':  close_p,
                    'volume': volume,
                    'amount': amount,
                })
            except (struct.error, ValueError):
                continue

    if not data:
        return None
    df = pd.DataFrame(data).sort_values('date').reset_index(drop=True)
    df.set_index('date', inplace=True)
    return df


# ── 5分钟线解析 ───────────────────────────────────────────────────────────────

def get_5min_data(file_path: str) -> Optional[pd.DataFrame]:
    """
    从 .lc5 文件读取5分钟线数据。

    文件格式（每32字节一条记录）：
      [0:2]  日期 uint16: (year-2004)*2048 + month*100 + day
      [2:4]  时间 uint16: hour*60 + minute
      [4:8]  open  float32
      [8:12] high  float32
      [12:16] low  float32
      [16:20] close float32
      [20:24] amount float32  (注意：TDX lc5 字段顺序是 amount 在前)
      [24:28] volume float32
      [28:32] 保留
    """
    fmt = '<HHffffff'
    fmt_size = struct.calcsize(fmt)  # 28 bytes，剩余4字节保留
    record_size = 32

    data = []
    with open(file_path, 'rb') as f:
        while True:
            chunk = f.read(record_size)
            if len(chunk) < record_size:
                break
            try:
                packed_date, packed_time, open_p, high_p, low_p, close_p, amount, volume = \
                    struct.unpack(fmt, chunk[:fmt_size])

                year  = packed_date // 2048 + 2004
                month = (packed_date % 2048) // 100
                day   = packed_date % 100
                hour  = packed_time // 60
                minute = packed_time % 60

                # 基本有效性检查
                if not (1 <= month <= 12 and 1 <= day <= 31):
                    continue
                if not (9 <= hour <= 15):
                    continue
                if open_p <= 0:
                    continue

                dt = datetime(year, month, day, hour, minute)
                data.append({
                    'datetime': dt,
                    'open':   float(open_p),
                    'high':   float(high_p),
                    'low':    float(low_p),
                    'close':  float(close_p),
                    'volume': float(volume),
                    'amount': float(amount),
                })
            except (struct.error, ValueError, OverflowError):
                continue

    if not data:
        return None
    df = pd.DataFrame(data).sort_values('datetime').reset_index(drop=True)
    df.set_index('datetime', inplace=True)
    return df


# ── 多周期数据加载 ────────────────────────────────────────────────────────────

def get_multi_timeframe_data(stock_code: str, base_path: str = None,
                             adjustment: str = 'none') -> dict:
    """
    加载日线 + 5分钟线数据。

    Args:
        stock_code : 股票代码（支持 '600519' / 'sh600519' / '00700#' 等格式）
        base_path  : vipdoc 根目录，None 则用默认路径
        adjustment : 复权方式 'none'|'forward'|'backward'，仅对日线生效

    Returns:
        {
          'stock_code': str,
          'daily_data': DataFrame or None,
          'min5_data':  DataFrame or None,
          'data_status': {'daily_available': bool, 'min5_available': bool}
        }
    """
    _, daily_file, min5_file = _build_paths(stock_code, base_path)

    result = {
        'stock_code': stock_code,
        'daily_data': None,
        'min5_data':  None,
        'data_status': {'daily_available': False, 'min5_available': False},
    }

    # 日线
    if os.path.exists(daily_file):
        try:
            df_daily = get_daily_data(daily_file, stock_code)
            if df_daily is not None and not df_daily.empty:
                if adjustment != 'none':
                    df_daily = _apply_adjustment(df_daily, stock_code, adjustment)
                result['daily_data'] = df_daily
                result['data_status']['daily_available'] = True
        except Exception as e:
            print(f"[data_loader] 加载日线失败 {stock_code}: {e}")

    # 5分钟线
    if os.path.exists(min5_file):
        try:
            df_5min = get_5min_data(min5_file)
            if df_5min is not None and not df_5min.empty:
                result['min5_data'] = df_5min
                result['data_status']['min5_available'] = True
        except Exception as e:
            print(f"[data_loader] 加载5分钟线失败 {stock_code}: {e}")

    return result



def _apply_adjustment(df: pd.DataFrame, stock_code: str, adj_type: str) -> pd.DataFrame:
    """内部复权调用，失败时静默返回原始数据"""
    try:
        from processing.adjustment import AdjustmentProcessor, AdjustmentConfig
        processor = AdjustmentProcessor(AdjustmentConfig(adjustment_type=adj_type))
        return processor.process_data(df, stock_code)
    except Exception as e:
        print(f"[data_loader] 复权处理失败 {stock_code}: {e}")
        return df
_RESAMPLE_AGG = {
    'open':   'first',
    'high':   'max',
    'low':    'min',
    'close':  'last',
    'volume': 'sum',
    'amount': 'sum',
}

def resample_5min_to_other_timeframes(df_5min: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    """
    将5分钟数据 resample 为 15/30/60 分钟线。
    返回 {'15min': df, '30min': df, '60min': df}
    """
    if df_5min is None or df_5min.empty:
        return {}

    if not isinstance(df_5min.index, pd.DatetimeIndex):
        df_5min = df_5min.copy()
        df_5min.index = pd.to_datetime(df_5min.index)

    timeframes = {}
    for label, rule in [('15min', '15min'), ('30min', '30min'), ('60min', '60min')]:
        try:
            agg_cols = {k: v for k, v in _RESAMPLE_AGG.items() if k in df_5min.columns}
            tf = df_5min.resample(rule).agg(agg_cols).dropna(subset=['open'])
            tf = tf[tf['open'] > 0]
            tf = tf.reset_index()
            tf['date'] = tf['datetime'].dt.date
            tf['time'] = tf['datetime'].dt.time
            timeframes[label] = tf
        except Exception as e:
            print(f"[data_loader] resample {label} 失败: {e}")

    return timeframes


def fetch_hourly_kline(stock_code: str, start_date=None, end_date=None,
                       base_path: str = None) -> pd.DataFrame:
    """
    从5分钟数据聚合生成60分钟K线。
    返回含 ['datetime','date','open','high','low','close','volume'] 的 DataFrame。
    """
    try:
        data = get_multi_timeframe_data(stock_code, base_path)
        if not data['data_status']['min5_available']:
            return pd.DataFrame()

        df_5min = data['min5_data']
        agg_cols = {k: v for k, v in _RESAMPLE_AGG.items() if k in df_5min.columns}
        hourly = df_5min.resample('1h').agg(agg_cols).dropna(subset=['open'])
        hourly = hourly[hourly['open'] > 0].reset_index()

        if start_date:
            hourly = hourly[hourly['datetime'] >= pd.to_datetime(start_date)]
        if end_date:
            hourly = hourly[hourly['datetime'] <= pd.to_datetime(end_date)]

        hourly = hourly[hourly.get('volume', pd.Series([1])) > 0] if 'volume' in hourly.columns else hourly
        hourly['date'] = hourly['datetime'].dt.date

        cols = [c for c in ['datetime', 'date', 'open', 'high', 'low', 'close', 'volume'] if c in hourly.columns]
        return hourly[cols]
    except Exception as e:
        print(f"[data_loader] 生成小时线失败 {stock_code}: {e}")
        return pd.DataFrame()


# ── 单例实例 ──────────────────────────────────────────────────────────────────
# 为兼容 portfolio_api 等模块的导入需求，提供全局单例实例

class DataLoader:
    """数据加载器单例类（包装函数式接口）。"""
    
    def __init__(self, base_path: str = None):
        self.base_path = base_path or DEFAULT_VIPDOC
    
    def load(self, stock_code: str, period: str = 'daily', adjustment: str = 'none'):
        """加载股票数据（便捷方法）。"""
        data = get_multi_timeframe_data(stock_code, self.base_path, adjustment)
        if period == 'daily':
            return data['daily_data']
        elif period == '5min':
            return data['min5_data']
        return None
    
    def load_hourly(self, stock_code: str, start_date=None, end_date=None):
        """加载小时线数据。"""
        return fetch_hourly_kline(stock_code, start_date, end_date, self.base_path)


# 全局单例实例（兼容旧代码）
loader = DataLoader()

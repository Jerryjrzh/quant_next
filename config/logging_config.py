"""
日志配置模块 - 统一日志系统

提供标准化的日志配置，支持：
1. 控制台输出（彩色）
2. 文件输出（按日期轮转）
3. 结构化 JSON 格式（可选）
4. 不同级别的日志分离

Python 3.14 兼容性：使用标准 logging 模块
"""

import os
import sys
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional


class ColoredFormatter(logging.Formatter):
    """彩色控制台输出格式化器。"""
    
    COLORS = {
        'DEBUG': '\033[94m',      # 蓝色
        'INFO': '\033[92m',       # 绿色
        'WARNING': '\033[93m',    # 黄色
        'ERROR': '\033[91m',      # 红色
        'CRITICAL': '\033[95m',   # 紫色
    }
    
    RESET = '\033[0m'
    
    def format(self, record):
        color = self.COLORS.get(record.levelname, '')
        record.levelname = f"{color}{record.levelname}{self.RESET}"
        return super().format(record)


class JsonFormatter(logging.Formatter):
    """JSON 结构化日志格式化器（用于生产环境）。"""
    
    def format(self, record):
        log_data = {
            "timestamp": datetime.fromtimestamp(record.created).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }
        
        # 添加异常信息
        if record.exc_info:
            log_data["exception"] = {
                "type": record.exc_info[0].__name__,
                "message": str(record.exc_info[1]),
                "traceback": self.formatException(record.exc_info)
            }
        
        import json
        return json.dumps(log_data, ensure_ascii=False)


def setup_logging(
    level: str = "INFO",
    log_dir: Optional[str] = None,
    enable_console: bool = True,
    enable_file: bool = True,
    enable_json: bool = False,
    max_bytes: int = 10 * 1024 * 1024,  # 10MB
    backup_count: int = 5,
) -> logging.Logger:
    """配置并返回根日志器。
    
    Args:
        level: 日志级别 (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        log_dir: 日志目录，默认使用项目 data/logs/ 目录
        enable_console: 是否启用控制台输出
        enable_file: 是否启用文件输出
        enable_json: 是否使用 JSON 格式（仅对文件输出有效）
        max_bytes: 单个日志文件最大大小
        backup_count: 保留的备份文件数量
    
    Returns:
        logging.Logger: 配置好的根日志器
    """
    # 创建日志目录
    if log_dir is None:
        base_dir = Path(__file__).parent.parent / "data" / "logs"
    else:
        base_dir = Path(log_dir)
    
    base_dir.mkdir(parents=True, exist_ok=True)
    
    # 设置根日志器级别
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    
    # 清除已有的 handlers（避免重复添加）
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
    
    # 创建格式化器
    if enable_json:
        formatter = JsonFormatter()
    else:
        date_format = "%Y-%m-%d %H:%M:%S"
        message_format = "[%(asctime)s] %(levelname)-8s [%(name)s] %(message)s"
        
        if enable_console and not enable_json:
            # 控制台使用彩色输出
            formatter = ColoredFormatter(
                fmt=f"%(asctime)s {message_format}",
                datefmt=date_format
            )
        else:
            formatter = logging.Formatter(
                fmt=message_format,
                datefmt=date_format
            )
    
    # 添加控制台 handler
    if enable_console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(getattr(logging, level.upper(), logging.INFO))
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)
    
    # 添加文件 handler（按日期轮转）
    if enable_file:
        log_date = datetime.now().strftime("%Y-%m-%d")
        log_file = base_dir / f"quant_next_{log_date}.log"
        
        from logging.handlers import RotatingFileHandler
        
        file_handler = RotatingFileHandler(
            filename=str(log_file),
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8"
        )
        file_handler.setLevel(logging.DEBUG)  # 文件记录所有级别
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)
    
    return root_logger


def get_logger(name: str = None) -> logging.Logger:
    """获取指定名称的日志器。
    
    Args:
        name: 日志器名称，默认使用模块名
    
    Returns:
        logging.Logger: 命名的日志器实例
    """
    if name is None:
        import inspect
        frame = inspect.currentframe()
        caller_frame = frame.f_back
        name = caller_frame.f_globals.get("__name__", "quant_next")
    
    return logging.getLogger(name)


# 全局配置（可通过环境变量覆盖）
LOG_LEVEL = os.environ.get("QUANT_LOG_LEVEL", "INFO").upper()
ENABLE_CONSOLE = os.environ.get("QUANT_ENABLE_CONSOLE", "true").lower() == "true"
ENABLE_FILE = os.environ.get("QUANT_ENABLE_FILE", "true").lower() == "true"
ENABLE_JSON = os.environ.get("QUANT_ENABLE_JSON", "false").lower() == "true"

# 初始化日志系统（自动调用）
logger = setup_logging(
    level=LOG_LEVEL,
    enable_console=ENABLE_CONSOLE,
    enable_file=ENABLE_FILE,
    enable_json=ENABLE_JSON,
)

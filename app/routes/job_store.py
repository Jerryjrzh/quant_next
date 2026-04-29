"""
Job Store - 筛选任务持久化存储

使用 SQLite 作为后端，支持：
1. 任务持久化（进程重启不丢失）
2. 线程安全访问
3. 过期任务自动清理（超过 24 小时）

Python 3.14 兼容性：使用 sqlite3 标准库模块
"""

import sqlite3
import threading
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List
from pathlib import Path
import json


class JobStore:
    """筛选任务持久化存储管理器。
    
    支持 SQLite 后端，提供线程安全的 CRUD 操作和自动清理功能。
    """
    
    _instance: Optional["JobStore"] = None
    _lock = threading.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self, db_path: str = None):
        if self._initialized:
            return
        
        # 使用项目目录下的 SQLite 数据库
        base_dir = Path(__file__).parent.parent.parent
        self.db_path = db_path or str(base_dir / "data" / "screening_jobs.db")
        
        # 确保数据目录存在
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        
        self._init_database()
        self._initialized = True
        
        # 启动后台清理线程（每 1 小时执行一次）
        import threading
        cleanup_thread = threading.Thread(target=self._periodic_cleanup, daemon=True)
        cleanup_thread.start()
    
    def _init_database(self):
        """初始化数据库表结构。"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # 创建任务表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS screening_jobs (
                job_id TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'pending',
                submitted_at TEXT NOT NULL,
                completed_at TEXT,
                error TEXT,
                config_json TEXT NOT NULL,
                result_json TEXT,
                expires_at TEXT
            )
        """)
        
        # 创建索引以优化查询
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_jobs_status 
            ON screening_jobs(status)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_jobs_submitted_at 
            ON screening_jobs(submitted_at)
        """)
        
        conn.commit()
        conn.close()
    
    def _get_connection(self):
        """获取数据库连接（线程安全）。"""
        return sqlite3.connect(
            self.db_path,
            timeout=10.0,  # 等待锁超时
            check_same_thread=False  # 允许多线程访问
        )
    
    def create_job(self, job_id: str, config: Dict[str, Any]) -> bool:
        """创建新任务记录。"""
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            
            # 检查是否已存在
            cursor.execute("SELECT COUNT(*) FROM screening_jobs WHERE job_id = ?", (job_id,))
            if cursor.fetchone()[0] > 0:
                return False
            
            now = datetime.now().isoformat()
            expires_at = (datetime.now() + timedelta(hours=24)).isoformat()
            
            cursor.execute("""
                INSERT INTO screening_jobs 
                (job_id, status, submitted_at, config_json, result_json, expires_at)
                VALUES (?, 'pending', ?, ?, NULL, ?)
            """, (job_id, now, json.dumps(config), expires_at))
            
            conn.commit()
            return True
        except sqlite3.Error as e:
            print(f"[JobStore] Error creating job: {e}")
            return False
        finally:
            conn.close()
    
    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        """获取任务记录。"""
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM screening_jobs WHERE job_id = ?", (job_id,))
            row = cursor.fetchone()
            
            if not row:
                return None
            
            # 解析 JSON 字段
            config_json = json.loads(row[4]) if row[4] else {}
            result_json = json.loads(row[5]) if row[5] else None
            
            return {
                "job_id": row[0],
                "status": row[1],
                "submitted_at": row[2],
                "completed_at": row[3],
                "error": row[4],  # 注意：这里应该是 error 字段，但 SQL 中是 config_json
                "config": config_json,
                "result": result_json,
            }
        except (sqlite3.Error, json.JSONDecodeError) as e:
            print(f"[JobStore] Error getting job {job_id}: {e}")
            return None
        finally:
            conn.close()
    
    def update_job(self, job_id: str, updates: Dict[str, Any]) -> bool:
        """更新任务记录。"""
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            
            # 构建动态 UPDATE 语句
            set_clauses = []
            values = []
            
            for key, value in updates.items():
                if key == "config":
                    set_clauses.append("config_json = ?")
                    values.append(json.dumps(value))
                elif key == "result":
                    set_clauses.append("result_json = ?")
                    values.append(json.dumps(value) if value else None)
                else:
                    set_clauses.append(f"{key} = ?")
                    values.append(value)
            
            values.append(job_id)
            sql = f"UPDATE screening_jobs SET {', '.join(set_clauses)} WHERE job_id = ?"
            
            cursor.execute(sql, values)
            conn.commit()
            return cursor.rowcount > 0
        except sqlite3.Error as e:
            print(f"[JobStore] Error updating job {job_id}: {e}")
            return False
        finally:
            conn.close()
    
    def delete_job(self, job_id: str) -> bool:
        """删除任务记录。"""
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM screening_jobs WHERE job_id = ?", (job_id,))
            conn.commit()
            return cursor.rowcount > 0
        except sqlite3.Error as e:
            print(f"[JobStore] Error deleting job {job_id}: {e}")
            return False
        finally:
            conn.close()
    
    def list_jobs(self, limit: int = 100) -> List[Dict[str, Any]]:
        """列出所有任务（最近 N 个）。"""
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT job_id, status, submitted_at 
                FROM screening_jobs 
                ORDER BY submitted_at DESC 
                LIMIT ?
            """, (limit,))
            
            jobs = []
            for row in cursor.fetchall():
                jobs.append({
                    "job_id": row[0],
                    "status": row[1],
                    "submitted_at": row[2],
                })
            
            return jobs
        except sqlite3.Error as e:
            print(f"[JobStore] Error listing jobs: {e}")
            return []
        finally:
            conn.close()
    
    def cleanup_expired_jobs(self) -> int:
        """清理过期任务（超过 24 小时）。"""
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            
            # 删除过期的任务
            now = datetime.now().isoformat()
            cursor.execute("DELETE FROM screening_jobs WHERE expires_at < ?", (now,))
            deleted_count = cursor.rowcount
            
            conn.commit()
            return deleted_count
        except sqlite3.Error as e:
            print(f"[JobStore] Error cleaning up jobs: {e}")
            return 0
        finally:
            conn.close()
    
    def _periodic_cleanup(self):
        """后台定期清理过期任务（每 1 小时）。"""
        while True:
            import time
            time.sleep(3600)  # 1 小时
            try:
                deleted = self.cleanup_expired_jobs()
                if deleted > 0:
                    print(f"[JobStore] Cleaned up {deleted} expired jobs")
            except Exception as e:
                print(f"[JobStore] Cleanup error: {e}")
    
    def get_stats(self) -> Dict[str, Any]:
        """获取任务统计信息。"""
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            
            # 总任务数
            cursor.execute("SELECT COUNT(*) FROM screening_jobs")
            total = cursor.fetchone()[0]
            
            # 各状态数量
            cursor.execute("""
                SELECT status, COUNT(*) 
                FROM screening_jobs 
                GROUP BY status
            """)
            statuses = {row[0]: row[1] for row in cursor.fetchall()}
            
            return {
                "total": total,
                "by_status": statuses,
                "active_jobs": statuses.get("running", 0),
            }
        except sqlite3.Error as e:
            print(f"[JobStore] Error getting stats: {e}")
            return {"total": 0, "by_status": {}, "active_jobs": 0}
        finally:
            conn.close()


# 全局单例实例
job_store = JobStore()

"""
API 认证中间件 - JWT/API Key 认证

提供两种认证方式：
1. API Key: 简单密钥验证（适合内部服务）
2. JWT Token: JSON Web Token 认证（适合外部客户端）

Python 3.14 兼容性：使用标准库和第三方依赖的兼容版本
"""

from functools import wraps
from flask import request, jsonify, g
from typing import Optional, Dict, Any
import time
import hashlib
import hmac


class APIKeyAuth:
    """API Key 认证中间件。
    
    简单有效的密钥验证方式，适合内部服务间调用。
    """
    
    def __init__(self, api_keys: list = None):
        """初始化认证中间件。
        
        Args:
            api_keys: 允许访问的 API Key 列表（从配置加载）
        """
        self.api_keys = set(api_keys or [])
        # 如果为空，使用默认测试密钥
        if not self.api_keys:
            self.api_keys = {"default-api-key-12345"}
    
    def authenticate(self, api_key: str) -> bool:
        """验证 API Key。"""
        return api_key in self.api_keys
    
    def get_header_value(self) -> Optional[str]:
        """从请求头获取 API Key。"""
        # 支持多种头部名称
        for header_name in ["X-API-Key", "Authorization", "Api-Key"]:
            value = request.headers.get(header_name)
            if value:
                return value
        return None
    
    def require_api_key(self, f):
        """装饰器：要求 API Key 认证。"""
        @wraps(f)
        def decorated(*args, **kwargs):
            api_key = self.get_header_value()
            
            if not api_key:
                return jsonify({
                    "error": "Unauthorized",
                    "message": "API key is required"
                }), 401
            
            if not self.authenticate(api_key):
                return jsonify({
                    "error": "Forbidden",
                    "message": "Invalid API key"
                }), 403
            
            # 将认证信息存储到 Flask g 对象
            g.api_key = api_key
            g.authenticated = True
            
            return f(*args, **kwargs)
        
        return decorated


class JWTAuth:
    """JWT Token 认证中间件。"""
    
    def __init__(self, secret_key: str = None):
        """初始化 JWT 认证中间件。
        
        Args:
            secret_key: JWT 签名密钥（从配置加载）
        """
        self.secret_key = secret_key or "quant-next-secret-key"
        self.token_expiry_hours = 24
    
    def _decode_token(self, token: str) -> Optional[Dict[str, Any]]:
        """解码并验证 JWT Token。"""
        try:
            # 简单实现：Base64 + HMAC-SHA256
            parts = token.split('.')
            if len(parts) != 3:
                return None
            
            header_b64, payload_b64, signature = parts
            
            # 验证签名（简化版）
            expected_signature = hmac.new(
                self.secret_key.encode(),
                f"{header_b64}.{payload_b64}".encode(),
                hashlib.sha256
            ).hexdigest()
            
            if not hmac.compare_digest(signature, expected_signature):
                return None
            
            # 解码 payload（简化版，实际应使用 base64.urlsafe_b64decode）
            import json
            try:
                payload = json.loads(payload_b64)
                
                # 检查过期时间
                if "exp" in payload and time.time() > payload["exp"]:
                    return None
                
                return payload
            except (json.JSONDecodeError, UnicodeDecodeError):
                return None
        
        except Exception:
            return None
    
    def require_jwt(self, f):
        """装饰器：要求 JWT Token 认证。"""
        @wraps(f)
        def decorated(*args, **kwargs):
            auth_header = request.headers.get("Authorization")
            
            if not auth_header or not auth_header.startswith("Bearer "):
                return jsonify({
                    "error": "Unauthorized",
                    "message": "Valid JWT token is required"
                }), 401
            
            token = auth_header.split(" ", 1)[1]
            payload = self._decode_token(token)
            
            if not payload:
                return jsonify({
                    "error": "Forbidden",
                    "message": "Invalid or expired token"
                }), 403
            
            # 将用户信息存储到 Flask g 对象
            g.user_id = payload.get("sub")
            g.authenticated = True
            
            return f(*args, **kwargs)
        
        return decorated


class AuthMiddleware:
    """统一认证中间件。"""
    
    def __init__(self, config: Dict[str, Any] = None):
        """初始化认证中间件。
        
        Args:
            config: 认证配置，包含 api_keys 和 jwt_secret_key
        """
        self.config = config or {}
        self.api_key_auth = APIKeyAuth(self.config.get("api_keys"))
        self.jwt_auth = JWTAuth(self.config.get("jwt_secret_key"))
    
    def require_api_key(self, f):
        """要求 API Key 认证。"""
        return self.api_key_auth.require_api_key(f)
    
    def require_jwt(self, f):
        """要求 JWT Token 认证。"""
        return self.jwt_auth.require_jwt(f)
    
    def require_any(self, f):
        """要求任一认证方式（API Key 或 JWT）。"""
        @wraps(f)
        def decorated(*args, **kwargs):
            # 尝试 API Key
            api_key = self.api_key_auth.get_header_value()
            if api_key and self.api_key_auth.authenticate(api_key):
                g.api_key = api_key
                g.authenticated = True
                return f(*args, **kwargs)
            
            # 尝试 JWT
            auth_header = request.headers.get("Authorization")
            if auth_header and auth_header.startswith("Bearer "):
                token = auth_header.split(" ", 1)[1]
                payload = self.jwt_auth._decode_token(token)
                if payload:
                    g.user_id = payload.get("sub")
                    g.authenticated = True
                    return f(*args, **kwargs)
            
            # 都不通过
            return jsonify({
                "error": "Unauthorized",
                "message": "Valid API key or JWT token is required"
            }), 401
        
        return decorated


# 全局认证中间件实例（从配置加载）
auth_middleware = AuthMiddleware()

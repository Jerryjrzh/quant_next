"""
API 认证中间件单元测试

测试 API Key 和 JWT Token 两种认证方式的功能正确性。
"""

import pytest
from flask import Flask, jsonify
from unittest.mock import patch, MagicMock


class TestAPIKeyAuth:
    """测试 API Key 认证中间件"""
    
    def setup_method(self):
        """设置测试环境"""
        from app.middleware.auth import APIKeyAuth
        
        self.api_key_auth = APIKeyAuth(api_keys=["test-key-1", "test-key-2"])
    
    def test_valid_api_key_accepted(self):
        """有效 API Key 应该被接受"""
        assert self.api_key_auth.authenticate("test-key-1") is True
    
    def test_invalid_api_key_rejected(self):
        """无效 API Key 应该被拒绝"""
        assert self.api_key_auth.authenticate("wrong-key") is False
    
    def test_empty_api_key_rejected(self):
        """空 API Key 应该被拒绝"""
        assert self.api_key_auth.authenticate("") is False
    
    def test_missing_header_returns_none(self):
        """缺少请求头时返回 None"""
        with patch('app.middleware.auth.request') as mock_request:
            mock_request.headers.get.return_value = None
            assert self.api_key_auth.get_header_value() is None
    
    def test_api_key_from_x_api_key_header(self):
        """从 X-API-Key 头部获取 API Key"""
        with patch('app.middleware.auth.request') as mock_request:
            mock_request.headers.get.side_effect = lambda key, default=None: {
                "X-API-Key": "test-key-1",
                "Authorization": None,
                "Api-Key": None
            }.get(key)
            
            assert self.api_key_auth.get_header_value() == "test-key-1"


class TestAuthMiddlewareIntegration:
    """测试认证中间件集成"""
    
    def create_test_app(self):
        """创建带认证的测试应用"""
        app = Flask(__name__)
        
        @app.route("/api/protected")
        def protected_endpoint():
            return jsonify({"message": "OK", "authenticated": g.get("authenticated")})
        
        return app
    
    def test_unauthorized_request_rejected(self):
        """未提供 API Key 的请求应该被拒绝"""
        from flask import Flask, request, g
        from app.middleware.auth import auth_middleware
        
        app = Flask(__name__)
        
        @app.before_request
        def require_auth():
            if request.path == "/api/protected":
                decorator = auth_middleware.require_any()
                # 模拟装饰器行为
                api_key = auth_middleware.api_key_auth.get_header_value()
                if not api_key or not auth_middleware.api_key_auth.authenticate(api_key):
                    return jsonify({"error": "Unauthorized"}), 401
        
        @app.route("/api/protected")
        def protected_endpoint():
            return jsonify({"message": "OK"})
        
        with app.test_client() as client:
            response = client.get("/api/protected")
            assert response.status_code == 401
    
    def test_valid_api_key_accepted(self):
        """有效 API Key 的请求应该被接受"""
        from flask import Flask, request, g
        from app.middleware.auth import auth_middleware
        
        app = Flask(__name__)
        
        @app.before_request
        def require_auth():
            if request.path == "/api/protected":
                api_key = auth_middleware.api_key_auth.get_header_value()
                if not api_key or not auth_middleware.api_key_auth.authenticate(api_key):
                    return jsonify({"error": "Unauthorized"}), 401
        
        @app.route("/api/protected")
        def protected_endpoint():
            return jsonify({"message": "OK"})
        
        with app.test_client() as client:
            response = client.get(
                "/api/protected",
                headers={"X-API-Key": "default-api-key-12345"}  # 默认测试密钥
            )
            assert response.status_code == 200


class TestAuthMiddlewareConfig:
    """测试认证中间件配置"""
    
    def test_default_api_keys(self):
        """默认情况下应该有测试 API Key"""
        from app.middleware.auth import APIKeyAuth
        
        auth = APIKeyAuth()
        assert len(auth.api_keys) > 0
    
    def test_custom_api_keys(self):
        """可以自定义 API Key 列表"""
        from app.middleware.auth import APIKeyAuth
        
        custom_keys = ["custom-key-1", "custom-key-2"]
        auth = APIKeyAuth(api_keys=custom_keys)
        
        assert len(auth.api_keys) == 2
        assert "custom-key-1" in auth.api_keys


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

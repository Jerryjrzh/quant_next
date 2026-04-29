from flask import jsonify
from werkzeug.exceptions import HTTPException


def register_error_handlers(app):
    """Register global error handlers for the Flask application.

    Handles common exceptions and returns structured JSON responses.
    """

    @app.errorhandler(HTTPException)
    def handle_http_exception(e):
        """Handle standard HTTP exceptions (400, 401, 403, 404, 405, etc.)."""
        return jsonify({
            "error": e.name,
            "message": str(e.description),
            "code": e.code
        }), e.code

    @app.errorhandler(ValueError)
    def handle_value_error(e):
        """Handle value errors (invalid input format)."""
        return jsonify({
            "error": "Bad Request",
            "message": str(e),
            "code": 400
        }), 400

    @app.errorhandler(TypeError)
    def handle_type_error(e):
        """Handle type errors (invalid parameter types)."""
        return jsonify({
            "error": "Bad Request",
            "message": f"Invalid parameter type: {str(e)}",
            "code": 400
        }), 400

    @app.errorhandler(KeyError)
    def handle_key_error(e):
        """Handle missing required parameters."""
        return jsonify({
            "error": "Bad Request",
            "message": f"Missing required parameter: {str(e)}",
            "code": 400
        }), 400

    @app.errorhandler(Exception)
    def handle_unhandled_exception(e):
        """Handle all other unhandled exceptions (500)."""
        import traceback
        error_message = str(e) or "An unexpected error occurred"
        stack_trace = traceback.format_exc()

        # Log the full traceback for debugging
        app.logger.error(f"Unhandled exception: {error_message}\n{stack_trace}")

        return jsonify({
            "error": "Internal Server Error",
            "message": error_message,
            "code": 500
        }), 500


def api_response_wrapper(func):
    """Decorator to wrap API responses in a consistent format.

    Usage:
        @api_response_wrapper
        def get_data():
            return {"foo": "bar"}

    Returns: {"status": "success", "data": {"foo": "bar"}, "meta": {}}
    """
    from functools import wraps
    from flask import jsonify, request

    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            result = func(*args, **kwargs)
            if isinstance(result, tuple):
                data, code = result
            elif isinstance(result, dict) and "error" in result:
                return jsonify(result), result.get("code", 400)
            else:
                data, code = result, 200

            if not isinstance(data, (dict, list)):
                data = {"value": data}

            response = {
                "status": "success" if code < 400 else "error",
                "data": data,
                "meta": {
                    "path": request.path,
                    "method": request.method,
                    "params": dict(request.args),
                }
            }

            if code >= 400:
                response["status"] = "error"

            return jsonify(response), code

        except Exception as e:
            import traceback
            app.logger.error(f"Unhandled exception in {func.__name__}: {str(e)}\n{traceback.format_exc()}")
            return jsonify({
                "status": "error",
                "data": {"error": str(e)},
                "meta": {"path": request.path, "method": request.method}
            }), 500

    return wrapper


def register_api_response_wrapper(app):
    """Apply api_response_wrapper to all Blueprint routes automatically."""
    for blueprint in app.blueprints.values():
        blueprint.after_request = after_request_handler


def after_request_handler(response):
    """Ensure consistent response format for all API responses.

    Wraps the original JSON data in a standard envelope.
    """
    if not response.is_json:
        return response

    import json
    data = json.loads(response.get_data())

    # If already wrapped, don't wrap again
    if isinstance(data, dict) and "status" in data and "data" in data:
        return response

    from flask import request
    code = response.status_code
    status = "success" if code < 400 else "error"

    wrapped = {
        "status": status,
        "data": data,
        "meta": {
            "path": request.path,
            "method": request.method,
            "params": dict(request.args),
        }
    }

    response.set_data(json.dumps(wrapped).encode())
    return response

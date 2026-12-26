"""vLLM middleware: allow only the health check and the key-protected /v1 routes.

vLLM's own key check covers only /v1, while routes such as /invocations also run inference.
"""

from fastapi.responses import JSONResponse


async def only_v1(request, call_next):
    """Return 404 for every path outside /health and /v1/."""
    if request.url.path == "/health" or request.url.path.startswith("/v1/"):
        return await call_next(request)
    return JSONResponse({"error": "not found"}, status_code=404)

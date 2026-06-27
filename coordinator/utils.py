# coordinator/utils.py
import httpx
import logging
import time
from typing import Dict, Any
from .models import UpstreamResult

logger = logging.getLogger(__name__)

async def call_upstream(
    client: httpx.AsyncClient,
    service_name: str,
    url: str,
    payload: Dict[str, Any],
    timeout_s: float
) -> UpstreamResult:
    """Call upstream service with timeout handling."""
    start_time = time.time()
    
    try:
        response = await client.post(url, json=payload, timeout=timeout_s)
        latency = (time.time() - start_time) * 1000
        
        if response.status_code == 200:
            return UpstreamResult(
                service=service_name,
                status="success",
                response=response.json(),
                latency_ms=latency
            )
        else:
            return UpstreamResult(
                service=service_name,
                status="error",
                error=f"HTTP {response.status_code}",
                latency_ms=latency
            )
    
    except httpx.TimeoutException:
        latency = (time.time() - start_time) * 1000
        return UpstreamResult(
            service=service_name,
            status="timeout",
            error=f"Timeout after {timeout_s}s",
            latency_ms=latency
        )
    
    except Exception as e:
        latency = (time.time() - start_time) * 1000
        return UpstreamResult(
            service=service_name,
            status="error",
            error=str(e),
            latency_ms=latency
        )
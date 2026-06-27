"""Multi-service coordinator — Stretch Thu (Honors Track)."""
import httpx
import asyncio
import logging
from typing import Dict, Any, List
from datetime import datetime
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ============================================
# Models
# ============================================

class AnswerRequest(BaseModel):
    question: str

class UpstreamResult(BaseModel):
    service: str
    status: str  # "success", "timeout", "error"
    response: Dict[str, Any] | None = None
    error: str | None = None
    latency_ms: float

class AnswerResponse(BaseModel):
    results: Dict[str, Any]
    partial: bool
    responded: List[str]
    total_latency_ms: float
    timestamp: str

# ============================================
# FastAPI App
# ============================================

app = FastAPI(title="Stretch Thu — Multi-Service Coordinator")

SERVICE_URLS = {
    "nlp_svc": "http://nlp_svc:8000/extract",
    "kg_svc": "http://kg_svc:8000/kg/query",
    "rag_svc": "http://rag_svc:8000/rag/answer"
}

CLASSIFIER_URL = "http://classifier_svc:8001/classify"

# Timeouts per service
TIMEOUTS = {
    "nlp_svc": 5.0,
    "kg_svc": 5.0,
    "rag_svc": 10.0,  # RAG needs more time
    "classifier": 3.0
}

# ============================================
# Utility Functions
# ============================================

async def call_upstream(
    client: httpx.AsyncClient,
    service_name: str,
    url: str,
    payload: Dict[str, Any],
    timeout_s: float
) -> UpstreamResult:
    """
    Call a single upstream service with timeout handling.
    
    Returns:
        UpstreamResult with status, response, and latency
    """
    import time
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
                error=f"HTTP {response.status_code}: {response.text}",
                latency_ms=latency
            )
    
    except httpx.TimeoutException:
        latency = (time.time() - start_time) * 1000
        logger.warning(f"{service_name} timed out after {timeout_s}s")
        return UpstreamResult(
            service=service_name,
            status="timeout",
            error=f"Timeout after {timeout_s}s",
            latency_ms=latency
        )
    
    except Exception as e:
        latency = (time.time() - start_time) * 1000
        logger.error(f"Error calling {service_name}: {e}")
        return UpstreamResult(
            service=service_name,
            status="error",
            error=str(e),
            latency_ms=latency
        )

# ============================================
# Endpoints
# ============================================

@app.get("/healthz")
async def healthz():
    """Health check endpoint."""
    return {"status": "healthy", "service": "coordinator"}

@app.post("/answer", response_model=AnswerResponse)
async def answer(req: AnswerRequest):
    """
    Coordinator endpoint:
    1. Classify the question
    2. Fan out to selected services
    3. Aggregate responses
    4. Handle partial failures
    """
    import time
    start_time = time.time()
    
    async with httpx.AsyncClient() as client:
        # Classify
        try:
            clf_response = await client.post(
                CLASSIFIER_URL,
                json={"question": req.question},
                timeout=TIMEOUTS["classifier"]
            )
            clf_response.raise_for_status()
            routes = clf_response.json().get("routes", [])
            
            logger.info(f"Classifier selected {len(routes)} services: {[r['service'] for r in routes]}")
        
        except Exception as e:
            logger.error(f"Classifier failed: {e}")
            raise HTTPException(
                status_code=503,
                detail={
                    "error": "Classifier unavailable",
                    "message": str(e)
                }
            )
        
        # Prepare tasks for each selected service
        tasks = []
        selected_services = []
        
        for route in routes:
            service_name = route["service"]
            
            if service_name not in SERVICE_URLS:
                logger.warning(f"Unknown service: {service_name}")
                continue
            
            url = SERVICE_URLS[service_name]
            timeout = TIMEOUTS.get(service_name, 5.0)
            
            # Prepare payload based on service type
            if service_name == "nlp_svc":
                payload = {"text": req.question}
            elif service_name == "kg_svc":
                payload = {"query": req.question, "limit": 10}
            elif service_name == "rag_svc":
                payload = {"question": req.question, "top_k": 3}
            else:
                payload = {"question": req.question}
            
            tasks.append(
                call_upstream(client, service_name, url, payload, timeout)
            )
            selected_services.append(service_name)
        
        # Handle case where no valid services selected
        if not tasks:
            logger.warning("No valid services selected by classifier")
            return AnswerResponse(
                results={},
                partial=True,
                responded=[],
                total_latency_ms=(time.time() - start_time) * 1000,
                timestamp=datetime.utcnow().isoformat()
            )
        
        # Fan out concurrent calls
        logger.info(f"Fanning out to {len(tasks)} services")
        upstream_results = await asyncio.gather(*tasks)
        
        # Aggregate results
        results = {}
        responded = []
        partial = False
        
        for result in upstream_results:
            if result.status == "success":
                results[result.service] = result.response
                responded.append(result.service)
            else:
                # Include error info in results
                results[result.service] = {
                    "status": result.status,
                    "error": result.error,
                    "latency_ms": result.latency_ms
                }
                partial = True
        
        # Check if all services failed
        if not responded:
            logger.error("All upstream services failed")
            raise HTTPException(
                status_code=503,
                detail={
                    "error": "All services unavailable",
                    "results": results
                }
            )
        
        total_latency = (time.time() - start_time) * 1000
        
        # Structured logging
        logger.info(
            f"Request completed | "
            f"question_len={len(req.question)} | "
            f"services_called={len(selected_services)} | "
            f"responded={len(responded)} | "
            f"partial={partial} | "
            f"latency_ms={total_latency:.2f}"
        )
        
        return AnswerResponse(
            results=results,
            partial=partial,
            responded=responded,
            total_latency_ms=total_latency,
            timestamp=datetime.utcnow().isoformat()
        )
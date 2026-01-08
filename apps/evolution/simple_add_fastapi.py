"""
simple_add_fastapi.py

Stage 2: Microservice Architecture
Liberating the monolithic function into a standalone microservice using FastAPI.
This demonstrates how functions become networked, stateless services that can be:
- Independently deployed and scaled
- Called via HTTP/REST APIs  
- Discovered and composed by other services
- Monitored and versioned separately
"""

from fastapi import FastAPI
from typing import Dict, Any
import uvicorn

app = FastAPI(
    title="Add Service Microservice",
    description="Simple addition function as a microservice",
    version="2.0.0"
)

@app.post("/add")
async def add(a: float, b: float):
    """Add two numbers and return the result."""
    return {"result": a + b}

if __name__ == "__main__":
    print("Microservice Architecture: Starting Add Service on http://localhost:8001")
    uvicorn.run(app, host="0.0.0.0", port=8001)
# Overview

**BLUF (Bottom Line Up Front):** This demonstrates the evolution from **monolithic functions -> microservices -> autonomous orchestration**, showing how FastMCP becomes the intelligent plumbing layer that enables AI-driven service composition, planning, and execution.

**Core Innovation:** FastMCP transforms static microservice architectures into **self-orchestrating systems** that can plan, sequence, act, evaluate, and replan autonomously - turning APIs into controllable components for AI agents.

---

## Evolution Story: From Monolith to Autonomous Orchestration

### Stage 1: Monolithic Functions
- **What:** Simple functions in isolation  
- **Example:** `def add(a, b): return a + b`
- **Limitations:** Tightly coupled, no flexibility, manual orchestration

### Stage 2: Microservices  
- **What:** Functions liberated as networked services
- **Example:** FastAPI `/add` endpoint accessible via HTTP
- **Benefits:** Independent deployment, scaling, API accessibility
- **Challenge:** Still requires manual composition and orchestration

### Stage 3: Autonomous Orchestration
- **What:** FastMCP enables AI-driven microservice orchestration
- **Example:** MCP server that plans and executes multi-service workflows autonomously  
- **Revolution:** Services become **controllable tools** that AI can plan, sequence, and adapt

**The Key Insight:** FastMCP is the missing layer that turns APIs from static endpoints into **dynamic, AI-controllable components** enabling truly autonomous business process automation.

---

This repository demonstrates a comprehensive Model Context Protocol (MCP) integration with FastMCP, showcasing real-world business automation for ACME computer monitor company warranty claims and service dispatch.

---

## Evolution Demo: From Monolith to Autonomous Orchestration

**Location:** `apps/evolution/`

### Progressive Learning Path

| Stage | File | Purpose | Key Concept |
|-------|------|---------|-------------|
| 1 | `simple_add_function.py` | Basic monolithic function | Traditional programming |
| 2 | `simple_add_fastapi.py` | Function as microservice | Service liberation |
| 3 | `evolution_orchestrator_mcp.py` | AI-driven orchestration | Autonomous composition |

### Try the Evolution

```bash
# Stage 1: Simple function
python apps/evolution/simple_add_function.py

# Stage 2: Microservice (in separate terminal)
python apps/evolution/simple_add_fastapi.py
# Visit http://localhost:8001/docs

# Stage 3: Autonomous orchestration  
fastmcp run apps/evolution/evolution_orchestrator_mcp.py:mcp --transport http --port 8002
# Connect your AI client to orchestrate services automatically
```

### What This Demonstrates

1. **Function Liberation:** How simple functions become independent microservices
2. **Service Accessibility:** REST APIs enable external service composition  
3. **Intelligent Orchestration:** FastMCP adds the planning/reasoning layer
4. **Autonomous Execution:** AI can now chain services dynamically without hardcoded workflows

---

## Architecture

```mermaid
flowchart TD
    subgraph UI
        S[Streamlit Web UI<br/>AI Agent Client]
    end

    subgraph AI
        O[Ollama<br/>Local LLM Inference]
    end

    subgraph Orchestration
        M[MCP Server<br/>FastMCP v2.x<br/>Business Tools]
    end

    subgraph Automation
        N[n8n<br/>Workflow Automation]
    end

    subgraph Data
        D[(SQLite Database<br/>Customers · Products<br/>Sales · Warehouses<br/>Technicians · Cases)]
    end

    %% Primary flows
    S -->|Tool Calls JSON-RPC| M
    S -->|Structured LLM Calls| O

    %% MCP internal operations
    M --> D
    M -->|Optional HTTP Calls| N

    %% n8n integration
    N -->|HTTP Tool Calls| M

    %% Optional LLM usage from MCP
    M -.->|Optional LLM Usage| O
```
---

## Services & Technologies

### Core Components

#### 1. MCP Server  
**Location:** `apps/mcp_server/warranty_mcp_server.py`

- Framework: FastMCP v2.14  
- Transport: HTTP (production) / SSE (development)  
- Tools: 14 integrated business functions  
- Protocol: JSON-RPC 2.0 over Model Context Protocol  

#### 2. Streamlit Frontend  
**Location:** `apps/streamlit/streamlit_app.py`

- Purpose: Interactive AI agent demonstration  
- LLM Integration: Ollama `qwen3:8b` for intelligent analysis  
- Client Type: Direct HTTP client calls to MCP server  

#### 3. Evolution Demo  
**Location:** `apps/evolution/`

- Purpose: Demonstrate microservice evolution path  
- Components: Monolithic function → FastAPI service → MCP orchestration  
- Key Insight: Shows how APIs become AI-controllable tools

#### 4. n8n Workflows  
**Location:** `n8n/workflows/`

- Purpose: Production workflow automation  
- Integration: HTTP calls to MCP server  
- Pre-built: Warranty claim orchestration with tool calling  

#### 5. Ollama AI Service  
**Deployment:** Docker Compose

- Models: `qwen3:8b`, `qwen2.5vl:7b`  
- Purpose: Local LLM inference for intelligent analysis  
- Port: `11434`  

---

## MCP Tools Available

### Email Processing

- `parse_customer_email` – Extract and validate customer information  
- `get_customer_by_serial` – Customer lookup via serial number  
- `get_customer_details` – Extended customer information  
- `validate_email_format` – Email format validation  

### Product & Warranty Management

- `get_product_by_serial` – Product lookup from serial  
- `get_product_catalog` – Available product information  
- `is_product_under_warranty` – Warranty status verification  
- `calculate_repair_costs` – Repair cost estimation  
- `extend_warranty` – Warranty extension handling  

### Inventory & Logistics

- `find_nearby_warehouses_with_stock` – Warehouse proximity search  
- `check_inventory_at_warehouse` – Stock availability  
- `reserve_replacement_unit` – Inventory reservation  
- `create_shipment_label` – Shipping label generation  
- `track_shipment` – Shipment tracking  

### Technician & Scheduling

- `find_eligible_technicians` – Technician search  
- `book_technician_slot` – Appointment booking  
- `get_technician_availability` – Schedule management  

### Communication

- `draft_customer_reply` – Automated response drafting  
- `send_email_notification` – Customer notifications  
- `update_case_notes` – Case management  

### Master Orchestrator

- `orchestrate_warranty_claim_n8n` – Complete end-to-end workflow automation  

---

## Business Logic Demonstration

### Customer Journey

1. Email Receipt → Serial number extraction (LLM + regex fallback)  
2. Customer Lookup → Database query for customer history  
3. Warranty Check → Serial number verification against product database  
4. Service Planning → Technician availability and scheduling  
5. Inventory Management → Replacement unit reservation and shipping  
6. Customer Communication → Automated response drafting and delivery  

---

## Geospatial Operations

- Distance Calculations: Haversine formula for warehouse proximity  
- Location-Based Assignment: Nearest technician assignment  
- Multi-warehouse Support: Distributed inventory management  

---

## Data Model

### SQLite Database  
**Location:** `apps/mcp_server/warranty_demo.sqlite3`

- Customers: Customer accounts and contact information  
- Products: Monitor models with warranty information  
- Sales Records: Purchase history and warranty coverage  
- Warehouses: Distribution centers with stock levels  
- Technicians: Service provider availability and scheduling  

---

## AI Integration

### LLM Capabilities

- Model: Ollama `qwen3:8b` (8 billion parameters)  
- Function: Serial number extraction from customer emails  
- Fallback: Regex-based extraction when LLM fails  
- Intelligence: Different response generation based on warranty status  

---

## Use Cases Demonstrated

### 1. In-Warranty Claims

- Serial: `SN-ACME-27QHD-CH-88421`  
- Expected: Service appointment booking, replacement unit  
- Outcome: Complete workflow execution with scheduling  

### 2. Out-of-Warranty Claims

- Serial: `SN-ACME-32UHD-CH-11902`  
- Expected: Repair cost estimates, upgrade options  
- Outcome: Paid service recommendations, no scheduling  

### 3. Invalid Serial Numbers

- Serial: `BAD-SERIAL-12345`  
- Expected: Error handling with customer guidance  
- Outcome: Support documentation, alternative solutions  

---

## Production Deployment

### Docker Compose Configuration

```yaml
services:
  mcp:
    build: .
    container_name: warranty_mcp
    command:
      - fastmcp
      - run
      - apps/mcp_server/warranty_mcp_server.py:mcp
      - --transport
      - http
      - --host
      - 0.0.0.0
      - --port
      - "8000"
    environment:
      - WARRANTY_DEMO_DB=/data/warranty_demo.sqlite3
    volumes:
      - mcp_data:/data
    ports:
      - "8000:8000"

  streamlit:
    build: .
    container_name: warranty_streamlit
    command:
      - streamlit
      - run
      - apps/streamlit/streamlit_app.py
      - --server.address=0.0.0.0
      - --server.port=8501
    environment:
      - WARRANTY_DEMO_DB=/data/warranty_demo.sqlite3
      - PYTHONPATH=/app/apps/mcp_server:/app/apps/streamlit
    volumes:
      - mcp_data:/data
      - ./apps:/app/apps
    ports:
      - "8501:8501"
    depends_on:
      - mcp

  ollama:
    image: ollama/ollama:latest
    container_name: warranty_ollama
    ports:
      - "11434:11434"
    volumes:
      - ollama_data:/root/.ollama

  n8n:
    image: n8nio/n8n:latest
    container_name: warranty_n8n
    ports:
      - "5678:5678"
    volumes:
      - mcp_data:/data
````

---

## Quick Start

```bash
git clone <repository-url>
cd mcp-demo
docker-compose up -d
```

### Access Points

* Streamlit UI: [http://localhost:8501](http://localhost:8501)
* MCP Server: [http://localhost:8000/mcp](http://localhost:8000/mcp)
* Math Service: [http://localhost:8003/docs](http://localhost:8003/docs)
* Evolution Orchestrator: [http://localhost:8004/mcp](http://localhost:8004/mcp)
* n8n Workflows: [http://localhost:5678](http://localhost:5678)
* Ollama AI: [http://localhost:11434](http://localhost:11434)
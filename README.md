# Meter Telemetry Lambda

Portfolio version of an AWS Lambda backend for technician-facing smart meter tests.

This repository is sanitized and recruiter-facing. It shows the backend structure, protocol flow, and technical decisions behind a workflow that moved 600-1,000 monthly telemetry checks from a manual WhatsApp-assisted process into a web app used directly by field technicians.

## Problem

Field technicians needed to confirm whether electrical meters were connected correctly to the network. The previous workflow required a human operator to run checks manually while coordinating with technicians over WhatsApp.

The goal was to expose the test as a self-service web workflow:

```text
Technician web app -> AWS Lambda -> TCP socket -> DLMS meter -> PostgreSQL
```

## Impact

- Saved roughly 300 hours per month in manual test coordination.
- Supported 600-1,000 meter connection tests per month.
- Returned structured electrical readings such as serial number, voltage, current, and phase angles.
- Persisted test outcomes for follow-up, QA, and operations visibility.

## Architecture

```mermaid
flowchart LR
    A[Technician app] --> B[JSON request]
    B --> C[AWS Lambda handler]
    C --> D[DLMS service]
    D --> E[TCP/IP meter connection]
    D --> F[OBIS value parser]
    F --> G[PostgreSQL meter_readings]
    F --> H[Optional phasor diagram upload]
```

## Technical Decisions

- Used AWS Lambda to keep the backend event-driven and easy to call from a lightweight frontend.
- Used the Gurux DLMS client to handle protocol-level request generation.
- Kept meter-brand configuration separate so Microstar and Inhemeter devices could share one service interface.
- Stored readings in PostgreSQL so operations could review test history instead of relying on chat screenshots.
- Treated this public version as readable-first: it documents the production approach without exposing real network endpoints, credentials, or private deployment details.

## Repository Structure

```text
.
├── handler.py
├── Dockerfile
├── requirements.txt
├── setup.py
└── tm_backend/
    ├── config/
    │   ├── db.py
    │   └── service_config.py
    └── funciones/
        └── meter_reading_service.py
```

## Simulated Request Payload

```json
{
  "brand": "MICROSTAR",
  "ip": "192.0.2.10",
  "serial": "MS-784219",
  "meter_factor": "1",
  "client_number": "CLIENT-001",
  "generate_diagram": true
}
```

## Setup Notes

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Fill `.env` with local or test values. The public repository does not include real meter endpoints, database credentials, or production secrets.

## What Is Anonymized

- Meter IPs and serials are examples.
- Database and upload credentials are placeholders.
- Company-specific deployment paths were removed.
- The original frontend is not included; the portfolio website contains a simulated demo.

## What I Would Improve Next

- Add a small mock DLMS server for local integration testing.
- Add pytest coverage around parsing, error handling, and database payload shaping.
- Split protocol parsing and persistence into clearer service boundaries.
- Add structured observability for connection failures by meter brand and region.

Portfolio: https://portfolio-david-sma-projects.vercel.app

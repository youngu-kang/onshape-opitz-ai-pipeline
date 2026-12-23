# Onshape-to-OPITZ AI Classification Pipeline

An automated, reproducible Python pipeline that extracts geometric data from 3D CAD models in **Onshape** via the REST API and uses a generative AI model (**Gemini API**) to classify rotational parts into **OPITZ manufacturing form codes** under a human-in-the-loop verification workflow.

Developed as part of the *Advanced Production System Design (CO-581-B)* course at Constructor University Bremen (Fall 2026).

---

## 📌 Overview

Traditional Computer-Aided Process Planning (CAPP) relies heavily on manual interpretation of 2D engineering drawings to assign group technology codes such as OPITZ. This project bridges CAD and AI by:
1. Retrieving structured geometric and feature metadata directly from an authorized Onshape document.
2. Transforming extracted data into a standardized, machine-readable JSON manifest.
3. Querying a generative AI engine with explicit OPITZ rule sets and labeled examples to propose digit-by-digit form codes (`d1–d5`).
4. Auditing AI outputs against a frozen human baseline and conducting geometric sensitivity tests.

---

## 🛠️ Tech Stack

- **CAD Platform:** Onshape (Parametric 3D Modeling & REST API)
- **Programming Language:** Python 3.x
- **Libraries:** `requests`, `json`, `os`, `python-dotenv`
- **AI Engine:** Google Gemini API (contextual prompting with structured rule sets)
- **Manufacturing Standard:** OPITZ Classification System (Form Code `d1–d5`)

---

## 🏗️ Workflow Architecture

```text
Onshape 3D CAD Model (APSD-LATHE)
        │
        ▼  (Onshape REST API / Python)
Structured Feature Manifest (JSON)
        │
        ▼  (Gemini API + OPITZ Rules & Few-Shot Examples)
Initial AI OPITZ Code Proposal (d1–d5)
        │
        ▼  (Human-in-the-Loop Verification & Sensitivity Test)
Final Verified Code & Audit Log

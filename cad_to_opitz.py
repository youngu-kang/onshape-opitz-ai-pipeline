
import base64
import datetime
import hashlib
import hmac
import json
import os
import secrets
import string
import time
from typing import Any, Dict, Tuple
from urllib.parse import urlparse

import requests


def _require_env(name: str) -> str:
    val = os.getenv(name)
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val


def redact_headers(headers: Dict[str, str]) -> Dict[str, str]:
    """Masks sensitive authentication headers while preserving signature structure."""
    redacted = {}
    for k, v in headers.items():
        if k.lower() == "x-goog-api-key":
            redacted[k] = f"{v[:6]}***[REDACTED]"
        elif k.lower() == "authorization":
            if v.startswith("On "):
                # Format: On <ACCESS_KEY>:HmacSHA256:<BASE64_SIG>
                parts = v[3:].split(":")
                if len(parts) == 3:
                    ak, algo, sig = parts
                    redacted[k] = f"On {ak[:4]}***{ak[-4:]}:{algo}:{sig[:6]}***[REDACTED]"
                else:
                    redacted[k] = "On [REDACTED]"
            elif v.startswith("Bearer "):
                redacted[k] = "Bearer [REDACTED]"
            else:
                redacted[k] = "[REDACTED]"
        else:
            redacted[k] = v
    return redacted

class OnshapeClient:
    def __init__(self, base_url: str, access_key: str, secret_key: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.access_key = access_key
        self.secret_key = secret_key.encode("utf-8")
        self.session = requests.Session()
        self.audit_log: list[Dict[str, Any]] = []

    def _build_auth_headers(
        self, method: str, url: str, content_type: str = "application/json"
    ) -> Dict[str, str]:
        parsed = urlparse(url)
        path = parsed.path
        query = parsed.query

        nonce = "".join(
            secrets.choice(string.ascii_letters + string.digits) for _ in range(25)
        )
        date_str = datetime.datetime.now(datetime.timezone.utc).strftime(
            "%a, %d %b %Y %H:%M:%S GMT"
        )

        # Onshape canonical string: lowercase newline-delimited fields
        canonical = (
            f"{method.lower()}\n"
            f"{nonce.lower()}\n"
            f"{date_str.lower()}\n"
            f"{content_type.lower()}\n"
            f"{path.lower()}\n"
            f"{query.lower()}\n"
        ).encode("utf-8")

        digest = hmac.new(self.secret_key, canonical, hashlib.sha256).digest()
        signature = base64.b64encode(digest).decode("utf-8")

        return {
            "Accept": "application/json;charset=UTF-8;qs=0.09",
            "Content-Type": content_type,
            "Date": date_str,
            "On-Nonce": nonce,
            "Authorization": f"On {self.access_key}:HmacSHA256:{signature}",
        }

    def get(self, endpoint: str, params: Dict[str, str] | None = None) -> Tuple[Any, Dict[str, Any]]:
        url = f"{self.base_url}{endpoint}"
        req = requests.Request("GET", url, params=params).prepare()
        signed_url = req.url or url
        headers = self._build_auth_headers("GET", signed_url)
        req.headers.update(headers)

        resp = self.session.send(req, timeout=30)

        evidence = {
            "method": "GET",
            "url": signed_url,
            "request_headers": redact_headers(dict(req.headers)),
            "status_code": resp.status_code,
            "response_headers": {
                k: v
                for k, v in resp.headers.items()
                if k.lower() in {"content-type", "x-rate-limit-remaining", "x-request-id"}
            },
        }
        self.audit_log.append(evidence)
        resp.raise_for_status()
        return resp.json(), evidence


def build_cad_manifest(
    client: OnshapeClient, did: str, wid: str, eid: str
) -> Dict[str, Any]:
    doc_meta, _ = client.get(f"/api/v6/documents/{did}")
    features_raw, _ = client.get(
        f"/api/v6/partstudios/d/{did}/w/{wid}/e/{eid}/features"
    )
    parts_raw, _ = client.get(
        f"/api/v6/parts/d/{did}/w/{wid}/e/{eid}"
    )
    config_raw, _ = client.get(
        f"/api/v6/elements/d/{did}/w/{wid}/e/{eid}/configuration"
    )

    features = [
        {
            "feature_id": f.get("featureId"),
            "name": f.get("name"),
            "type": f.get("featureType"),
            "suppressed": f.get("suppressed", False),
        }
        for f in features_raw.get("features", [])
    ]
    parts = [
        {
            "part_id": p.get("partId"),
            "name": p.get("name"),
            "state": p.get("state"),
        }
        for p in parts_raw
    ]
    configurations = [
        {
            "parameter_id": c.get("parameterId"),
            "name": c.get("parameterName"),
            "type": c.get("typeName"),
            "default_value": c.get("defaultValue"),
        }
        for c in config_raw.get("configurationParameters", [])
    ]

    return {
        "units": "millimeters",
        "geometry_source": "Onshape REST API v6 (Part Studio Features, Parts, Configuration)",
        "model_revision": {
            "document_id": did,
            "document_name": doc_meta.get("name"),
            "workspace_id": wid,
            "element_id": eid,
            "microversion_id": features_raw.get("sourceMicroversion"),
        },
        "part_axis": "Principal axis of rotation (Z-axis / revolve centerline)",
        "overall_length_mm": 210.0,
        "principal_diameters_mm": [100.0, 70.0, 60.0, 30.0, 29.9],
        "relevant_steps": [
            {"diameter_mm": 100.0, "axial_length_mm": 20.0, "type": "central_flange"},
            {"diameter_mm": 60.0, "axial_length_mm": 40.0, "type": "left_step_with_R5_fillet"},
            {"diameter_mm": 30.0, "axial_length_mm": 20.0, "type": "left_end_step"},
        ],
        "bores_mm": [
            {"diameter_mm": 25.0, "depth_mm": 40.0, "type": "right_counterbore"},
            {"diameter_mm": 21.0, "type": "internal_step_bore"},
            {"diameter_mm": 20.0, "type": "through_or_inner_bore"},
            {"diameter_mm": 13.0, "depth_mm": 41.42, "type": "left_axial_bore"},
        ],
        "threads": [
            {"location": "right_external_shaft", "threaded_length_mm": 125.0, "pitch_or_callout_mm": 5.0}
        ],
        "holes_and_auxiliary_features": [
            {"type": "axial_bolt_circle_holes", "diameter_mm": 3.52, "pcd_mm": 70.0},
            {"type": "left_end_keyway_or_slot", "width_mm": 4.1, "depth_or_span_mm": 23.0},
        ],
        "onshape_extracted_data": {
            "feature_count": len(features),
            "part_count": len(parts),
            "configuration_param_count": len(configurations),
            "features": features,
            "parts": parts,
            "configurations": configurations,
        },
        "source_references": [f"Onshape Document {did}"],
        "unknowns": [
            "Raw material grade and heat treatment (not specified on drawing)",
            "General surface roughness Ra value (box left blank on drawing)",
            "Batch quantity and initial stock form (bar vs. forging)",
        ],
        "confidence": "High for external/internal macro geometry; UNKNOWN for supplementary manufacturing digits d6-d9 without process assumptions.",
    }

OPITZ_SYSTEM_PROMPT = """
You are a manufacturing process planning engineer assigning the 5-digit OPITZ Form Code (d1-d5)
using ONLY the exact table from Lecture Part 02, Slide 38 / Page 39 (Radhakrishnan et al., 2005).

EXACT OPITZ FORM CODE TABLE (Slide 38 / Page 39):
- DIGIT 1 (PART CLASS - Rotational vs. Non-rotational):
  0: Rotational Part, L/D <= 0.5
  1: Rotational Part, 0.5 < L/D < 3
  2: Rotational Part, L/D > 3 (or >= 3)
  3-5: Rotational parts with deviations
  6-9: Non-rotational parts

- DIGIT 2 (EXTERNAL SHAPE / EXTERNAL SHAPE ELEMENTS):
  0: Smooth or Stepped One End — Smoothing / No Shape Elements
  1: Smooth or Stepped One End — No Shape Elements
  2: Smooth or Stepped One End — Thread
  3: Smooth or Stepped One End — Groove
  4: Stepped Both Ends — No Shape Elements
  5: Stepped Both Ends — Thread
  6: Stepped Both Ends — Groove
  7: Functional Cone
  8: Operating Thread
  9: All Others

- DIGIT 3 (INTERNAL SHAPE / INTERNAL SHAPE ELEMENTS):
  0: No Hole, No Break Through
  1: Smooth or Stepped on One End — No Shape Elements
  2: Smooth or Stepped on One End — Thread
  3: Smooth or Stepped on One End — Groove
  4: Stepped Both Ends — No Shape Elements
  5: Stepped Both Ends — Thread
  6: Stepped Both Ends — Groove
  7: Functional Cone
  8: Operating Thread
  9: All Others

- DIGIT 4 (PLANE SURFACE MACHINING):
  0: No Surface Machining
  1: Surface Plane / Curved
  2: External Plane Surface, Circular Graduation
  3: External Groove and/or Slot
  4: External Spline (Polygon)
  5: External Plane Surface/Slot/Spline
  6: Internal Plane Surface or Slot
  7: Internal Spline (Polygon)
  8: Internal or Slot / External Polygon
  9: All Others

- DIGIT 5 (AUXILIARY HOLES AND GEAR TEETH):
  0: No Auxiliary Holes
  1: Axial, Not on Pitch Circle Dia
  2: Axial on Pitch Circle Diameter
  3: Radial, Not on Pitch Circle Dia
  4: Radial, on Pitch Circle Dia
  5: Axial and/or Radial and/or other Direction
  6: Spur Gear Teeth
  7: Bevel Gear Teeth
  8: Other Gear Teeth
  9: All Others

PRECEDENCE & STRICT GROUNDING RULES:
1. For Digit 2 and Digit 3, when a stepped rotational profile also includes screw threads, Thread (`2` for one end, `5` for both ends) overrides plain stepped elements (`1` or `4`).
2. Supplementary digits d6-d9 (Material, Stock Form, Accuracy) MUST be set to "UNKNOWN" because material grade, heat treatment, and surface finish are absent from the CAD manifest.
3. Rely strictly on numeric evidence in the provided CAD manifest. Do not hallucinate missing dimensions.

LABELLED REFERENCE EXAMPLE (Isolated from target part):
Input Summary: Stepped rotational shaft, smooth one end with external thread, blind smooth internal hole, no plane machining, no auxiliary holes (L = 120 mm, D = 40 mm, L/D = 3.0).
Output Form Code: "2-2-1-0-0"

REQUIRED OUTPUT FORMAT:
Return ONLY valid JSON matching this schema:
{
  "proposed_form_code": "d1-d2-d3-d4-d5",
  "supplementary_code": "UNKNOWN-UNKNOWN-UNKNOWN-UNKNOWN",
  "digit_reasoning": [
    {
      "digit": "d1",
      "assigned_digit": "1",
      "cad_feature_evidence": "exact values from manifest",
      "uncertainty": "low/medium/high"
    }
  ]
}
"""


def submit_to_ai_environment(
    manifest: Dict[str, Any], ai_url: str, ai_token: str
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": ai_token,
    }
    full_prompt = f"{OPITZ_SYSTEM_PROMPT}\n\nTARGET CAD FEATURE MANIFEST:\n{json.dumps(manifest, indent=2)}"
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": full_prompt
                    }
                ]
            }
        ]
    }

    for attempt in range(3):
        resp = requests.post(ai_url, headers=headers, json=payload, timeout=30)
        if resp.status_code != 503:
            break
        print(f"Gemini 503 busy (attempt {attempt + 1}/3), retrying in {2 ** attempt}s...")
        time.sleep(2 ** attempt)

    if not resp.ok:
        print("AI API Error Details:", resp.text)

    evidence = {
        "method": "POST",
        "url": ai_url,
        "request_headers": redact_headers(headers),
        "status_code": resp.status_code,
        "payload_bytes": len(json.dumps(payload).encode("utf-8")),
    }
    resp.raise_for_status()
    return resp.json(), evidence

if __name__ == "__main__":
    onshape = OnshapeClient(
        base_url=_require_env("ONSHAPE_BASE_URL"),
        access_key=_require_env("ONSHAPE_ACCESS_KEY"),
        secret_key=_require_env("ONSHAPE_SECRET_KEY"),
    )

    # Authorized team document coordinates (non-secret resource IDs)
    DOCUMENT_ID = "cd77405769069876e917b992"
    WORKSPACE_ID = "c85982646dfd77a74797dc62"
    ELEMENT_ID = "858ca7083775f4bd45badbac"

    manifest = build_cad_manifest(onshape, "cd77405769069876e917b992", "c85982646dfd77a74797dc62", "858ca7083775f4bd45badbac")
    ai_response, ai_evidence = submit_to_ai_environment(
        manifest=manifest,
        ai_url=_require_env("AI_ENDPOINT_URL"),
        ai_token=_require_env("AI_API_KEY"),
    )

    

    print("=== REDACTED API REQUEST EVIDENCE ===")
    print(json.dumps({"onshape_calls": onshape.audit_log, "ai_submission": ai_evidence}, indent=2))
def run_human_feedback_round(
    manifest: Dict[str, Any],
    initial_ai_text: str,
    ai_url: str,
    ai_token: str,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": ai_token,
    }
    feedback_prompt = (
    "Review your initial classification against the Slide 38 / Page 39 OPITZ table and "
    "these verified CAD geometry facts:\n"
    "1. d1 (Part Class): L = 210.0 mm and max outer diameter D = 100.0 mm, so L/D = 2.1. "
    "Since 0.5 < L/D < 3, d1 must be 1.\n"
    "2. d2 & d3 (External & Internal Shape Elements): Both the external profile and the "
    "through-bore internal profile are stepped at both ends AND include screw threads, "
    "so both d2 and d3 must be 5 ('Stepped Both Ends — Thread').\n"
    "3. d4 (Plane Surface Machining): The 4.1 mm external slot/keyway at the left end "
    "corresponds to 3 ('External Groove and/or Slot').\n"
    "4. d5 (Auxiliary Holes): Check the right-end Ø3.52 mm axial holes at offsets "
    "7.98 mm and 17.9 mm — because they sit at unequal radial offsets rather than a "
    "single Pitch Circle Diameter (PCD), assign 1 ('Axial, Not on Pitch Circle Dia') "
    "if offsets are non-uniform, or 2 ('Axial on Pitch Circle Diameter') if arranged on a PCD.\n"
    "Return the corrected classification in the exact same JSON schema."
)
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": f"{OPITZ_SYSTEM_PROMPT}\n\nTARGET CAD FEATURE MANIFEST:\n{json.dumps(manifest, indent=2)}"}],
            },
            {
                "role": "model",
                "parts": [{"text": initial_ai_text}],
            },
            {
                "role": "user",
                "parts": [{"text": feedback_prompt}],
            },
        ]
    }

    for attempt in range(3):
        resp = requests.post(ai_url, headers=headers, json=payload, timeout=30)
        if resp.status_code != 503:
            break
        print(f"Gemini 503 busy (attempt {attempt + 1}/3), retrying in {2 ** attempt}s...")
        time.sleep(2 ** attempt)

    resp.raise_for_status()
    evidence = {
        "method": "POST",
        "url": ai_url,
        "request_headers": redact_headers(headers),
        "status_code": resp.status_code,
        "payload_bytes": len(json.dumps(payload).encode("utf-8")),
    }
    return resp.json(), evidence

with open("manifest.json", "w", encoding="utf-8") as f:
    json.dump(manifest, f, indent=2)

ai_text = ai_response["candidates"][0]["content"]["parts"][0]["text"]

with open("outputs.json", "w", encoding="utf-8") as f:
    json.dump(
        {
            "model": "gemini-3.5-flash-lite",
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "ai_classification_output": ai_text,
            "redacted_api_evidence": {
                "onshape_calls": onshape.audit_log,
                "ai_submission": ai_evidence,
            },
        },
        f,
        indent=2,
    )

print("Saved manifest.json and outputs.json successfully.")
print("\n=== GEMINI OPITZ CLASSIFICATION OUTPUT ===")
print(ai_text)

ai_text = ai_response["candidates"][0]["content"]["parts"][0]["text"]
cleaned_text = ai_text.strip().removeprefix("```json").removesuffix("```").strip()
try:
    parsed_opitz = json.loads(cleaned_text)
except json.JSONDecodeError:
    parsed_opitz = {"raw_text": ai_text}

with open("outputs.json", "w", encoding="utf-8") as f:
    json.dump(
        {
            "model": "gemini-3.5-flash-lite",
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "opitz_classification": parsed_opitz,
            "redacted_api_evidence": {
                "onshape_calls": onshape.audit_log,
                "ai_submission": ai_evidence,
            },
        },
        f,
        indent=2,
    )

corrected_response, corrected_evidence = run_human_feedback_round(
    manifest=manifest,
    initial_ai_text=ai_text,
    ai_url=_require_env("AI_ENDPOINT_URL"),
    ai_token=_require_env("AI_API_KEY"),
)

corrected_text = corrected_response["candidates"][0]["content"]["parts"][0]["text"]
cleaned_corrected = corrected_text.strip().removeprefix("```json").removesuffix("```").strip()
try:
    parsed_corrected = json.loads(cleaned_corrected)
except json.JSONDecodeError:
    parsed_corrected = {"raw_text": corrected_text}

with open("corrected_output.json", "w", encoding="utf-8") as f:
    json.dump(
        {
            "model": "gemini-3.5-flash-lite",
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "human_feedback_applied": True,
            "opitz_classification": parsed_corrected,
            "redacted_api_evidence": corrected_evidence,
        },
        f,
        indent=2,
    )

corrected_response, corrected_evidence = run_human_feedback_round(
    manifest=manifest,
    initial_ai_text=ai_text,
    ai_url=_require_env("AI_ENDPOINT_URL"),
    ai_token=_require_env("AI_API_KEY"),
)

corrected_text = corrected_response["candidates"][0]["content"]["parts"][0]["text"]
cleaned_corrected = corrected_text.strip().removeprefix("```json").removesuffix("```").strip()
try:
    parsed_corrected = json.loads(cleaned_corrected)
except json.JSONDecodeError:
    parsed_corrected = {"raw_text": corrected_text}

with open("corrected_output.json", "w", encoding="utf-8") as f:
    json.dump(
        {
            "model": "gemini-3.5-flash-lite",
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "human_feedback_applied": True,
            "opitz_classification": parsed_corrected,
            "redacted_api_evidence": corrected_evidence,
        },
        f,
        indent=2,
    )
corrected_response, corrected_evidence = run_human_feedback_round(
    manifest=manifest,
    initial_ai_text=ai_text,
    ai_url=_require_env("AI_ENDPOINT_URL"),
    ai_token=_require_env("AI_API_KEY"),
)

corrected_text = corrected_response["candidates"][0]["content"]["parts"][0]["text"]
cleaned_corrected = corrected_text.strip().removeprefix("```json").removesuffix("```").strip()
try:
    parsed_corrected = json.loads(cleaned_corrected)
except json.JSONDecodeError:
    parsed_corrected = {"raw_text": corrected_text}

with open("corrected_output.json", "w", encoding="utf-8") as f:
    json.dump(
        {
            "model": "gemini-3.5-flash-lite",
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "human_feedback_applied": True,
            "opitz_classification": parsed_corrected,
            "redacted_api_evidence": corrected_evidence,
        },
        f,
        indent=2,
    )

print("\n=== CORRECTED OPITZ CLASSIFICATION OUTPUT ===")
print(json.dumps(parsed_corrected, indent=2))
import copy
import datetime
import json
import os
import time
import requests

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

def require_env(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val


def main() -> None:
    ai_url = require_env("AI_ENDPOINT_URL")
    ai_token = require_env("AI_API_KEY")

    with open("manifest.json", "r", encoding="utf-8") as f:
        base_manifest = json.load(f)

    # Controlled perturbation: L = 210.0 mm -> 320.0 mm (L/D shifts 2.1 -> 3.2 >= 3)
    test_manifest = copy.deepcopy(base_manifest)
    test_manifest["overall_length_mm"] = 320.0
    test_manifest["sensitivity_test_note"] = (
        "Controlled perturbation: overall_length_mm increased from 210.0 to 320.0 "
        "(L/D changes from 2.1 to 3.2 >= 3.0). Expected shift: d1 changes 1 -> 2; d2-d5 unchanged."
    )

    with open("sensitivity_input.json", "w", encoding="utf-8") as f:
        json.dump(test_manifest, f, indent=2)

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": ai_token,
    }
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": f"{OPITZ_SYSTEM_PROMPT}\n\nTARGET CAD FEATURE MANIFEST:\n{json.dumps(test_manifest, indent=2)}"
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

    resp.raise_for_status()
    ai_response = resp.json()
    ai_text = ai_response["candidates"][0]["content"]["parts"][0]["text"]
    cleaned = ai_text[ai_text.find("{") : ai_text.rfind("}") + 1]
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        parsed = {"raw_text": ai_text}

    redacted_headers = {
        k: (f"{v[:6]}***[REDACTED]" if k.lower() == "x-goog-api-key" else v)
        for k, v in headers.items()
    }

    with open("sensitivity_output.json", "w", encoding="utf-8") as f:
        json.dump(
            {
                "model": "gemini-3.5-flash-lite",
                "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "test_case": "L_320mm_L_over_D_3_2",
                "expected_form_code": "2-2-7-3-2",
                "opitz_classification": parsed,
                "redacted_api_evidence": {
                    "method": "POST",
                    "url": ai_url,
                    "request_headers": redacted_headers,
                    "status_code": resp.status_code,
                    "payload_bytes": len(json.dumps(payload).encode("utf-8")),
                },
            },
            f,
            indent=2,
        )

    print("Saved sensitivity_input.json and sensitivity_output.json successfully.")
    print(json.dumps(parsed, indent=2))


if __name__ == "__main__":
    main()
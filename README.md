# onshape-opitz-ai-pipeline

Python script that pulls part geometry and metadata from Onshape via the REST API, converts it into a structured JSON manifest, and uses the Gemini API to propose 5-digit OPITZ form codes (`d1-d5`).

## How it works
1. `cad_to_opitz.py` fetches part studio features and metadata from Onshape and combines them with verified drawing dimensions (`manifest.json`).
2. Sends the manifest along with the OPITZ rules to Gemini API (`outputs.json`).
3. Runs a follow-up human feedback round to fix misclassified digits (`corrected_output.json`).
4. `run_sensitivity.py` tests how the code responds when part length is increased from 210 mm to 320 mm (`L/D`: 2.1 -> 3.2).

## Results (APSD-LATHE)
- **Manual baseline:** `1-5-5-3-2`
- **AI initial output:** `1-5-4-5-2` (3/5 digits matched; missed internal thread precedence on `d3` and over-generalized the slot on `d4`)
- **After human feedback:** `1-5-5-3-2` (5/5 matched)
- **Sensitivity test (`L = 320 mm`):** `d1` shifted from `1` to `2` as expected.

## Files
- `cad_to_opitz.py` - Main pipeline (Onshape API + Gemini API + feedback round)
- `run_sensitivity.py` - Sensitivity test script
- `manifest.json` - Extracted CAD feature manifest
- `outputs.json` - Initial AI classification output (API keys redacted)
- `corrected_output.json` - Output after human feedback
- `sensitivity_input.json` / `sensitivity_output.json` - Test case data

## Setup
Set the required environment variables before running (credentials are not included in this repo):
- `ONSHAPE_BASE_URL`
- `ONSHAPE_ACCESS_KEY`
- `ONSHAPE_SECRET_KEY`
- `AI_ENDPOINT_URL`
- `AI_API_KEY`

Then run:
```bash
python cad_to_opitz.py
python run_sensitivity.py

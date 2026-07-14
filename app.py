#!/usr/bin/env python3
"""
KMU Matching-Engine HTTP Server
Deployed auf Railway für Softr Integration
"""

from flask import Flask, request, jsonify
import pandas as pd
import requests
import sys
from typing import Dict, List, Tuple, Optional
import os

app = Flask(__name__)

# ============================================================================
# KONFIGURATION
# ============================================================================

CSV_PATH = "01_Methoden_Matching-Grid view.csv"

# Airtable-Konfiguration (Werte kommen aus Railway Environment Variables,
# NIEMALS hier im Code hardcoden)
AIRTABLE_TOKEN = os.environ.get("AIRTABLE_TOKEN")
AIRTABLE_BASE_ID = os.environ.get("AIRTABLE_BASE_ID", "appyOMpwsiIQI4IMU")
AIRTABLE_TABLE_NAME = os.environ.get("AIRTABLE_TABLE_NAME", "03_Nutzereingaben_Canvas")
AIRTABLE_API_URL = f"https://api.airtable.com/v0/{AIRTABLE_BASE_ID}/{AIRTABLE_TABLE_NAME}"

DIMENSIONS = [
    "Kundendimension",
    "Nutzendimension",
    "Finanzdimension",
    "Wertschöpfungsdimension",
    "Marktdimension",
]

CRITERIA = ["Kriterium 1", "Kriterium 2", "Kriterium 3",
            "Kriterium 4", "Kriterium 5", "Kriterium 6",
            "Kriterium 7", "Kriterium 8"]

# ============================================================================
# CSV LADEN (beim Start)
# ============================================================================

print("⏳ Loading CSV...")
try:
    METHODS_DF = pd.read_csv(CSV_PATH)
    print(f"✅ CSV loaded: {len(METHODS_DF)} methods")
except FileNotFoundError:
    print(f"❌ CSV not found: {CSV_PATH}")
    print(f"   Current directory: {os.getcwd()}")
    METHODS_DF = None

# ============================================================================
# SCORING-FUNKTION (aus matching_engine.py)
# ============================================================================

def calculate_score(interview_answers: Dict, method_row: pd.Series) -> float:
    """Berechnet Score für eine Methode."""

    score = 50

    # Budget
    budget = interview_answers.get("budget", "Mittel")
    if budget == "Hoch":
        score += 15
    elif budget == "Mittel":
        score += 8
    else:
        score -= 5

    # Oekosystem
    ecosystem = interview_answers.get("ecosystem", "Nein")
    try:
        has_market_dim = method_row.get("Marktdimension", 0) == 1 or \
                        str(method_row.get("Marktdimension", "")).lower() == "ja"
    except:
        has_market_dim = False

    if ecosystem == "Ja":
        if has_market_dim:
            score += 12
    else:
        try:
            has_customer_dim = method_row.get("Kundendimension", 0) == 1 or \
                              str(method_row.get("Kundendimension", "")).lower() == "ja"
            has_value_dim = method_row.get("Nutzendimension", 0) == 1 or \
                           str(method_row.get("Nutzendimension", "")).lower() == "ja"
        except:
            has_customer_dim = False
            has_value_dim = False

        if has_customer_dim or has_value_dim:
            score += 10

    # Pain Point
    pain = interview_answers.get("pain", "")
    pain_criteria_map = {
        "Manuelle Prozesse": ["Kriterium 1", "Kriterium 3"],
        "Kein digitaler Vertrieb": ["Kriterium 6", "Kriterium 4"],
        "Fehlende Kundendaten": ["Kriterium 4", "Kriterium 6"],
        "Skalierung stockt": ["Kriterium 4", "Kriterium 5"],
    }

    relevant_criteria = pain_criteria_map.get(pain, [])
    for criterion in relevant_criteria:
        try:
            criterion_value = method_row.get(criterion, 0)
            if pd.notna(criterion_value):
                try:
                    criterion_value = float(criterion_value)
                except:
                    criterion_value = 0
                score += criterion_value * 12
        except:
            pass

    # Dimensionen
    dimension_scores = []
    for dim in DIMENSIONS:
        try:
            dim_value = method_row.get(dim, 0)
            if isinstance(dim_value, str):
                if dim_value.lower() in ["ja", "true", "1"]:
                    dimension_scores.append(1.0)
                else:
                    dimension_scores.append(0.0)
            else:
                dimension_scores.append(float(dim_value) if pd.notna(dim_value) else 0)
        except:
            dimension_scores.append(0)

    if dimension_scores:
        dimension_avg = sum(dimension_scores) / len(dimension_scores)
        score += dimension_avg * 15

    # Kriterien
    criteria_scores = []
    for criterion in CRITERIA:
        try:
            c_value = method_row.get(criterion, 0)
            if pd.notna(c_value):
                criteria_scores.append(float(c_value))
            else:
                criteria_scores.append(0)
        except:
            criteria_scores.append(0)

    if criteria_scores:
        criteria_avg = sum(criteria_scores) / len(criteria_scores)
        score += criteria_avg * 20

    score = max(0, min(100, score))
    return round(score, 2)

def rank_methods(interview_answers: Dict, top_n: int = 3) -> List[Tuple[str, str, float]]:
    """Rankt alle Methoden."""

    if METHODS_DF is None:
        return []

    scores = []

    for idx, row in METHODS_DF.iterrows():
        try:
            method_name = row.get("Bezeichnung", f"Methode {idx}")
            method_id = f"M{idx+1:03d}"

            score = calculate_score(interview_answers, row)
            scores.append((method_id, method_name, score))
        except:
            continue

    scores.sort(key=lambda x: x[2], reverse=True)
    return scores[:top_n]

# ============================================================================
# AIRTABLE INTEGRATION
# ============================================================================

def find_record_by_canvas_id(canvas_id: str) -> Optional[str]:
    """Sucht den Airtable Record mit passendem canvas_id-Feld.
    Gibt die interne Airtable Record-ID (recXXXXXXXXXXXXXX) zurück, oder None."""

    if not AIRTABLE_TOKEN:
        print("⚠️ AIRTABLE_TOKEN nicht gesetzt, überspringe Airtable-Lookup")
        return None

    headers = {"Authorization": f"Bearer {AIRTABLE_TOKEN}"}
    params = {
        "filterByFormula": f"{{canvas_id}} = '{canvas_id}'",
        "maxRecords": 1
    }

    try:
        resp = requests.get(AIRTABLE_API_URL, headers=headers, params=params, timeout=10)
        resp.raise_for_status()
        records = resp.json().get("records", [])
        if records:
            return records[0]["id"]
        print(f"⚠️ Kein Airtable-Record mit canvas_id='{canvas_id}' gefunden")
        return None
    except requests.exceptions.RequestException as e:
        print(f"❌ Airtable-Lookup fehlgeschlagen: {e}")
        return None


def update_airtable_record(record_id: str, methode_id: str, methode_name: str) -> bool:
    """Aktualisiert methode_id und methode_name im gegebenen Airtable-Record."""

    if not AIRTABLE_TOKEN:
        print("⚠️ AIRTABLE_TOKEN nicht gesetzt, überspringe Airtable-Update")
        return False

    headers = {
        "Authorization": f"Bearer {AIRTABLE_TOKEN}",
        "Content-Type": "application/json"
    }
    payload = {
        "fields": {
            "methode_id": methode_id,
            "methode_name": methode_name
        }
    }

    try:
        resp = requests.patch(
            f"{AIRTABLE_API_URL}/{record_id}",
            headers=headers,
            json=payload,
            timeout=10
        )
        resp.raise_for_status()
        return True
    except requests.exceptions.RequestException as e:
        print(f"❌ Airtable-Update fehlgeschlagen: {e}")
        return False


# ============================================================================
# FLASK ENDPOINTS
# ============================================================================

@app.route("/", methods=["GET"])
def home():
    """Health check endpoint."""
    return jsonify({
        "status": "ok",
        "message": "KMU Matching-Engine API",
        "version": "1.0",
        "methods_loaded": len(METHODS_DF) if METHODS_DF is not None else 0
    })

@app.route("/match", methods=["POST"])
def match():
    """
    Matching endpoint.

    Input JSON:
    {
        "budget": "Gering|Mittel|Hoch",
        "ecosystem": "Ja|Nein",
        "pain": "Manuelle Prozesse|Kein digitaler Vertrieb|Fehlende Kundendaten|Skalierung stockt",
        "canvas_id": "optional - falls gesetzt, wird der passende Airtable-Record aktualisiert"
    }

    Output:
    {
        "success": true,
        "top_methods": [
            {"rank": 1, "method_id": "M001", "method_name": "...", "score": 85.5},
            ...
        ],
        "airtable_updated": true/false   // nur relevant wenn canvas_id mitgeschickt wurde
    }
    """

    try:
        data = request.get_json()

        if not data:
            return jsonify({"success": False, "error": "No JSON data provided"}), 400

        # Validierung
        budget = data.get("budget", "Mittel")
        ecosystem = data.get("ecosystem", "Nein")
        pain = data.get("pain", "")

        if budget not in ["Gering", "Mittel", "Hoch"]:
            return jsonify({"success": False, "error": "Invalid budget"}), 400

        if ecosystem not in ["Ja", "Nein"]:
            return jsonify({"success": False, "error": "Invalid ecosystem"}), 400

        # Matching
        interview_answers = {
            "budget": budget,
            "ecosystem": ecosystem,
            "pain": pain
        }

        top_methods = rank_methods(interview_answers, top_n=5)

        if not top_methods:
            return jsonify({"success": False, "error": "No methods found"}), 500

        result = {
            "success": True,
            "top_methods": [
                {
                    "rank": rank,
                    "method_id": method_id,
                    "method_name": method_name,
                    "score": score
                }
                for rank, (method_id, method_name, score) in enumerate(top_methods, 1)
            ]
        }

        # Optional: bestehenden Airtable-Record aktualisieren, wenn canvas_id mitgeschickt wurde
        canvas_id = data.get("canvas_id")
        if canvas_id:
            top_method_id, top_method_name, _ = top_methods[0]
            record_id = find_record_by_canvas_id(canvas_id)
            if record_id:
                result["airtable_updated"] = update_airtable_record(
                    record_id, top_method_id, top_method_name
                )
            else:
                result["airtable_updated"] = False
                result["airtable_error"] = f"Kein Record mit canvas_id='{canvas_id}' gefunden"

        return jsonify(result), 200

    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/test", methods=["GET"])
def test():
    """Test endpoint mit vordefiniertem Input."""

    test_input = {
        "budget": "Mittel",
        "ecosystem": "Nein",
        "pain": "Manuelle Prozesse"
    }

    try:
        top_methods = rank_methods(test_input, top_n=5)

        result = {
            "success": True,
            "test_input": test_input,
            "top_methods": [
                {
                    "rank": rank,
                    "method_id": method_id,
                    "method_name": method_name,
                    "score": score
                }
                for rank, (method_id, method_name, score) in enumerate(top_methods, 1)
            ]
        }

        return jsonify(result), 200

    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# ============================================================================
# ERROR HANDLER
# ============================================================================

@app.errorhandler(404)
def not_found(error):
    return jsonify({"error": "Endpoint not found"}), 404

@app.errorhandler(500)
def internal_error(error):
    return jsonify({"error": "Internal server error"}), 500

# ============================================================================
# START SERVER
# ============================================================================

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
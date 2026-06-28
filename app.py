import os
import math
import uuid
import threading
import requests
import base64
from dotenv import load_dotenv
load_dotenv()
from io import BytesIO
from PIL import Image
from flask import Flask, request, jsonify, send_from_directory
from model_utils import InfraVisionEngine
from firebase_config import (
    save_issue_to_firestore,
    get_all_active_issues,
    increment_confirmation,
    update_issue_status,
    find_nearby_duplicate
)

app = Flask(__name__)

# Ensure /tmp directory exists for local temp files
os.makedirs('/tmp', exist_ok=True)

# Instantiate InfraVisionEngine once at module level
engine = InfraVisionEngine()

def dispatch_critical_alerts(P: float, category: str, lat: float, lon: float):
    """Background thread function to simulate SMS and Email dispatch."""
    print(f"\n[CRITICAL ALERT — TWILIO SMS DISPATCH] Priority Score: {P} | Category: {category} | Coordinates: {lat},{lon} | SMS sent to on-field engineer for Ward Zone.")
    
    sla_deadline = "6 hours" if P >= 90 else "24 hours"
    print(f"[EXECUTIVE ESCALATION — SENDGRID EMAIL] To: ward.officer@municipal.gov | Subject: CRITICAL INFRASTRUCTURE ALERT - P={P} | SLA Assigned: {sla_deadline}\n")

@app.route('/')
def serve_index():
    return send_from_directory('.', 'index.html')

@app.route('/report_issue', methods=['POST'])
def report_issue():
    if 'image' not in request.files or 'latitude' not in request.form or 'longitude' not in request.form:
        return jsonify({"success": False, "error": "Missing required fields: image, latitude, longitude"}), 400
        
    image_file = request.files['image']
    try:
        lat = float(request.form['latitude'])
        lon = float(request.form['longitude'])
    except ValueError:
        return jsonify({"success": False, "error": "Latitude and longitude must be valid floats"}), 400

    incoming_path = f"/tmp/incoming_report_{uuid.uuid4().hex}.jpg"
    image_file.save(incoming_path)
    
    # 1. YOLOv11 Defect Detection
    defect_found, detection_data = engine.detect_defect(incoming_path)
    if not defect_found:
        return jsonify({
            "success": False, 
            "error": "No infrastructure defect detected. Upload rejected by AI validation gateway.", 
            "yolo_passed": False
        }), 400
        
    # 2. Crop Region
    cropped_path = engine.crop_defect_region(incoming_path, detection_data['bbox'])
    
    # 3. Gemini Multimodal Analysis
    gemini_data = engine.analyze_with_gemini(cropped_path, lat, lon)
    
    # 4. Compute Priority Score
    N = 1  # initial confirmations
    C = min(10, math.log(N + 1) * 3)
    t = 0  # time since report in hours
    f_t = t * 0.1  # linear time-decay escalation factor
    
    P = (gemini_data.get('severity_score', 5) * 2.5) + \
        (gemini_data.get('public_safety_risk', 5) * 3.0) + \
        (C * 1.5) + \
        (gemini_data.get('traffic_priority', 5) * 1.5) + \
        (f_t * 1.5)
    P = min(100, round(P, 2))
    
    category = gemini_data.get('category', 'Roads')
    
    # 5. Duplicate Detection
    duplicate_doc_id = find_nearby_duplicate(lat, lon, category)
    if duplicate_doc_id:
        increment_confirmation(duplicate_doc_id)
        return jsonify({
            "success": True,
            "duplicate_detected": True,
            "existing_issue_id": duplicate_doc_id,
            "message": "Linked to existing ticket. Confirmation weight incremented.",
            "priority_score": P
        })
        
    # 6. Unique Issue - Base64 Conversion
    try:
        img = Image.open(incoming_path)
        img.thumbnail((600, 600)) # Compress aggressively to stay under 1MB limit
        if img.mode in ("RGBA", "P"): 
            img = img.convert("RGB")
            
        buffer = BytesIO()
        img.save(buffer, format="JPEG", quality=70)
        
        img_str = base64.b64encode(buffer.getvalue()).decode("utf-8")
        base64_data_url = f"data:image/jpeg;base64,{img_str}"
    except Exception as e:
        return jsonify({"success": False, "error": f"Failed to compress image: {str(e)}"}), 500
    
    issue_data = {
        "image_url": base64_data_url, # Saves massive string instead of a link
        "lat": lat,
        "lon": lon,
        "category": category,
        "description": gemini_data.get('description', ''),
        "severity_score": gemini_data.get('severity_score', 5),
        "public_safety_risk": gemini_data.get('public_safety_risk', 5),
        "traffic_priority": gemini_data.get('traffic_priority', 5),
        "priority_score": P,
        "status": "Reported",
        "confirmations": 1
    }
    
    doc_id = save_issue_to_firestore(issue_data)
    
    # 7. Critical Escalation
    critical_escalation_triggered = False
    if P >= 75:
        critical_escalation_triggered = True
        threading.Thread(target=dispatch_critical_alerts, args=(P, category, lat, lon)).start()
        
    # THE FIX: Strip out non-serializable Firestore Sentinel/Timestamp types before returning JSON
    cleaned_issue_data = {}
    for key, value in issue_data.items():
        if 'google.cloud.firestore' in str(type(value)) or 'Sentinel' in type(value).__name__:
            cleaned_issue_data[key] = "Just now"
        else:
            cleaned_issue_data[key] = value

    return jsonify({
        "success": True,
        "yolo_passed": True,
        "duplicate_detected": False,
        "issue_id": doc_id,
        "priority_score": P,
        "gemini_analysis": gemini_data,
        "critical_escalation_triggered": critical_escalation_triggered,
        **cleaned_issue_data
    })

@app.route('/issues', methods=['GET'])
def get_issues():
    try:
        issues = get_all_active_issues()
        return jsonify(issues)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/confirm_issue', methods=['POST'])
def confirm_issue():
    data = request.json
    if not data or 'issue_id' not in data:
        return jsonify({"success": False, "error": "Missing issue_id"}), 400
    try:
        increment_confirmation(data['issue_id'])
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/verify_repair', methods=['POST'])
def verify_repair():
    if 'issue_id' not in request.form or 'after_image' not in request.files:
        return jsonify({"success": False, "error": "Missing issue_id or after_image"}), 400
        
    issue_id = request.form['issue_id']
    after_image_file = request.files['after_image']
    
    issues = get_all_active_issues()
    issue = next((i for i in issues if i['id'] == issue_id), None)
    
    if not issue:
        return jsonify({"success": False, "error": "Issue not found"}), 404
        
    before_image_data = issue.get('image_url')
    if not before_image_data:
        return jsonify({"success": False, "error": "Original image data not found"}), 400
        
    before_path = f"/tmp/before_repair_{uuid.uuid4().hex}.jpg"
    after_path = f"/tmp/after_repair_{uuid.uuid4().hex}.jpg"
    
    try:
        # Decode the Base64 string back into a real image file for Gemini to analyze
        if before_image_data.startswith('data:image'):
            header, encoded = before_image_data.split(",", 1)
            img_data = base64.b64decode(encoded)
            with open(before_path, "wb") as f:
                f.write(img_data)
        else:
            return jsonify({"success": False, "error": "Invalid image format in database."}), 500
            
        # Save after image
        after_image_file.save(after_path)
        
        # Verify with Gemini
        verification_result = engine.verify_repair(before_path, after_path)
        
        new_status = "Completed" if verification_result.get('repair_verified') else "In Progress — Repair Rejected"
        
        if verification_result.get('repair_verified'):
            update_issue_status(issue_id, "Completed")
        else:
            update_issue_status(issue_id, "In Progress — Repair Rejected")
            
        return jsonify({
            "success": True,
            "repair_verified": verification_result.get('repair_verified', False),
            "justification": verification_result.get('justification', ''),
            "match_confidence": verification_result.get('match_confidence', 0),
            "new_status": new_status
        })
        
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8080)
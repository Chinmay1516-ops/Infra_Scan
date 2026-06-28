import os
import json
from google import genai
from PIL import Image
from dotenv import load_dotenv

load_dotenv()

class InfraVisionEngine:
    def __init__(self):
        # The new Google GenAI SDK automatically grabs the GEMINI_API_KEY from your .env!
        if not os.environ.get("GEMINI_API_KEY"):
            raise ValueError("GEMINI_API_KEY is missing from .env file.")
        
        self.client = genai.Client()

    def detect_defect(self, image_path):
        """Uses Gemini's native vision capabilities to detect infrastructure defects and return bounding boxes."""
        print("[GEMINI AI] Scanning full image for structural anomalies...")
        try:
            # Upload file using the new SDK
            sample_file = self.client.files.upload(file=image_path)
            
            prompt = """
            Scan this image for road infrastructure defects like potholes, severe cracks, or street damage.
            If a defect is found, locate the primary or most severe defect and return a JSON object with its location.
            The bounding box coordinates (ymin, xmin, ymax, xmax) MUST be normalized integers from 0 to 1000.
            
            Return ONLY a valid JSON object matching this structure:
            {
                "defect_found": true,
                "class": "pothole", or "crack",
                "box_2d": [ymin, xmin, ymax, xmax],
                "confidence": 0.85
            }
            If no defects are present, return: {"defect_found": false}
            """
            
            response = self.client.models.generate_content(
                model="gemini-3.5-flash",
                contents=[sample_file, prompt]
            )
            raw_text = response.text.replace('```json', '').replace('```', '').strip()
            data = json.loads(raw_text)
            
            # Clean up the file from Google's servers
            self.client.files.delete(name=sample_file.name)

            if not data.get("defect_found", False) or "box_2d" not in data:
                print("[GEMINI AI] Clean pavement. No defects identified.")
                return False, None

            # Map Gemini's 0-1000 scale back to standard image pixel counts
            img = Image.open(image_path)
            width, height = img.size
            
            ymin, xmin, ymax, xmax = data["box_2d"]
            
            # Convert normalized 0-1000 values back to actual pixels
            x1 = (xmin / 1000.0) * width
            y1 = (ymin / 1000.0) * height
            x2 = (xmax / 1000.0) * width
            y2 = (ymax / 1000.0) * height

            print(f"[GEMINI AI] Defect isolated via bounding box! Class: {data['class']}")
            return True, {
                'bbox': [x1, y1, x2, y2], 
                'confidence': data.get('confidence', 0.80), 
                'class': data['class']
            }
            
        except Exception as e:
            print(f"[GEMINI AI DETECTION ERROR] Fallback engaged: {str(e)}")
            return False, None

    def crop_defect_region(self, image_path, bbox):
        """Crops the source image down to the precise coordinates flagged by Gemini."""
        img = Image.open(image_path)
        cropped_img = img.crop(bbox)
        crop_path = image_path.replace(".jpg", "_cropped.jpg")
        
        if img.mode in ("RGBA", "P"):
            cropped_img = cropped_img.convert("RGB")
            
        cropped_img.save(crop_path, format="JPEG", quality=90)
        return crop_path

    def analyze_with_gemini(self, image_path, lat, lon):
        """Performs civic engineering analysis on the targeted crop region."""
        print("[GEMINI AI] Processing localized patch analysis...")
        try:
            sample_file = self.client.files.upload(file=image_path)
            
            prompt = f"""
            Analyze this cropped close-up of a structural defect located at Coordinates: {lat}, {lon}.
            Return ONLY a valid JSON object with these exact keys:
            - category: (String) short classification, e.g., 'Severe Pothole', 'Surface Crack'
            - description: (String) brief professional assessment of the damage.
            - severity_score: (Integer 1-10) visual severity.
            - public_safety_risk: (Integer 1-10) risk to vehicles or pedestrians.
            - traffic_priority: (Integer 1-10) urgency based on typical wear.
            """
            
            response = self.client.models.generate_content(
                model="gemini-3.5-flash",
                contents=[sample_file, prompt]
            )
            raw_text = response.text.replace('```json', '').replace('```', '').strip()
            gemini_data = json.loads(raw_text)
            
            self.client.files.delete(name=sample_file.name)
            return gemini_data
            
        except Exception as e:
            print(f"[LLM AI ERROR] Phase 2 failed: {e}")
            return {
                "category": "Structural Defect",
                "description": "Localized risk profile generated automatically via fallback mechanism.",
                "severity_score": 6,
                "public_safety_risk": 5,
                "traffic_priority": 6
            }
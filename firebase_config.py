import os
import datetime
import firebase_admin
from firebase_admin import credentials, firestore

# Initialize ONLY the Firestore Database (No Storage Bucket)
cred_path = os.environ.get('FIREBASE_CREDENTIALS_PATH', 'serviceAccountKey.json')
if os.path.exists(cred_path):
    cred = credentials.Certificate(cred_path)
    firebase_admin.initialize_app(cred)
else:
    # Fallback for environments where default credentials are used
    firebase_admin.initialize_app()

db = firestore.client()

def save_issue_to_firestore(data: dict) -> str:
    collection_ref = db.collection('community_issues')
    
    # Ensure default fields are present
    if 'status' not in data:
        data['status'] = "Reported"
    if 'confirmations' not in data:
        data['confirmations'] = 1
        
    data['created_at'] = firestore.SERVER_TIMESTAMP
    
    update_time, doc_ref = collection_ref.add(data)
    return doc_ref.id

def get_all_active_issues() -> list:
    docs = db.collection('community_issues').order_by(
        'priority_score', direction=firestore.Query.DESCENDING
    ).stream()
    
    issues = []
    for doc in docs:
        data = doc.to_dict()
        if data.get('status') == "Archived":
            continue
            
        data['id'] = doc.id
        
        # Convert Firestore timestamps to ISO strings for JSON serialization
        if 'created_at' in data and data['created_at']:
            if isinstance(data['created_at'], datetime.datetime):
                data['created_at'] = data['created_at'].isoformat()
        if 'last_confirmed_at' in data and data['last_confirmed_at']:
            if isinstance(data['last_confirmed_at'], datetime.datetime):
                data['last_confirmed_at'] = data['last_confirmed_at'].isoformat()
        if 'updated_at' in data and data['updated_at']:
            if isinstance(data['updated_at'], datetime.datetime):
                data['updated_at'] = data['updated_at'].isoformat()
                
        issues.append(data)
        
    return issues

def increment_confirmation(doc_id: str) -> None:
    doc_ref = db.collection('community_issues').document(doc_id)
    doc_ref.update({
        'confirmations': firestore.Increment(1),
        'last_confirmed_at': firestore.SERVER_TIMESTAMP
    })

def update_issue_status(doc_id: str, new_status: str) -> None:
    doc_ref = db.collection('community_issues').document(doc_id)
    doc_ref.update({
        'status': new_status,
        'updated_at': firestore.SERVER_TIMESTAMP
    })

def find_nearby_duplicate(lat: float, lon: float, category: str, radius_deg: float = 0.0003) -> str | None:
    # Query Firestore for exact category match
    docs = db.collection('community_issues').where('category', '==', category).stream()
    
    for doc in docs:
        data = doc.to_dict()
        status = data.get('status')
        
        if status in ["Completed", "Archived"]:
            continue
            
        doc_lat = data.get('lat')
        doc_lon = data.get('lon')
        
        if doc_lat is None or doc_lon is None:
            continue
            
        # Filter in Python using two range conditions on lat/lon
        if abs(doc_lat - lat) <= radius_deg and abs(doc_lon - lon) <= radius_deg:
            return doc.id
            
    return None
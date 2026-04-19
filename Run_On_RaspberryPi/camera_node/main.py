import cv2
import json
import time
import os
import threading
import pickle
import numpy as np
import base64
from datetime import datetime
import logging

# Silence Flask/Werkzeug request logging
log = logging.getLogger('werkzeug')
log.setLevel(logging.ERROR)

from flask import Flask, Response, jsonify, request

from flask_cors import CORS
from AWSIoTPythonSDK.MQTTLib import AWSIoTMQTTClient


# Fix CORS and Import iot_utils
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import iot_utils

# --- Configuration ---
AWS_TOPIC_CAMERA = "home/sensors/camera"

BASE_DIR = os.path.dirname(__file__)
FACES_DIR = os.path.join(BASE_DIR, "known_faces")
TRAINER_FILE = os.path.join(BASE_DIR, "trainer.yml")
LABELS_FILE = os.path.join(BASE_DIR, "labels.pickle")

# Cooldown for sending alerts
RECOGNITION_COOLDOWN = 11.0

# --- Global State ---
last_recognition_time = 0
aws_client = None
video_frame = None # The latest raw frame from camera
video_lock = threading.Lock()
data_lock = threading.Lock()


# Shared AI Results (Read by Stream, Written by AI)
latest_detections = [] # List of (name, confidence, x, y, w, h)
detection_lock = threading.Lock()

# LBPH Objects
recognizer = None
labels_map = {} # ID -> Name

# --- Flask App ---
app = Flask(__name__)
# Fix CORS: Allow 'ngrok-skip-browser-warning' header which is used by index.js
CORS(app, resources={r"/*": {"origins": "*"}}, allow_headers=["*", "ngrok-skip-browser-warning", "Content-Type", "Authorization"]) 

# --- Helpers ---
# get_certs() function removed, using iot_utils

def connect_to_aws():
    global aws_client
    try:
        client = iot_utils.create_mqtt_client("SmartHomeCamera_Hub")
        if client:
            client.connect()
            print("[AWS] CONNECTED successfully!")
            aws_client = client
        else:
            print("[AWS] Connection Failed: Could not create client.")
    except Exception as e:
        print(f"[AWS] Connection Failed: {e}")

def train_lbph_model():
    """
    READS images from known_faces, detects faces, and trains LBPH model.
    Saves trainer.yml and labels.pickle.
    """
    if not os.path.exists(FACES_DIR): os.makedirs(FACES_DIR)
    
    # Clear Cache for Fresh Training
    if os.path.exists(TRAINER_FILE): os.remove(TRAINER_FILE)
    if os.path.exists(LABELS_FILE): os.remove(LABELS_FILE)
    print("[Training] 🧹 Cache cleared (starting fresh).")
    
    # 1. Initialize
    recognizer = cv2.face.LBPHFaceRecognizer_create()
    face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
    
    current_id = 0
    label_ids = {} # Name -> ID
    y_labels = []
    x_train = []
    
    image_files = [f for f in os.listdir(FACES_DIR) if f.lower().endswith(('.jpg', '.png', '.jpeg'))]
    print(f"[Training] Found {len(image_files)} images.")

    for filename in image_files:
        path = os.path.join(FACES_DIR, filename)
        label = os.path.splitext(filename)[0].replace("_", " ").title()
        
        # Assign ID
        if label not in label_ids:
            label_ids[label] = current_id
            current_id += 1
        id_ = label_ids[label]
        
        # Open Image (Grayscale)
        # Using PIL conversion logic just to be safe, but cv2.imread is fine for files
        img = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        
        # Detect Face ROI
        faces = face_cascade.detectMultiScale(img, 1.1, 4)
        
        for (x, y, w, h) in faces:
            roi = img[y:y+h, x:x+w]
            x_train.append(roi)
            y_labels.append(id_)

    if len(x_train) > 0:
        print(f"[Training] Training on {len(x_train)} face samples...")
        recognizer.train(x_train, np.array(y_labels))
        recognizer.save(TRAINER_FILE)
        
        # Save Label Map
        with open(LABELS_FILE, "wb") as f:
            pickle.dump({v: k for k, v in label_ids.items()}, f) # ID -> Name
            
        print("[Training] ✅ Model Saved to trainer.yml")
        return recognizer, {v: k for k, v in label_ids.items()}
    else:
        print("[Training] ⚠️ No faces found in images to train.")
        return None, {}

# --- 1. Dedicated Camera Thread (Fast) ---
def camera_thread_func():
    global video_frame
    
    # Setup Camera
    cap = None
    picam2 = None
    
    try:
        try:
            from picamera2 import Picamera2
        except ImportError:
            # HACK: If in venv, try to access system site-packages for picamera2
            import sys
            # Common path for apt-installed packages on Pi OS
            sys.path.append("/usr/lib/python3/dist-packages")
            from picamera2 import Picamera2

        picam2 = Picamera2()
        config = picam2.create_preview_configuration(main={"size": (320, 240), "format": "RGB888"})
        picam2.configure(config)
        picam2.start()
        print("[CAM] ✅ Picamera2 Active (320x240).")
    except Exception as e:
        print(f"[CAM] Warning: Picamera2 Failed: {e}")
        pass
        
    if not picam2:
        import sys
        if sys.platform.startswith('linux'):
            # V4L2 for Pi
            print("[CAM] Trying CV2 (Default Platform)...")
            cap = cv2.VideoCapture(0) # Removed explicit V4L2 backend to avoid hangs
            # Force MJPG (Critical for Pi compatibility)
            fourcc = cv2.VideoWriter_fourcc(*'MJPG')
            cap.set(cv2.CAP_PROP_FOURCC, fourcc)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)  # High Res for Wide FOV
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        else:
            print("[CAM] Trying CV2 Default...")
            cap = cv2.VideoCapture(0)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            
        if not cap.isOpened():
             print("[CAM] ❌ FATAL: Could not open camera!")
        else:
             print("[CAM] ✅ CV2 Camera Active.")

    print("[CAM] 🎥 Camera Capture Started.")
    
    while True:
        frame = None
        if picam2:
            try:
                # Picamera2 native capture
                rgb = picam2.capture_array()
                frame = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            except: pass
        elif cap:
             ret, img = cap.read()
             if ret: 
                 # Full HD (720p) - No Resize for Max Detail/FOV
                 # Colors are standard BGR from OpenCV
                 frame = img
             else:
                 pass
             
        if frame is None:
            time.sleep(0.1)
            continue
            
        # Update Global Frame (Non-blocking)
        with video_lock:
            video_frame = frame.copy()
            
        # Cap capture rate slightly to save CPU (30 FPS is plenty)
        time.sleep(0.01)

# --- 2. Dedicated AI Thread (Slow) ---
def ai_thread_func():
    global last_recognition_time, latest_detections, recognizer, labels_map
    
    # Initial Training
    with data_lock:
        recognizer, labels_map = train_lbph_model()
        
    face_cascade_path = cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
    face_cascade = cv2.CascadeClassifier(face_cascade_path)
    
    if face_cascade.empty():
        print(f"[AI] ❌ FATAL: Failed to load Cascade from {face_cascade_path}")
    else:
        print(f"[AI] ✅ Cascade Loaded Successfully (Path: {face_cascade_path})")
        
    print("[AI] 🧠 AI Agent Started.")
    
    first_run = True
    while True:
        # Get latest frame
        frame_copy = None
        with video_lock:
            if video_frame is not None:
                frame_copy = video_frame.copy()
        
        if frame_copy is None:
            time.sleep(0.1)
            continue
            
        if first_run:
            print(f"[AI] Processing Frame Shape: {frame_copy.shape}")
            first_run = False
            
        detections = []
        current_time = time.time()
        
        # 1. ALWAYS Detect Faces (Visuals)
        gray = cv2.cvtColor(frame_copy, cv2.COLOR_BGR2GRAY)
        # Tweak: 1.05 and 3 neighbors for better detection
        # minSize=60,60 suitable for 640x480
        faces = face_cascade.detectMultiScale(gray, 1.1, 4, minSize=(60,60))
        
        if len(faces) > 0:
             # print(f"[AI Debug] Found {len(faces)} faces")
             pass
             
        for (x,y,w,h) in faces:
            roi_gray = gray[y:y+h, x:x+w]
            name = "Unknown"
            conf = 100
            
            # 2. ALWAYS Predict Name
            if recognizer:
                try:
                    id_, confidence = recognizer.predict(roi_gray)
                    conf = int(confidence)
                    if conf < 65:
                        name = labels_map.get(id_, "Unknown")
                        
                        # 3. ONLY Publish to AWS if Cooldown Expired
                        if name != "Unknown" and (current_time - last_recognition_time > RECOGNITION_COOLDOWN):
                            
                            print(f"[AI] 👤 Recognized: {name} (Conf: {conf})")
                            last_recognition_time = current_time # Reset Cooldown
                            print(f"[CAM] Event Trigger: {name}")
                            
                            if aws_client:
                                try:
                                    payload = {
                                        "event": "Person Detected",
                                        "name": name,
                                        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                    }
                                    aws_client.publish(AWS_TOPIC_CAMERA, json.dumps(payload), 1)
                                    print(f"[AWS] 📤 Sent Event: {name}")
                                except Exception as e:
                                    print(f"[AWS] Publish Error: {e}")
                except: pass
            
            detections.append((name, conf, int(x), int(y), int(w), int(h)))

        # Update Shared Results
        with detection_lock:
            latest_detections = detections
            
        # Sleep for AI rate (e.g. 5 FPS = 0.2s)
        time.sleep(0.2)

# --- Routes ---
# --- Helper: Process Frame (Draw + Encode) ---
def get_processed_frame_jpg():
    global video_frame, latest_detections
    
    frame_copy = None
    with video_lock:
        if video_frame is not None:
             frame_copy = video_frame.copy()
             
    if frame_copy is None: return None
    
    # Draw Overlays
    local_dets = []
    with detection_lock:
        local_dets = list(latest_detections)
        
    for (name, conf, x, y, w, h) in local_dets:
         # print(f"[Draw Debug] Drawing box for {name} at {x},{y}")
         try:
             color = (0, 255, 0) if name != "Unknown" else (0, 0, 255)
             cv2.rectangle(frame_copy, (int(x),int(y)), (int(x+w), int(y+h)), color, 2)
             if name != "Unknown":
                 cv2.putText(frame_copy, f"{name} ({conf})", (int(x),int(y)-5), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
         except Exception as e: print(f"[Draw Error] {e}")
             
    # Encode (Quality 80 for HD)
    _, encoded = cv2.imencode(".jpg", frame_copy, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    return encoded

# --- Routes ---
def generate_frames():
    try:
        while True:
            encoded = get_processed_frame_jpg()
            if encoded is None:
                time.sleep(0.1)
                continue
                
            yield(b'--frame\r\n' b'Content-Type: image/jpeg\r\n\r\n' + bytearray(encoded) + b'\r\n')
            
            # 10 FPS Limit (0.1s) - Much lighter for Tunnels
            time.sleep(0.1)
    except GeneratorExit:
        # Client disconnected
        pass
    except Exception as e:
        print(f"[Stream] Client Error: {e}")

@app.route('/')
def index():
    return "Camera Node Active. <br> Stream: <a href='/video_feed'>/video_feed</a>"

@app.route('/video_feed')
def video_feed():
    response = Response(generate_frames(), mimetype = "multipart/x-mixed-replace; boundary=frame")
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response
    
@app.route('/get_snapshot')
def get_snapshot():
    encoded = get_processed_frame_jpg()
    if encoded is None: return jsonify({"error": "No frame"}), 500
    
    b64_str = base64.b64encode(encoded).decode('utf-8')
    return jsonify({"image": b64_str})
    
@app.route('/register_face', methods=['POST'])
def register_face():
    try:
        data = request.json
        name = data.get("name").replace(" ", "_")
        img_data = base64.b64decode(data.get("image"))
        with open(os.path.join(FACES_DIR, f"{name}.jpg"), "wb") as f:
            f.write(img_data)
        
        # Retrain (Triggered in background or via function call)
        # For simplicity, we just call train logic again properly
        global recognizer, labels_map
        with data_lock:
            recognizer, labels_map = train_lbph_model()
            
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    print("=== Smart Home Camera Node (Multi-Threaded) ===")
    connect_to_aws()
    
    # Start Camera Thread
    t_cam = threading.Thread(target=camera_thread_func)
    t_cam.daemon = True
    t_cam.start()
    
    # Start AI Thread
    t_ai = threading.Thread(target=ai_thread_func)
    t_ai.daemon = True
    t_ai.start()
    
    # Start Watchdog
    if not os.path.exists(FACES_DIR): os.makedirs(FACES_DIR)
    
    # 4. Start Cloudflare Tunnel (Optional/Automated)
    def start_tunnel_thread():
        print("[Tunnel] Starting Cloudflare Tunnel...")
        import subprocess
        import re
        try:
            # Command to run cloudflared (TryCloudflare generates a temp URL)
            cmd = ["cloudflared", "tunnel", "--url", "http://localhost:5000"]
            
            # Start process and monitor stderr for the URL
            proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True, bufsize=1)
            
            url_found = False
            for line in iter(proc.stderr.readline, ''):
                # Search for the trycloudflare.com URL
                match = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", line)
                if match:
                    public_url = match.group(0)
                    print("\n" + "="*50)
                    print(f"[Tunnel] PUBLIC STREAM URL: {public_url}")
                    print("="*50 + "\n")
                    url_found = True
                    # We don't break, keep monitoring in case of errors
                
                if not url_found and "failed" in line.lower():
                    print(f"[Tunnel] Error log: {line.strip()}")

        except FileNotFoundError:
            print("[Tunnel] WARNING: 'cloudflared' not found in PATH.")
            print("         Please install it to enable automated public links.")
        except Exception as e:
            print(f"[Tunnel] Error: Failed to start: {e}")

    t_tunnel = threading.Thread(target=start_tunnel_thread)
    t_tunnel.daemon = True
    t_tunnel.start()

    print("[FLASK] Starting Web Server on port 5000...")
    
    try:
        # 'threaded=True' is good, but 'use_reloader=False' is crucial if we don't want double signals
        app.run(host='0.0.0.0', port=5000, debug=False, threaded=True, use_reloader=False)
    except KeyboardInterrupt:
        pass
    finally:
        print("[System] Shutting down...")
        print("[System] Bye!")
        import os
        os._exit(0) # Force kill to stop any hanging threads
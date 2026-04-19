from flask import Flask, request, jsonify
from flask_socketio import SocketIO, emit
from flask_cors import CORS
import json
import logging
import os
from datetime import datetime

# --- Configuration ---
# This broker mimics AWS IoT Core for local simulation.
# Nodes publish to '/api/publish' and the Dashboard listens via SocketIO.

app = Flask(__name__)
CORS(app)
# Use 'threading' for simple standalone usage
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# Silence logs for a cleaner simulation experience
log = logging.getLogger('werkzeug')
log.setLevel(logging.ERROR)

@app.route('/')
def index():
    return "<h3>Smart Home Simulation Broker</h3><p>Status: ACTIVE</p>"

@app.route('/api/publish', methods=['POST'])
def publish_relay():
    """
    Receives 'publish' requests from MockMQTTClient.
    Broadcasts them via SocketIO to the Dashboard and other nodes.
    """
    try:
        data = request.json
        topic = data.get('topic')
        payload = data.get('payload')
        client_id = data.get('client_id', 'Unknown_Node')
        
        timestamp = datetime.now().strftime("%H:%M:%S")
        print(f"[{timestamp}] 📥 Received from {client_id} on {topic}")
        
        # 1. Main Broadcast (Mimic AWS IoT topic propagation)
        socketio.emit(topic, payload)
        
        # 2. Shadow Replication Logic
        if topic.endswith('/shadow/update'):
            state = payload.get('state', {})
            
            # Trigger Delta for Device Nodes
            if 'desired' in state and state['desired'] is not None:
                delta_topic = topic + "/delta"
                delta_payload = {"state": state['desired']}
                print(f"[{timestamp}] ⚡ Generating Delta: {delta_topic}")
                socketio.emit(delta_topic, delta_payload)
                
            # Trigger Accepted for Dashboard confirmation
            accepted_topic = topic + "/accepted"
            print(f"[{timestamp}] ✅ Generating Accepted: {accepted_topic}")
            socketio.emit(accepted_topic, payload)
        
        elif topic.endswith('/shadow/get'):
            # Trigger Accepted for Get request
            accepted_topic = topic + "/accepted"
            # Default mock state if none provided
            response = payload if payload else {"state": {"reported": {"lights": "OFF"}}}
            print(f"[{timestamp}] 📄 Generating Get Accepted: {accepted_topic}")
            socketio.emit(accepted_topic, response)

        return jsonify({"success": True}), 200
    except Exception as e:
        print(f"Broker Error: {e}")
        return jsonify({"error": str(e)}), 500
    except Exception as e:
        print(f"Broker Error: {e}")
        return jsonify({"error": str(e)}), 500

# --- Persistence ---
SHADOW_FILE = "shadow_state.json"
thing_shadows = {}

def load_shadows():
    global thing_shadows
    if os.path.exists(SHADOW_FILE):
        try:
            with open(SHADOW_FILE, 'r') as f:
                thing_shadows = json.load(f)
                print(f"[Broker] 💾 Loaded {len(thing_shadows)} shadows from file.")
        except Exception as e:
            print(f"[Broker] ⚠️ Load Error: {e}")

def save_shadows():
    try:
        with open(SHADOW_FILE, 'w') as f:
            json.dump(thing_shadows, f, indent=4)
    except Exception as e:
        print(f"[Broker] ⚠️ Save Error: {e}")

# Initial Load
load_shadows()

@socketio.on('publish')
def handle_socket_publish(data):
    """
    Allows the Dashboard to send commands over SocketIO (avoids CORS/file:// issues).
    Relays the message just like a POST request.
    """
    topic = data.get('topic')
    payload = data.get('payload')
    client_id = data.get('client_id', 'Dashboard_Socket')
    
    timestamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{timestamp}] 📡 Terminal Command from {client_id} on {topic}")
    
    # Use the existing relay logic
    relay_to_nodes(topic, payload)

def relay_to_nodes(topic, payload):
    """Internal helper to broadcast messages to all connected simulation clients."""
    # 1. Main Broadcast
    socketio.emit(topic, payload)
    
    # 2. Extract Thing Name if Shadow topic
    thing_name = "SmartHomeHub" # Default for this project
    if "$aws/things/" in topic:
        parts = topic.split('/')
        if len(parts) > 2:
            thing_name = parts[2]

    # 3. Initialize Shadow if first time
    if thing_name not in thing_shadows:
        thing_shadows[thing_name] = {"state": {"reported": {}, "desired": {}}}

    # 4. Shadow Management Logic
    if topic.endswith('/shadow/update'):
        incoming_state = payload.get('state', {})
        
        # Merge Reported
        if 'reported' in incoming_state and incoming_state['reported'] is not None:
            thing_shadows[thing_name]["state"]["reported"].update(incoming_state['reported'])
        
        # Merge Desired
        generate_delta = False
        if 'desired' in incoming_state:
            if incoming_state['desired'] is None:
                # AWS clears desired when set to null
                thing_shadows[thing_name]["state"]["desired"] = {}
            else:
                thing_shadows[thing_name]["state"]["desired"].update(incoming_state['desired'])
                generate_delta = True
        
        save_shadows()

        # Trigger Delta for Device Nodes
        if generate_delta:
            delta_topic = f"$aws/things/{thing_name}/shadow/update/delta"
            delta_payload = {"state": incoming_state['desired']}
            print(f"[Shadow] ⚡ Delta -> {thing_name}")
            socketio.emit(delta_topic, delta_payload)
        
        # Target accepted for Dashboard confirmation
        accepted_topic = f"$aws/things/{thing_name}/shadow/update/accepted"
        socketio.emit(accepted_topic, thing_shadows[thing_name])
    
    elif topic.endswith('/shadow/get'):
        accepted_topic = f"$aws/things/{thing_name}/shadow/get/accepted"
        print(f"[Shadow] 📄 Get -> {thing_name}")
        socketio.emit(accepted_topic, thing_shadows[thing_name])

@socketio.on('connect')
def on_connect():
    print(f"[Broker] 🔌 Client connected.")

@socketio.on('disconnect')
def on_disconnect():
    print(f"[Broker] 🔌 Client disconnected.")

if __name__ == '__main__':
    print("========================================")
    print("   SMART HOME SIMULATION BROKER (ACT)   ")
    print("========================================")
    print("URL: http://localhost:5001")
    print("Status: Waiting for nodes and dashboard...")
    print("----------------------------------------")
    socketio.run(app, host='0.0.0.0', port=5001)

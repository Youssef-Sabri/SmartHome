import os
import sys
import json
import time

# --- Configuration ---
# NOTE: Update this Endpoint to match your AWS Console
AWS_ENDPOINT = "YOUR_AWS_IOT_ENDPOINT"

# Simulation Config (Used when AWS_ENDPOINT is the placeholder)
SIM_BROKER_URL = "http://localhost:5001/api/publish"

def is_simulation_mode():
    """Checks if we should run in simulation mode based on placeholders."""
    if AWS_ENDPOINT == "YOUR_AWS_IOT_ENDPOINT":
        return True
    
    # Also check certs folder exists and contains placeholder text
    root_ca, _, _ = get_certs()
    if not root_ca:
        return True
        
    try:
        with open(root_ca, 'r') as f:
            if "PLACEHOLDER" in f.read():
                return True
    except:
        return True
        
    return False

def get_certs_dir():
    """Locates the 'certs' directory relative to this file."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    certs_dir = os.path.join(base_dir, "certs")
    if not os.path.exists(certs_dir):
        return None
    return certs_dir

def get_certs():
    """
    Finds and returns the paths to (RootCA, PrivateKey, CertFile).
    Returns (root_ca, private_key, cert_file) or (None, None, None).
    """
    certs_dir = get_certs_dir()
    if not certs_dir:
        return None, None, None

    cert_files = os.listdir(certs_dir)
    root_ca = next((f for f in cert_files if "AmazonRootCA" in f), None)
    private_key = next((f for f in cert_files if "private.pem.key" in f), None)
    cert_file = next((f for f in cert_files if "certificate.pem.crt" in f), None)

    if not (root_ca and private_key and cert_file):
        return None, None, None

    return (
        os.path.join(certs_dir, root_ca),
        os.path.join(certs_dir, private_key),
        os.path.join(certs_dir, cert_file)
    )

# --- Simulation Mocks ---
class MockShadowHandler:
    def __init__(self, thing_name, client):
        self.thing_name = thing_name
        self.client = client
        self.delta_callbacks = []
        print(f"[SIM] Mock Shadow Handler created for: {thing_name}")

    def shadowRegisterDeltaCallback(self, callback):
        self.delta_callbacks.append(callback)
        # Register on the client to listen for delta topics
        topic = f"$aws/things/{self.thing_name}/shadow/update/delta"
        self.client.subscribe(topic, 1, callback)

    def shadowUpdate(self, payload, callback, timeout):
        topic = f"$aws/things/{self.thing_name}/shadow/update"
        self.client.publish(topic, payload, 1)
        # Mock immediate success for simulation
        if callback: callback(payload, "accepted", "token")

    def shadowGet(self, callback, timeout):
        """Actually queries the simulation broker for the current persistent state."""
        # AWS SDK triggers the callback on the /accepted sub-topic
        get_topic = f"$aws/things/{self.thing_name}/shadow/get"
        accepted_topic = f"{get_topic}/accepted"
        
        print(f"[SIM] Requesting Shadow state for: {self.thing_name}")
        
        # Register the caller's callback on the /accepted topic
        if accepted_topic not in self.client.callbacks:
            self.client.callbacks[accepted_topic] = []
        self.client.callbacks[accepted_topic].append(callback)
        
        # Trigger the request to the broker
        self.client.publish(get_topic, {}, 1)

class MockMQTTClient:
    def __init__(self, client_id):
        self.client_id = client_id
        self.callbacks = {}
        self.sio = None
        print(f"[SIM] Mock MQTT Client initialized for: {client_id}")

    def configureEndpoint(self, endpoint, port): pass
    def configureCredentials(self, ca, key, cert): pass
    def configureAutoReconnectBackoffTime(self, a, b, c): pass
    def configureOfflinePublishQueueing(self, a): pass
    def configureDrainingFrequency(self, a): pass
    def configureConnectDisconnectTimeout(self, a): pass

    def createShadowHandlerWithName(self, thing_name, is_persistent):
        return MockShadowHandler(thing_name, self)

    def connect(self):
        print(f"[SIM] {self.client_id} connected to LOCAL simulation broker.")
        try:
            import socketio
            self.sio = socketio.Client()
            
            @self.sio.on('*')
            def catch_all(event, data):
                # Map incoming socket events to MQTT callbacks
                if event in self.callbacks:
                    class MockMessage:
                        def __init__(self, topic, payload):
                            self.topic = topic
                            self.payload = json.dumps(payload).encode('utf-8')
                    
                    for cb in self.callbacks[event]:
                        # Handle varied callback signatures (MQTT vs Shadow)
                        # Topic check: Shadow topics usually contain '$aws/things'
                        if "$aws/things" in event:
                            # Shadow callbacks expect (payload, status, token)
                            cb(json.dumps(data), "accepted", "sim-token")
                        else:
                            # Standard MQTT callbacks expect (client, userdata, message)
                            try:
                                cb(None, None, MockMessage(event, data))
                            except TypeError:
                                # Fallback just in case
                                cb(json.dumps(data), "accepted", "sim-token")

            # Use 127.0.0.1 instead of localhost for better Windows compatibility
            self.sio.connect("http://127.0.0.1:5001", transports=['polling'])
            print(f"[SIM] Callback channel (SocketIO) established for {self.client_id}")
        except Exception as e:
            print(f"[SIM] SocketIO connection failed (Topic listening disabled): {e}")
        
        return True

    def subscribe(self, topic, qos, callback):
        print(f"[SIM] Subscribed to topic: {topic}")
        clean_topic = topic.replace('/#', '')
        if clean_topic not in self.callbacks:
            self.callbacks[clean_topic] = []
        self.callbacks[clean_topic].append(callback)

    def publish(self, topic, payload, qos):
        print(f"[SIM] Publish -> Topic: {topic} | Data: {payload}")
        try:
            import requests
            requests.post(SIM_BROKER_URL, json={
                "topic": topic,
                "payload": json.loads(payload) if isinstance(payload, str) else payload,
                "client_id": self.client_id
            }, timeout=2)
        except Exception as e:
            print(f"[SIM] Publish Failed: {e}")
        return True

def create_mqtt_client(client_id):
    """
    Creates real AWSIoTMQTTClient OR MockMQTTClient depending on config.
    """
    if is_simulation_mode():
        # Hide the technical 'Placeholder detected' message, just state the mode
        print(f"[Mode] Simulation active for client: {client_id}")
        return MockMQTTClient(client_id)

    try:
        from AWSIoTPythonSDK.MQTTLib import AWSIoTMQTTClient
    except ImportError:
        print("[AWS] Notice: AWSIoTPythonSDK not found. Falling back to Simulation.")
        return MockMQTTClient(client_id)

    root_ca, private_key, cert_file = get_certs()
    if not root_ca:
        return MockMQTTClient(client_id)

    try:
        client = AWSIoTMQTTClient(client_id)
        client.configureEndpoint(AWS_ENDPOINT, 8883)
        client.configureCredentials(root_ca, private_key, cert_file)
        
        # Standard Configuration
        client.configureAutoReconnectBackoffTime(1, 32, 20)
        client.configureOfflinePublishQueueing(-1)
        client.configureDrainingFrequency(2)
        client.configureConnectDisconnectTimeout(10)
        
        return client
    except Exception as e:
        print(f"[AWS] Configuration Failed: {e}")
        return MockMQTTClient(client_id)

def create_shadow_client(client_id):
    """
    Simulation mode for Shadow is more complex, so we just return the standard client
    wrapped as a shadow client for now, or just inform it's not supported in SIM yet.
    """
    if is_simulation_mode():
        print("[SIM] Shadow Client requested. Note: Simulation logic for Shadow is limited.")
        return MockMQTTClient(client_id)

    try:
        from AWSIoTPythonSDK.MQTTLib import AWSIoTMQTTShadowClient
    except ImportError:
        return None

    root_ca, private_key, cert_file = get_certs()
    if not root_ca: return None

    try:
        shadow_client = AWSIoTMQTTShadowClient(client_id)
        shadow_client.configureEndpoint(AWS_ENDPOINT, 8883)
        shadow_client.configureCredentials(root_ca, private_key, cert_file)
        shadow_client.configureAutoReconnectBackoffTime(1, 32, 20)
        shadow_client.configureConnectDisconnectTimeout(10)
        return shadow_client
    except Exception as e:
        return None

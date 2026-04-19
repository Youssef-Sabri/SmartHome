import json
import time
import os

import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import iot_utils

# Hardware Setup
HARDWARE_MODE = False
try:
    import RPi.GPIO as GPIO
    HARDWARE_MODE = True
    print("[Light] Running on RASPBERRY PI (Hardware Enabled)")
except ImportError:
    print("[Light] Running on PC (Simulation Mode)")

# --- Config ---
# AWS_ENDPOINT is now imported from iot_utils
LED_PIN = 23

# --- Code ---
# get_certs() function removed, using iot_utils

def output_light_state(is_on, is_init=False):
    try:
         if HARDWARE_MODE:
             GPIO.output(LED_PIN, GPIO.HIGH if is_on else GPIO.LOW)
         
         status = "ON" if is_on else "OFF"
         if not is_init:
             print(f"💡 Light Toggled: {status} {'(Simulated)' if not HARDWARE_MODE else ''}")
         else:
             print(f"[Init] Light state synchronized to: {status}")
    except Exception as e:
         print(f"GPIO Error: {e}")

def main():
    print("=== Smart Home Light Controller (Pattern Match 2.2) ===")
    
    # GPIO Setup
    if HARDWARE_MODE:
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        GPIO.setup(LED_PIN, GPIO.OUT)
        GPIO.output(LED_PIN, GPIO.LOW) # Default OFF
    
    # Init Shadow Client
    shadow_client = iot_utils.create_shadow_client("SmartHomeLight_Hub")
    if not shadow_client:
        print("Cannot start: Shadow Client initialization failed.")
        return

    print(f"[AWS] Connecting to {iot_utils.AWS_ENDPOINT}...")
    shadow_client.connect()
    print("[AWS] CONNECTED successfully!")
        
    # Create Shadow Handler
    device_shadow = shadow_client.createShadowHandlerWithName("SmartHomeHub", True)
    
    # Define Default State
    def set_default_state():
        print("[Init] No shadow state found. Standing by...")
        # No forced output_light_state here to keep it quiet
        new_state = {"state": {"reported": {"lights": "OFF"}, "desired": None}}
        device_shadow.shadowUpdate(json.dumps(new_state), None, 5)

    # --- 1. Delta Callback (Triggered by Dashboard) ---
    def custom_shadow_callback(payload, responseStatus, token):
        try:
            payload_dict = json.loads(payload)
            state = payload_dict.get("state", {})
            
            # Check if "lights" was modified in the Delta
            if "lights" in state:
                desired_light = state["lights"]
                print(f"☁️ Delta received: {desired_light}")
                
                is_on = (desired_light == "ON")
                output_light_state(is_on)
                
                # Report back to clear Delta
                print("[Light] Reporting new state...")
                new_state = {"state": {"reported": {"lights": desired_light}, "desired": None}}
                device_shadow.shadowUpdate(json.dumps(new_state), None, 5)
                        
        except Exception as e:
            print(f"Shadow Error: {e}")

    # Register Delta Listener
    device_shadow.shadowRegisterDeltaCallback(custom_shadow_callback)
    print("[AWS] Listening for Light Commands (Deltas)...")
    
    # --- 2. Initial Get Callback (Sync on Startup) ---
    def custom_get_callback(payload, responseStatus, token):
        try:
            print(f"[Init] Get Status: {responseStatus}")
            
            if responseStatus == "accepted":
                data = json.loads(payload)
                state = data.get("state", {})
                
                # Case A: Shadow is Empty
                if not state:
                    set_default_state()
                    
                # Case B: Delta Found (Pending Command)
                elif "delta" in state:
                    print("[Init] Delta found! Syncing...")
                    if "lights" in state["delta"]:
                        # Treat like a normal delta
                        custom_shadow_callback(json.dumps({"state": state["delta"]}), "accepted", token)
                        
                # Case C: Reported State Found (Resume)
                elif "reported" in state and "lights" in state["reported"]:
                    print("[Init] Resuming from persistent shadow state.")
                    reported_val = state["reported"]["lights"]
                    output_light_state(reported_val == "ON", is_init=True)
                    
                # Case D: Unknown State
                else:
                    set_default_state()

            elif responseStatus == "rejected":
                # Shadow doesn't exist yet
                set_default_state()
        except Exception as e:
            print(f"Shadow Get Error: {e}")
                
    print("[AWS] Fetching Initial State...")
    device_shadow.shadowGet(custom_get_callback, 5)
    
    # Keep Loop Alive (Wait for Exit Event)
    import threading
    exit_event = threading.Event()
    print("[Light] Entering Main Loop... (Press Ctrl+C to stop)")
    try:
        while not exit_event.is_set():
            exit_event.wait(1.0)
    except KeyboardInterrupt:
        print("\n[Light] Stopping...")
        exit_event.set()
    except Exception as e:
        print(f"\n[Light] Unexpected Loop Error: {e}")
        exit_event.set()
    finally:
        if HARDWARE_MODE:
            GPIO.cleanup()
        print("Bye!")

if __name__ == "__main__":
    main()

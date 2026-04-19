import json
import time
import os
import threading

# Add parent directory to path to import iot_utils
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import iot_utils

# Hardware Setup
# Hardware Setup
HARDWARE_MODE = False
try:
    import RPi.GPIO as GPIO
    HARDWARE_MODE = True
    print("[Gateway] ✅ Running on RASPBERRY PI (Hardware Enabled)")
except ImportError:
    print("[Gateway] ⚠️  Running on PC (Simulation Mode)")
    print("    -> Reason: 'RPi.GPIO' not found.")
    print("    -> To fix on Pi: pip install RPi.GPIO (or sudo apt install python3-rpi.gpio)")

# GPIO Config
SERVO_PIN = 18

if HARDWARE_MODE:
    try:
        GPIO.setwarnings(False)
        GPIO.setmode(GPIO.BCM)
        GPIO.setup(SERVO_PIN, GPIO.OUT)
        
        # Servo PWM (50Hz)
        servo = GPIO.PWM(SERVO_PIN, 50)
        servo.start(0) # Start with 0 duty cycle (off)
        
        # Startup Test
        print("[Gateway] 🔄 Testing Servo (0 -> 90 -> 0)...")
        servo.ChangeDutyCycle(2.5) # 0 deg
        time.sleep(0.5)
        servo.ChangeDutyCycle(7.5) # 90 deg
        time.sleep(0.5)
        servo.ChangeDutyCycle(2.5) # 0 deg
        time.sleep(0.5)
        servo.ChangeDutyCycle(0)   # Off
        print("[Gateway] ✅ Servo Test Complete.")
        
    except Exception as e:
        print(f"[Gateway] ❌ Hardware Init Error: {e}")
        HARDWARE_MODE = False

# AWS Configuration
AWS_TOPIC_CAMERA = "home/sensors/camera" # Listen ONLY to this

# --- LOGIC VARIABLES ---
DOOR_BUSY = False

def _move_servo(angle):
    if not HARDWARE_MODE: return
    
    duty = 2.5 if angle == 0 else 7.5 # 0deg vs 90deg
    servo.ChangeDutyCycle(duty)
    time.sleep(0.5)
    servo.ChangeDutyCycle(0) # Stop jitter


# Additional Topic for Feedback
AWS_TOPIC_STATUS = "home/sensors/door"
def main():
    print("=== Gateway Controller (AWS Edition) ===")
    
    # Init MQTT Client (Shadow not actually used in original code, so switching to pure MQTT)
    client = iot_utils.create_mqtt_client("SmartHomeHub")
    if not client:
        print("Cannot start: MQTT initialization failed.")
        return

    print(f"[AWS] Connecting to {iot_utils.AWS_ENDPOINT}...")
    try:
        client.connect()
        print("[AWS] ✅ CONNECTED successfully!")
    except Exception as e:
        print(f"Connection Error: {e}")
        return

    # --- Nested Logic (Uses 'client' from this scope) ---
    def door_cycle():
        """Opens door for exactly 10 seconds, then closes."""
        global DOOR_BUSY
        DOOR_BUSY = True
        
        print("*** OPENING DOOR (Servo -> 90°) ***")
        
        # 1. Notify Dashboard: OPEN
        client.publish(AWS_TOPIC_STATUS, json.dumps({"event": "Door Update", "status": "OPEN", "timestamp": time.strftime("%H:%M:%S")}), 1)
        
        if HARDWARE_MODE:
            _move_servo(90)
            
        print("... Keeping Door OPEN for 10s ...")
        time.sleep(10)
        
        print("*** CLOSING DOOR (Servo -> 0°) ***")
        
        # 2. Notify Dashboard: CLOSED
        client.publish(AWS_TOPIC_STATUS, json.dumps({"event": "Door Update", "status": "CLOSED", "timestamp": time.strftime("%H:%M:%S")}), 1)

        if HARDWARE_MODE:
            _move_servo(0)
            
        DOOR_BUSY = False
        print("... Ready for Next Person ...")

    def on_aws_message(client_ign, userdata, message):
        global DOOR_BUSY
        try:
            payload_str = message.payload.decode('utf-8')
            payload = json.loads(payload_str)
            event_type = payload.get("event")

            if event_type == "Person Detected":
                name = payload.get("name", "Unknown")
                
                if not DOOR_BUSY:
                    print(f"*** ACCESS GRANTED: {name} ***")
                    threading.Thread(target=door_cycle).start()
                else:
                    print(f"Ignored detection of {name} (Door is BUSY)")
                
        except Exception as e:
            print(f"Error processing message: {e}")

    # Subscribe & Loop
    try:
        client.subscribe(AWS_TOPIC_CAMERA, 1, on_aws_message)
        print(f"[AWS] Subscribed to: {AWS_TOPIC_CAMERA}")
        while True:
            time.sleep(1)
            
    except Exception as e:
        print(f"[AWS] Runtime Error: {e}")
    finally:
        if HARDWARE_MODE:
            print("[Hardware] Cleaning up GPIO...")
            servo.stop()
            GPIO.cleanup()
            print("[Hardware] Cleanup Complete.")

if __name__ == "__main__":
    main()

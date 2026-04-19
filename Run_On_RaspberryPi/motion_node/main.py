import json
import time
import os
from datetime import datetime

# Add parent directory to path to import iot_utils
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import iot_utils

# AWS Configuration
AWS_TOPIC = "home/sensors/motion"

def main():
    print("=== Motion Sensor (AWS Edition) ===")
    
    # 1. Setup AWS MQTT
    client = iot_utils.create_mqtt_client("SmartHomeMotion")
    if not client:
        print("Cannot start: MQTT initialization failed.")
        return

    try:
        print(f"[AWS] Connecting...")
        client.connect()
        print("[AWS] CONNECTED successfully!")
    except Exception as e:
        print(f"Connection Error: {e}")
        return

    # 2. Setup Hardware
    HARDWARE_MODE = False
    PIR_PIN = 4
    
    try:
        import RPi.GPIO as GPIO
        HARDWARE_MODE = True
        GPIO.setmode(GPIO.BCM)
        # Use Pull-Down to avoid false positives if wire is loose
        GPIO.setup(PIR_PIN, GPIO.IN, pull_up_down=GPIO.PUD_DOWN) 
        print("[Motion] Running on RASPBERRY PI (Pin 4)")
    except ImportError:
        print("[Motion] Running on PC (Simulation Mode - Press Enter)")

    # 3. Define Callback
    last_motion_time = 0
    MOTION_COOLDOWN = 5.0
    
    def motion_detected(channel=None):
        nonlocal last_motion_time
        current_time = time.time()
        
        if (current_time - last_motion_time) < MOTION_COOLDOWN:
            return # Ignore spam
            
        last_motion_time = current_time
        
        payload = {
            "event": "Motion Detected",
            "location": "Front Door",
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        client.publish(AWS_TOPIC, json.dumps(payload), 1)
        print(f"[AWS] Sent MOTION DETECTED! ({datetime.now().strftime('%H:%M:%S')})")

    # 4. Run Loop
    try:
        if HARDWARE_MODE:
            try:
                # Real Hardware: Try Interrupts first
                GPIO.add_event_detect(PIR_PIN, GPIO.RISING, callback=motion_detected, bouncetime=300)
                print("[Motion] Hardware Interrupts Enabled.")
                while True:
                    time.sleep(1) # Keep script alive
            except RuntimeError as e:
                print(f"[Hardware] Warning: Edge detection failed ({e}). Switching to Polling Mode.")
                
                # Fallback: Manual Polling Loop
                last_state = GPIO.input(PIR_PIN)
                while True:
                    current_state = GPIO.input(PIR_PIN)
                    if current_state and not last_state: # RISING edge
                        motion_detected()
                    
                    last_state = current_state
                    time.sleep(0.1) # Check 10 times per second
                
        else:
            # Simulation: Use Keyboard
            while True:
                input()
                motion_detected()
                
    except KeyboardInterrupt:
        pass
    except Exception as e:
        print(f"Error: {e}")
    finally:
        if HARDWARE_MODE:
            print("[Hardware] Cleaning up GPIO...")
            GPIO.cleanup()
            print("[Hardware] Cleanup Complete.")

if __name__ == "__main__":
    main()
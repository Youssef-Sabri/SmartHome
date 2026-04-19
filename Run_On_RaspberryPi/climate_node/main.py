import json
import time
import random
import os
from datetime import datetime

# Add parent directory to path to import iot_utils
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import iot_utils

# AWS Configuration
AWS_TOPIC = "home/sensors/climate"

def main():
    print("=== Climate Sensor (AWS Edition) ===")
    
    # 1. Setup AWS MQTT
    client = iot_utils.create_mqtt_client("SmartHomeClimate_Hub")
    if not client:
        print("Cannot start: MQTT initialization failed.")
        return

    print(f"[AWS] Connecting to {iot_utils.AWS_ENDPOINT}...")
    try:
        client.connect()
        print("[AWS] CONNECTED successfully!")
    except Exception as e:
        print(f"Connection Error: {e}")
        return
    
    HARDWARE_MODE = False
    USE_LEGACY_LIB = False
    dht_device = None

    # Try Modern Library First
    try:
        import board
        import adafruit_dht
        dht_device = adafruit_dht.DHT11(board.D17)
        HARDWARE_MODE = True
        print("[Climate] Running on RASPBERRY PI (GPIO 17)")
    except Exception:
        # Fallback if library missing OR hardware init fails
        pass
        # Fallback to Legacy Library
        try:
            import Adafruit_DHT
            SENSOR_TYPE = Adafruit_DHT.DHT11
            DHT_PIN = 17
            HARDWARE_MODE = True
            USE_LEGACY_LIB = True
            print("[Climate] Running on RASPBERRY PI (Legacy Lib - GPIO 17)")
        except ImportError as e:
            print(f"[Climate] Running on PC (Simulation Mode) - Reason: {e}")

    print("Publishing Temperature data every 10 seconds...")
    while True:
        try:
            if HARDWARE_MODE:
                if USE_LEGACY_LIB:
                    # Legacy Reading (Adafruit_DHT)
                    humidity, temp = Adafruit_DHT.read_retry(SENSOR_TYPE, DHT_PIN)
                else:
                    # Modern Reading (adafruit_dht)
                    try:
                        temp = dht_device.temperature
                        humidity = dht_device.humidity
                    except RuntimeError as error:
                        # DHT sensors are hard to read, just keep going
                        time.sleep(2.0)
                        continue
                    except Exception as error:
                        dht_device.exit()
                        raise error

                if humidity is None or temp is None:
                    print("Failed to read DHT11")
                    time.sleep(2)
                    continue
            else:
                # Simulation
                temp = round(random.uniform(20.0, 30.0), 1)
                humidity = random.randint(30, 60)
            
            payload = {
                "event": "Climate Update",
                "temperature": temp,
                "humidity": humidity,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            
            client.publish(AWS_TOPIC, json.dumps(payload), 1)
            print(f"[AWS] T: {temp}°C | H: {humidity}%")
            time.sleep(10)
            
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"Loop Error: {e}")
            time.sleep(5)

if __name__ == "__main__":
    main()

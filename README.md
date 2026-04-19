# 🏠 Smart Home Dashboard (Simulation & Production)

This project is a comprehensive Smart Home system that integrates Raspberry Pi sensors with an AWS IoT Cloud Dashboard. It features a **Dual-Mode Architecture**:

1.  **Production Mode**: Connects to real AWS IoT Core using MQTT and Device Shadows.
2.  **Simulation Mode**: Runs locally without AWS credentials by using a custom Python Broker.

---

## 🛠️ 1. Prerequisites

### Software
- **Python 3.7+** (on Pi or PC)
- **Node.js/NPM** (for dashboard local server, optional)
- **Libraries**:
  ```bash
  pip install flask flask-socketio flask-cors requests python-socketio opencv-python numpy
  # For real Pi Hardware:
  pip install RPi.GPIO adafruit-circuitpython-dht
  ```

---

## 📂 2. Project Structure
- `Cloud_Dashboard/`: The web interface (HTML/JS).
- `Run_On_RaspberryPi/`: 
  - `camera_node/`: Face recognition & streaming.
  - `climate_node/`: DHT11 (Temp/Humidity) data.
  - `light_node/`: LED/Relay Control (Shadow Sync).
  - `motion_node/`: PIR sensor alerts.
  - `iot_utils.py`: Centralized AWS/Simulation management.
- `simulation_broker.py`: The local relay/broker for Simulation Mode.

---

## ☁️ 3. AWS IoT Setup (Production Only)

To run the system in Production Mode, you must replace the placeholders with your actual AWS credentials. **Note:** Simulation mode is active by default as long as placeholders exist.

### Step A: Configure Dashboard
Edit [`Cloud_Dashboard/aws-configuration.js`](file:///c:/Users/youss/Desktop/Projects/Smart_home/Cloud_Dashboard/aws-configuration.js):
- Replace `YOUR_COGNITO_IDENTITY_POOL_ID` with your Cognito ID.
- Replace `YOUR_AWS_IOT_ENDPOINT` with your AWS IoT Data Endpoint.

### Step B: Configure Python Nodes
Edit [`Run_On_RaspberryPi/iot_utils.py`](file:///c:/Users/youss/Desktop/Projects/Smart_home/Run_On_RaspberryPi/iot_utils.py):
- Replace `AWS_ENDPOINT = "YOUR_AWS_IOT_ENDPOINT"` (Line 8).

### Step C: Certificates
Download your AWS certificates and paste their contents into the [`certs/`](file:///c:/Users/youss/Desktop/Projects/Smart_home/Run_On_RaspberryPi/certs/) folder.
- `AmazonRootCA.pem`
- `certificate.pem.crt`
- `private.pem.key`

---

## 🔌 4. Sensor & Hardware Setup

If running on a real Raspberry Pi, use the following wiring:

| Component | Sensor Model | GPIO Pin (BCM) | Pin Name |
| :--- | :--- | :--- | :--- |
| **Motion** | PIR HC-SR501 | **4** | G4 |
| **Climate** | DHT11 / DHT22 | **17** | G17 |
| **Light** | LED / Relay | **23** | G23 |
| **Gateway** | Servo Motor | **18** | G18 (PWM) |
| **Camera** | Pi Camera / USB | **USB/CSI** | N/A |

---

## 🚀 5. Final Running Steps

### 💻 Option A: Running Local Simulation (Persistent State)
1.  **Start the Broker**: Run `python simulation_broker.py`.
    - This creates a local server on port 5001.
    - **Persistence**: It saves your device state to `shadow_state.json`. If you stop the simulation and restart it, your light settings will be restored!
2.  **Start Nodes**: Run `python main.py` in each node subdirectory.
3.  **Open Dashboard**: Simply open `Cloud_Dashboard/index.html` in your browser.
    - **Shadow Concept**: The dashboard now follows a "True Shadow" lifecycle. It publishes a `desired` state and waits for the broker to confirm the `reported` state before updating the UI.

### 🍓 Option B: Running on Raspberry Pi (Production)
1.  **Setup AWS**: Ensure all credentials in Step 3 are filled.
2.  **Install Requirements**: `pip install -r Run_On_RaspberryPi/pi_requirements.txt`.
3.  **Launch Nodes**: 
    ```bash
    python motion_node/main.py
    python climate_node/main.py
    python light_node/main.py
    python camera_node/main.py
    python gateway_node/main.py
    ```

---

## 🌐 6. Dashboard Deployment (AWS)

Since the dashboard is a static web app (HTML/JS), you can host it on AWS for **global access**:

### Option 1: AWS S3 (Static Website Hosting)
1. Create an S3 bucket (e.g., `my-smart-home-dashboard`).
2. Upload all files from the `Cloud_Dashboard/` folder.
3. Enable **Static Website Hosting** in the bucket properties.
4. Set the **Bucket Policy** to allow public reads.

### Option 2: AWS Amplify (Recommended)
1. Push your code to GitHub.
2. Connect your repository to **AWS Amplify**.
3. Amplify will automatically deploy and provide a secure `https://` link.

---

## 🎬 7. Camera Streaming (Remote Access)
1. **Local Feed**: Access via `http://<pi-ip>:5000/video_feed`.
2. **Public Tunnel**: If `cloudflared` is installed, the Camera Node generates a temporary link automatically. 
   - Watch for `🌍 PUBLIC STREAM URL: https://...trycloudflare.com`.
   - Update `Cloud_Dashboard/video-config.js` with this URL.

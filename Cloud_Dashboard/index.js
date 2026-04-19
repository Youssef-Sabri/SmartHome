// AWS IoT MQTT Client for Cloud Dashboard
// This connects to AWS IoT Core and subscribes to smart home sensor topics

// Attempt to load SDK from Browserify bundle
let AWSIoTData;
try {
    // If the bundle exposes a global 'require', use it to get the SDK
    AWSIoTData = require('aws-iot-device-sdk');
} catch (e) {
    // Fallback if global require is missing or fails (e.g. standalone bundle)
    AWSIoTData = window.AWSIoTData;
}

if (!AWSIoTData) {
    console.error("Critical: AWS IoT Data SDK not found. Check library loading.");
}

let mqttClient = null;
let eventHistory = [];
let motionTimeout = null;

// DOM Elements
const connectionStatus = document.getElementById('connection-status');
const doorIcon = document.getElementById('status-icon');
const doorStatusText = document.getElementById('status-text');
const doorEventLog = document.getElementById('door-event-log');
const tempVal = document.getElementById('temp-val');
const humVal = document.getElementById('hum-val');
const motionIcon = document.getElementById('motion-icon');
const motionStatus = document.getElementById('motion-status');
const motionBadge = document.getElementById('motion-badge');
const motionLast = document.getElementById('motion-last');
const historyBody = document.getElementById('history-body');

// Light Control Elements
const lightIcon = document.getElementById('light-icon');
const lightStatus = document.getElementById('light-status');
const lightBadge = document.getElementById('light-badge');
const btnToggleLight = document.getElementById('btn-toggle-light');
let isLightOn = false;

// Initialize AWS IoT connection
function initAWSIoT() {
    // 1. Check for Simulation Mode
    if (AWSConfiguration.poolId.includes("YOUR_")) {
        console.log("Sim Mode: AWS Configuration is using placeholders. Falling back to Local Simulation...");
        initLocalSimulation();
        return;
    }

    // 2. Standard AWS Initialization
    AWS.config.region = AWSConfiguration.region;
    AWS.config.credentials = new AWS.CognitoIdentityCredentials({
        IdentityPoolId: AWSConfiguration.poolId
    });

    AWS.config.credentials.get(function (err) {
        if (err) {
            console.error('Error retrieving credentials:', err);
            updateConnectionStatus('ERROR', 'Failed to authenticate');
            return;
        }

        console.log('Successfully retrieved credentials');
        connectToAWSIoT();
    });
}

// --- LOCAL SIMULATION MODE ---
let simSocket = null;
function initLocalSimulation() {
    updateConnectionStatus('CONNECTED', 'LOCAL SIM ONLINE');
    
    // Connect to the Simulation Broker
    const brokerUrl = "http://localhost:5001";
    console.log("Connecting to Local Simulation Broker at:", brokerUrl);
    
    simSocket = io(brokerUrl);
    
    simSocket.on('connect', () => {
        console.log("Connected to Local Simulation Broker via SocketIO");
        updateConnectionStatus('CONNECTED', 'LOCAL SIM ONLINE');
    });

    // Mimic AWS MQTT "Subscriptions"
    // We listen for the same topics used in the real AWS MQTT Client
    const sensorTopics = [
        'home/sensors/camera',
        'home/sensors/motion',
        'home/sensors/climate',
        'home/sensors/door',
        '$aws/things/SmartHomeHub/shadow/update/accepted',
        '$aws/things/SmartHomeHub/shadow/get/accepted'
    ];

    sensorTopics.forEach(topic => {
        simSocket.on(topic, (payload) => {
            console.log(`[SIM-RECEIVE] ${topic}:`, payload);
            handleMessage(topic, JSON.stringify(payload));
        });
    });

    // --- PHASE 3: Request Initial State for Persistence ---
    console.log("Requesting initial house state (Shadow Get)...");
    simSocket.emit('publish', {
        topic: '$aws/things/SmartHomeHub/shadow/get',
        payload: {},
        client_id: 'Dashboard_Init_Sync'
    });

    addHistoryEvent({
        time: getCurrentTime(),
        type: 'SYSTEM',
        message: 'Dashboard connected to LOCAL Simulation Hub'
    });
}

// Connect to AWS IoT Core
function connectToAWSIoT() {
    const clientId = 'cloud-dashboard-' + Math.floor(Math.random() * 100000);

    // Create AWS IoT device
    mqttClient = AWSIoTData.device({
        region: AWS.config.region,
        host: AWSConfiguration.endpoint,
        clientId: clientId,
        protocol: 'wss',
        maximumReconnectTimeMs: 8000,
        debug: false,
        accessKeyId: AWS.config.credentials.accessKeyId,
        secretKey: AWS.config.credentials.secretAccessKey,
        sessionToken: AWS.config.credentials.sessionToken
    });

    // Connection handlers
    mqttClient.on('connect', function () {
        console.log('Connected to AWS IoT');
        updateConnectionStatus('CONNECTED', 'SYSTEM ONLINE');

        // Subscribe to all sensor topics
        mqttClient.subscribe('home/sensors/#');
        console.log('Subscribed to home/sensors/#');

        // Subscribe to Gateway Shadow
        mqttClient.subscribe('$aws/things/SmartHomeHub/shadow/update/accepted');
        mqttClient.subscribe('$aws/things/SmartHomeHub/shadow/get/accepted');
        console.log('Subscribed to SmartHomeHub Shadow');

        // Fetch Initial State
        // Fetch Initial State
        mqttClient.publish('$aws/things/SmartHomeHub/shadow/get', ''); // Fetch state

        addHistoryEvent({
            time: getCurrentTime(),
            type: 'SYSTEM',
            message: 'Dashboard connected to AWS IoT Core'
        });
    });

    mqttClient.on('message', function (topic, payload) {
        console.log('Message received:', topic, payload.toString());
        handleMessage(topic, payload.toString());
    });

    mqttClient.on('error', function (error) {
        console.error('MQTT Error:', error);
        updateConnectionStatus('ERROR', 'CONNECTION ERROR');
    });

    mqttClient.on('reconnect', function () {
        console.log('Reconnecting...');
        updateConnectionStatus('RECONNECTING', 'RECONNECTING...');
    });

    mqttClient.on('offline', function () {
        console.log('Client offline');
        updateConnectionStatus('OFFLINE', 'OFFLINE');
    });

    mqttClient.on('close', function () {
        console.log('Connection closed');
        updateConnectionStatus('DISCONNECTED', 'DISCONNECTED');
    });
}

// Handle incoming MQTT messages
function handleMessage(topic, payloadString) {
    try {
        const payload = JSON.parse(payloadString);
        const eventType = payload.event || '';
        const timestamp = getCurrentTime();

        // Handle Camera/Face Recognition Events
        if (eventType.includes('Person')) {
            const name = payload.name || 'Unknown';
            console.log('Face detected:', name);

            // Update door status to open
            updateDoorStatus('OPEN', `Welcome ${name}`);

            // Add to history
            addHistoryEvent({
                time: timestamp,
                type: 'CAMERA',
                message: `Face ID: ${name} - Access Granted`
            });
        }

        // Handle Door Status Updates
        else if (eventType.includes('Door Update')) {
            const status = payload.status || 'CLOSED';
            console.log('Door status:', status);

            if (status === 'OPEN') {
                setTimeout(() => {
                    updateDoorStatus('OPEN', 'Door Unlocked');
                }, 2000);
            } else {
                updateDoorStatus('CLOSED', 'System Secured');
            }
        }

        // Handle Motion Sensor Events
        else if (eventType.includes('Motion')) {
            console.log('Motion detected');

            updateMotionStatus(true, timestamp);

            // Add to history
            addHistoryEvent({
                time: timestamp,
                type: 'MOTION',
                message: 'Motion detected at Front Door'
            });
        }

        // Handle Climate Sensor Data
        else if (eventType.includes('Climate')) {
            const temp = payload.temperature || '--';
            const hum = payload.humidity || '--';
            console.log('Climate data:', temp, hum);

            updateClimateData(temp, hum);
        }

        // Handle Shadow Updates
        else if (topic.includes('/shadow/')) {
            console.log("Shadow Update:", payload);
            
            // Standard Shadow structure: { "state": { "reported": { ... } } }
            if (payload.state && payload.state.reported && payload.state.reported.lights) {
                const state = payload.state.reported.lights;
                console.log("[Shadow] Confirming Light state from persistent storage:", state);
                updateLightUI(state === 'ON');
            }
        }

    } catch (error) {
        console.error('Error parsing message:', error);
    }
}

// Update connection status in UI
function updateConnectionStatus(state, message) {
    connectionStatus.textContent = message;

    if (state === 'CONNECTED') {
        connectionStatus.classList.add('connected');
    } else {
        connectionStatus.classList.remove('connected');
    }
}

// Update door status in UI
function updateDoorStatus(status, message) {
    doorIcon.className = 'status-icon-box';

    if (status === 'OPEN') {
        doorIcon.classList.add('config-open');
        doorIcon.innerHTML = '<i class="fas fa-door-open"></i>';
        doorStatusText.textContent = 'Access Granted';
        doorEventLog.textContent = message;
    } else {
        doorIcon.classList.add('config-locked');
        doorIcon.innerHTML = '<i class="fas fa-lock"></i>';
        doorStatusText.textContent = 'System Secured';
        doorEventLog.textContent = message;
    }
}

// Update motion sensor status in UI
function updateMotionStatus(active, timestamp) {
    if (motionTimeout) clearTimeout(motionTimeout);

    if (active) {
        motionIcon.style.background = 'var(--warning)';
        motionIcon.style.color = 'white';
        motionIcon.style.boxShadow = '0 4px 12px rgba(255, 209, 102, 0.4)';
        motionStatus.textContent = 'Motion Triggered!';
        motionBadge.style.background = 'var(--warning)';
        motionBadge.textContent = 'DETECTED';
        motionLast.textContent = timestamp;

        // Auto-reset after 3 seconds
        motionTimeout = setTimeout(() => {
            motionIcon.style.background = '#f1f3f5';
            motionIcon.style.color = '#adb5bd';
            motionIcon.style.boxShadow = 'none';
            motionStatus.textContent = 'Area Clear';
            motionBadge.style.background = '#ccc';
            motionBadge.textContent = 'NO MOTION';
        }, 3000);
    }
}

// Update climate data in UI
function updateClimateData(temp, humidity) {
    tempVal.textContent = temp + '°';
    humVal.textContent = humidity + '%';
    updateChart(temp, humidity);
}

// Update Light UI
function updateLightUI(isOn) {
    isLightOn = isOn;
    if (isOn) {
        lightIcon.style.background = 'var(--warning)';
        lightIcon.style.color = 'white';
        lightIcon.style.boxShadow = '0 4px 12px rgba(255, 209, 102, 0.4)';
        lightStatus.textContent = 'Light is ON';
        lightBadge.style.background = 'var(--warning)';
        lightBadge.textContent = 'ON';

        btnToggleLight.textContent = 'TURN OFF';
        btnToggleLight.style.background = 'var(--danger)';
        btnToggleLight.style.color = 'white';
    } else {
        lightIcon.style.background = '#f1f3f5';
        lightIcon.style.color = '#adb5bd';
        lightIcon.style.boxShadow = 'none';
        lightStatus.textContent = 'Light is OFF';
        lightBadge.style.background = '#ccc';
        lightBadge.textContent = 'OFF';

        btnToggleLight.textContent = 'TURN ON';
        btnToggleLight.style.background = 'var(--primary)'; // Revert to primary for "Turn On"
        btnToggleLight.style.color = 'white';
    }
}

// Toggle Light (Publish to Shadow)
window.toggleLight = function () { // Expose to global scope
    const newState = isLightOn ? 'OFF' : 'ON';
    console.log("Toggling light to:", newState);

    const payload = JSON.stringify({
        "state": {
            "desired": {
                "lights": newState
            }
        }
    });

    if (mqttClient) {
        mqttClient.publish('$aws/things/SmartHomeHub/shadow/update', payload);
    } else if (simSocket) {
        // Use SocketIO to bypass CORS/file:// browser security
        simSocket.emit('publish', {
            topic: '$aws/things/SmartHomeHub/shadow/update',
            payload: JSON.parse(payload),
            client_id: 'Dashboard_Socket'
        });
    }
}

// Chart.js Configuration
let climateChart = null;
const maxDataPoints = 20;

function initChart() {
    const ctx = document.getElementById('climateChart').getContext('2d');

    // Gradient for Temperature
    const gradientTemp = ctx.createLinearGradient(0, 0, 0, 400);
    gradientTemp.addColorStop(0, 'rgba(239, 71, 111, 0.5)');
    gradientTemp.addColorStop(1, 'rgba(239, 71, 111, 0.0)');

    // Gradient for Humidity
    const gradientHum = ctx.createLinearGradient(0, 0, 0, 400);
    gradientHum.addColorStop(0, 'rgba(67, 97, 238, 0.5)');
    gradientHum.addColorStop(1, 'rgba(67, 97, 238, 0.0)');

    climateChart = new Chart(ctx, {
        type: 'line',
        data: {
            labels: [], // Time labels
            datasets: [{
                label: 'Temperature (°C)',
                data: [],
                borderColor: '#ef476f',
                backgroundColor: gradientTemp,
                borderWidth: 2,
                tension: 0.4,
                fill: true,
                pointRadius: 0,
                pointHoverRadius: 6
            }, {
                label: 'Humidity (%)',
                data: [],
                borderColor: '#4361ee',
                backgroundColor: gradientHum,
                borderWidth: 2,
                tension: 0.4,
                fill: true,
                pointRadius: 0,
                pointHoverRadius: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    position: 'top',
                    align: 'end',
                    labels: {
                        usePointStyle: true,
                        boxWidth: 8
                    }
                }
            },
            scales: {
                x: {
                    display: false // Hide x-axis labels for clean look
                },
                y: {
                    beginAtZero: false,
                    grid: {
                        color: 'rgba(0,0,0,0.05)'
                    }
                }
            },
            interaction: {
                intersect: false,
                mode: 'index'
            }
        }
    });
}

function updateChart(temp, hum) {
    if (!climateChart) return;

    const now = getCurrentTime();

    // Add new data
    climateChart.data.labels.push(now);
    climateChart.data.datasets[0].data.push(temp);
    climateChart.data.datasets[1].data.push(hum);

    // Remove old data if limit exceeded
    if (climateChart.data.labels.length > maxDataPoints) {
        climateChart.data.labels.shift();
        climateChart.data.datasets[0].data.shift();
        climateChart.data.datasets[1].data.shift();
    }

    climateChart.update();
}

// Add event to history
function addHistoryEvent(event) {
    eventHistory.unshift(event);
    if (eventHistory.length > 50) {
        eventHistory.pop();
    }

    renderHistoryTable();
}

// Render history table (Secure implementation)
function renderHistoryTable() {
    if (eventHistory.length === 0) {
        historyBody.innerHTML = '';
        const emptyRow = document.createElement('tr');
        const emptyCell = document.createElement('td');
        emptyCell.colSpan = 3;
        emptyCell.style.padding = '20px';
        emptyCell.style.textAlign = 'center';
        emptyCell.style.color = 'var(--text-second)';
        emptyCell.textContent = 'No events recorded yet...';
        emptyRow.appendChild(emptyCell);
        historyBody.appendChild(emptyRow);
        return;
    }

    historyBody.innerHTML = '';

    eventHistory.forEach(event => {
        const row = document.createElement('tr');
        row.style.borderBottom = '1px solid #f8f9fa';

        const timeCell = document.createElement('td');
        timeCell.style.padding = '12px';
        timeCell.style.whiteSpace = 'nowrap';
        timeCell.style.color = 'var(--text-second)';
        timeCell.style.fontSize = '13px';
        timeCell.textContent = event.time;

        const typeCell = document.createElement('td');
        typeCell.style.padding = '12px';
        typeCell.style.fontWeight = '600';
        
        let typeColor = 'var(--primary)';
        let iconClass = 'fas fa-info-circle';
        
        if (event.type === 'CAMERA') {
            typeColor = 'var(--success)';
            iconClass = 'fas fa-id-badge';
        } else if (event.type === 'MOTION') {
            typeColor = 'var(--warning)';
            iconClass = 'fas fa-walking';
        }
        
        typeCell.style.color = typeColor;
        typeCell.innerHTML = `<i class="${iconClass}"></i> ${event.type}`; // Static icon classes are safe

        const messageCell = document.createElement('td');
        messageCell.style.padding = '12px';
        messageCell.textContent = event.message; // SECURE: uses textContent

        row.appendChild(timeCell);
        row.appendChild(typeCell);
        row.appendChild(messageCell);
        historyBody.appendChild(row);
    });
}

// Get current time string
function getCurrentTime() {
    const now = new Date();
    return now.getHours().toString().padStart(2, '0') + ':' +
        now.getMinutes().toString().padStart(2, '0') + ':' +
        now.getSeconds().toString().padStart(2, '0');
}

// --- Custom Modal Logic ---
let currentSnapshot = null;

function openModal() {
    document.getElementById('reg-modal').style.display = 'flex';
    resetCapture();
}

function closeModal() {
    document.getElementById('reg-modal').style.display = 'none';
}

function resetCapture() {
    currentSnapshot = null;
    document.getElementById('snapshot-preview').style.display = 'none';
    document.getElementById('preview-placeholder').style.display = 'block';
    document.getElementById('scan-btns').style.display = 'flex';
    document.getElementById('save-btns').style.display = 'none';
    document.getElementById('reg-name').value = '';
}

// Capture Snapshot (for modal)
function captureSnapshot() {
    const btnRow = document.getElementById('scan-btns');
    if (!btnRow) return;

    // Add loading effect
    btnRow.style.opacity = '0.5';
    document.body.style.cursor = 'wait';

    const baseUrl = (typeof VideoConfig !== 'undefined') ? VideoConfig.streamUrl : '';

    fetch(baseUrl + '/get_snapshot', {
        headers: {
            'ngrok-skip-browser-warning': 'true'
        }
    })
    .then(response => {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
    })
    .then(data => {
        if (data.error) throw new Error(data.error);

        currentSnapshot = data.image; // Base64 string

        const img = document.getElementById('snapshot-preview');
        img.src = "data:image/jpeg;base64," + currentSnapshot;
        img.style.display = 'block';

        document.getElementById('preview-placeholder').style.display = 'none';
        document.getElementById('scan-btns').style.display = 'none';
        document.getElementById('save-btns').style.display = 'flex';
    })
    .catch(err => {
        console.error("Capture Failed:", err);
        alert("Error capturing image: " + err.message + "\n\nMake sure Camera Node is running and configured!");
    })
    .finally(() => {
        btnRow.style.opacity = '1';
        document.body.style.cursor = 'default';
    });
}

// Confirm Registration
function confirmRegistration() {
    let name = document.getElementById('reg-name').value;
    
    // Security: Input Sanitization & Validation
    name = name.trim().replace(/[<>"/\\;]/g, ""); // Remove potentially dangerous chars
    
    if (!name) {
        alert("Please enter a valid name!");
        return;
    }
    
    if (name.length > 50) {
        alert("Name is too long (max 50 chars)!");
        return;
    }

    if (!currentSnapshot) {
        alert("No snapshot captured!");
        return;
    }

    const payload = {
        name: name,
        image: currentSnapshot
    };

    const baseUrl = (typeof VideoConfig !== 'undefined') ? VideoConfig.streamUrl : '';

    fetch(baseUrl + '/register_face', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'ngrok-skip-browser-warning': 'true'
        },
        body: JSON.stringify(payload)
    })
        .then(response => response.json())
        .then(data => {
            if (data.error) throw new Error(data.error);
            alert("Success: " + data.message);
            closeModal();
        })
        .catch(err => {
            console.error("Registration Error:", err);
            alert("Registration Failed: " + err.message);
        });
}

// Initialize on page load
window.addEventListener('DOMContentLoaded', function () {
    console.log('Cloud Dashboard initializing...');

    // Initialize Video Stream (only if configured)
    if (typeof VideoConfig !== 'undefined' && VideoConfig.streamUrl) {
        const videoImg = document.getElementById('live-video');

        if (videoImg) {
            console.log("Starting secure video link to:", VideoConfig.streamUrl);

            // Check if using a Tunnel (Ngrok/Cloudflare) - needs header bypass or snapshot polling for reliability
            if (VideoConfig.streamUrl.includes("ngrok") || VideoConfig.streamUrl.includes("trycloudflare")) {
                console.log("Tunnel Detected (Ngrok/Cloudflare): Using snapshot polling to ensure reliable stream.");

                let hasAlerted = false;

                // Poll for snapshots every 500ms (2 FPS)
                // This allows us to inject the 'ngrok-skip-browser-warning' header
                setInterval(() => {
                    fetch(VideoConfig.streamUrl + '/get_snapshot', {
                        headers: {
                            'ngrok-skip-browser-warning': 'true'
                        }
                    })
                        .then(res => {
                            if (!res.ok) throw new Error("HTTP " + res.status);
                            return res.json();
                        })
                        .then(data => {
                            if (data.image) {
                                videoImg.src = "data:image/jpeg;base64," + data.image;
                                videoImg.style.display = 'block'; // Force visibility in case onerror hid it
                                // Hide error placeholder if successful
                                document.getElementById('cam-placeholder').style.display = 'none';
                            } else {
                                // console.warn("Stream Poll: No image data");
                            }
                        })
                        .catch(err => {
                            if (!hasAlerted) {
                                console.error("Stream poll error:", err);
                                // alert("Video Error: " + err.message + "\nCheck console (F12) for details.");
                                hasAlerted = true;
                            }
                        });
                }, 250); // 250ms = 4 FPS (Safe for Free Ngrok limit of 360 req/min)

            } else {
                // Standard Local Stream (MJPEG)
                const streamSource = VideoConfig.streamUrl + "/video_feed";
                videoImg.style.display = 'block'; // Ensure it is visible!
                videoImg.src = streamSource;

                videoImg.onerror = function () {
                    console.error("Failed to load video stream from:", streamSource);
                    // Show valid fallback or keep placeholder
                    document.getElementById('cam-placeholder').style.display = 'flex';
                    // Optional: Retry logic could go here
                };

                videoImg.onload = function () {
                    document.getElementById('cam-placeholder').style.display = 'none';
                };
            }
        }
    } else {
        console.warn("VideoConfig not found or streamUrl missing. Video may not load.");
    }

    initChart();
    initAWSIoT();
});

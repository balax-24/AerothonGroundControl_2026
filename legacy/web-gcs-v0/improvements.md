# ADDC Drone Website Improvements

## What's Been Enhanced

### 1. **Enhanced Telemetry Display**
- ✅ Added **Voltage** display (shows battery voltage in Volts)
- ✅ Added **Roll & Pitch** attitude indicators
- ✅ Added **GPS Fix Type** with color coding (NO FIX, 2D FIX, 3D FIX, RTK)
- ✅ Added **Satellite Count** display
- ✅ Added **Armed Status** indicator (ARMED/DISARMED)
- ✅ Added **System Messages** from Mission Planner
- ✅ Improved layout with better spacing and icons

### 2. **QR Scan Integration**
- ✅ Added **QR Scans** section in seller portal
- ✅ Real-time display of QR codes detected by the Flutter app
- ✅ Shows QR data, timestamp, and formatted date
- ✅ Auto-updates when new QR codes are detected
- ✅ Scrollable list showing last 10 QR scans

### 3. **UI/UX Improvements**
- ✅ Better card layouts with shadows
- ✅ Icons added to section headers
- ✅ Improved color coding for status indicators
- ✅ Better responsive design
- ✅ Enhanced visual hierarchy

### 4. **Python Backend Enhancements**
- ✅ Enhanced `drone_bridge.py` to capture more telemetry:
  - Yaw angle
  - Heading
  - Climb rate
  - Throttle percentage
- ✅ Better error handling
- ✅ More comprehensive telemetry data structure

## How It Works

### Mission Planner → Python Bridge → Website

1. **Mission Planner** sends MAVLink data via UDP port 14552
2. **drone_bridge.py** listens on UDP, extracts telemetry, forwards via WebSocket
3. **Website** connects to WebSocket (port 8765) and displays live data
4. **QR Scans** are sent from Flutter app to Firebase, displayed in seller portal

## Setup Instructions

1. **Start Python Bridge:**
   ```bash
   cd "Website/Drone"
   python drone_bridge.py
   ```

2. **Configure Mission Planner:**
   - Go to Settings → MAVLink
   - Set "Mirror Port" to: `192.168.4.2:14552` (or your server IP)
   - Enable "Mirror Port"

3. **Open Website:**
   - Open `Website/ADDC Drone/index.html` in browser
   - Login as seller (email: `seller@example.com`)
   - Enter WebSocket server address (usually `localhost` or your server IP)
   - Click "Connect"

4. **Start Flutter App:**
   - Run the Flutter QR scan app
   - Start scanning - QR codes will appear in seller portal

## Features

- **Real-time Telemetry:** All drone data updates live
- **QR Code Tracking:** See all scanned QR codes in real-time
- **Order Management:** View and manage orders
- **Mission Control:** Start/stop drone missions
- **Status Monitoring:** Comprehensive system status display

## Next Steps

- [ ] Add map integration (Google Maps/OpenStreetMap)
- [ ] Add camera feed integration
- [ ] Add mission planning interface
- [ ] Add data logging/export
- [ ] Add alerts/notifications for critical events

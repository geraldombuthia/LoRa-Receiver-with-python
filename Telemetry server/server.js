const express = require('express');

const app = express();
const PORT = 3000;

app.use(express.json());

// In-memory store of recent telemetry — useful for a future dashboard
const telemetryLog = [];
const MAX_LOG_SIZE = 100;

app.post('/telemetry', (req, res) => {
    const data = req.body;

    console.log("This is the raw bodyy");
    console.log(data);
    const timestamp = new Date().toISOString();

    const entry = { timestamp, ...data };
    telemetryLog.unshift(entry);
    if (telemetryLog.length > MAX_LOG_SIZE) {
        telemetryLog.pop();
    }

    console.log('--- Telemetry received ---');
    console.log(`time:           ${timestamp}`);
    console.log(`src_id:         0x${data.src_id?.toString(16).toUpperCase()}`);
    console.log(`dst_id:         0x${data.dst_id?.toString(16).toUpperCase()}`);
    console.log(`seq_num:        ${data.seq_num}`);
    console.log(`bme_temp:       ${data.bme_temp} °C`);
    console.log(`bme_humidity:   ${data.bme_humidity} %`);
    console.log(`bme_pressure:   ${data.bme_pressure} hPa`);
    console.log(`bme_altitude:   ${data.bme_altitude} m`);
    console.log(`dht_temp:       ${data.dht_temp} °C`);
    console.log(`dht_humidity:   ${data.dht_humidity} %`);
    console.log(`gps_lat:        ${data.gps_lat}`);
    console.log(`gps_lon:        ${data.gps_lon}`);
    console.log(`gps_alt:        ${data.gps_alt} m`);
    console.log(`gps_satellites: ${data.gps_satellites}`);
    console.log(`gps_fix:        ${data.gps_fix}`);
    console.log(`relay_active:   ${data.relay_active}`);
    console.log(`sensor_status:  0b${data.sensor_status?.toString(2).padStart(8, '0')}`);
    console.log('---------------------------\n');

    res.status(200).json({ status: 'ok', received: timestamp });
});

// Simple endpoint to view recent telemetry as JSON
app.get('/telemetry', (req, res) => {
    res.json(telemetryLog);
});

app.get('/', (req, res) => {
    res.send('LoRa telemetry server running. POST to /telemetry, GET /telemetry for recent log.');
});

app.listen(PORT, () => {
    console.log(`LoRa telemetry server listening on http://localhost:${PORT}`);
    console.log(`POST telemetry to http://localhost:${PORT}/telemetry`);
    console.log(`View recent telemetry at http://localhost:${PORT}/telemetry (GET)\n`);
});
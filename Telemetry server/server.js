const express = require('express');

const app = express();
const PORT = 3000;

app.use(express.json());

/*
 * Three distinct sources arrive on one endpoint:
 *
 *   1. OBC CUBESAT   packet_type 'cubesat'                     src 0x0001
 *      The satellite's own health telemetry. Derived state:
 *      attitude, rates, power, altitude. No raw BME environment.
 *
 *   2. EDGE DIRECT   packet_type 'telemetry', relayed_by null  src 0xC63E
 *      Heard straight from the IoT edge device by the ground station.
 *
 *   3. EDGE RELAYED  packet_type 'telemetry', relayed_by 0x0001
 *      Same edge packet, but it reached us wrapped inside an OBC
 *      downlink. Identical payload — the OBC never re-packs it.
 *      Both identities survive: src_id = edge, relayed_by = OBC.
 *
 * The two edge paths carry the SAME field set and must not be merged:
 * a packet arriving one way and not the other is the whole point of a
 * store-and-forward relay.
 */

// In-memory store of recent telemetry — useful for a future dashboard
const telemetryLog = [];
const MAX_LOG_SIZE = 100;

const stats = { obc: 0, edge_direct: 0, edge_relayed: 0, unknown: 0 };

// Edge seq numbers seen per path, so we can spot packets that only ever
// arrived via the relay — that set is the relay earning its keep.
const seenDirect = new Set();
const seenRelayed = new Set();

const hex = (v, w = 4) =>
  v === null || v === undefined
    ? 'n/a'
    : '0x' + v.toString(16).toUpperCase().padStart(w, '0');

const num = (v, digits = 2, unit = '') =>
  v === null || v === undefined ? '—' : `${Number(v).toFixed(digits)}${unit}`;

/** Which of the three paths did this record take? */
function classify(data) {
  if (!data || typeof data !== 'object') return 'unknown';
  if (data.packet_type === 'cubesat') return 'obc';
  if (data.packet_type === 'telemetry') {
    return data.relayed_by === null || data.relayed_by === undefined
      ? 'edge_direct'
      : 'edge_relayed';
  }
  return 'unknown';
}

// ---------------------------------------------------------------------
// Printers — one per source, each showing only fields that source has.
// ---------------------------------------------------------------------

function printOBC(t, timestamp) {
  console.log('\n╭─ OBC CUBESAT TELEMETRY ─────────────────────────');
  console.log(`│ time      ${timestamp}`);
  console.log(`│ src       ${hex(t.src_id)}  →  dst ${hex(t.dst_id)}   seq ${t.seq_num}`);
  console.log('├─ ADCS');
  console.log(`│   attitude   roll ${num(t.attitude_roll)}°  pitch ${num(t.attitude_pitch)}°  yaw ${num(t.attitude_yaw)}°`);
  console.log(`│   rate       ${num(t.angular_rate)} °/s   mode ${t.adcs_mode_name}`);
  console.log('├─ POWER');
  console.log(`│   solar ${t.current_solar}   load ${t.current_load}   voltage ${t.voltage}`);
  console.log(`│   uv ${t.uv_guva}   light ${t.light}`);
  console.log('├─ ENVIRONMENT');
  console.log(`│   altitude   ${num(t.bme_altitude, 2, ' m')}`);
  console.log(`│   dht        ${num(t.dht_temp, 1, ' °C')}   ${num(t.dht_humidity, 1, ' %')}`);
  console.log('├─ NAV');
  console.log(`│   gps        ${num(t.gps_lat, 6)}, ${num(t.gps_lon, 6)}   alt ${num(t.gps_alt, 1, ' m')}`);
  console.log(`│   sats ${t.gps_satellites}   fix ${t.gps_fix}`);
  console.log('├─ STATUS');
  console.log(`│   mode       ${t.mode}`);
  console.log(`│   sensors    ${hex(t.sensor_status, 3)}  [${(t.sensors_ok || []).join(', ')}]`);
  console.log('╰─────────────────────────────────────────────────');
}

function printEdge(t, timestamp, relayed) {
  const banner = relayed
    ? `─ EDGE TELEMETRY ⟪relayed via OBC ${hex(t.relayed_by)}⟫ ─────`
    : '─ EDGE TELEMETRY ⟪direct⟫ ───────────────────────';

  console.log(`\n╭${banner}`);
  console.log(`│ time      ${timestamp}`);
  console.log(`│ src       ${hex(t.src_id)}  →  dst ${hex(t.dst_id)}   seq ${t.seq_num}`);
  console.log(
    `│ path      ${hex(t.src_id)} ──LoRa──> ` +
      (relayed ? `${hex(t.relayed_by)} ──relay──> ground` : 'ground')
  );
  console.log('├─ ENVIRONMENT');
  console.log(`│   bme        ${num(t.bme_temp, 2, ' °C')}   ${num(t.bme_humidity, 1, ' %')}   ${num(t.bme_pressure, 2, ' hPa')}`);
  console.log(`│   dht        ${num(t.dht_temp, 1, ' °C')}   ${num(t.dht_humidity, 1, ' %')}`);
  console.log('├─ NAV');
  console.log(`│   gps        ${num(t.gps_lat, 6)}, ${num(t.gps_lon, 6)}   alt ${num(t.gps_alt, 1, ' m')}`);
  console.log(`│   sats ${t.gps_satellites}   fix ${t.gps_fix}`);
  console.log('├─ STATUS');
  console.log(`│   relay      ${t.relay_active}`);
  console.log(`│   sensors    ${hex(t.sensor_status, 3)}`);
  console.log('╰─────────────────────────────────────────────────');
}

function printStats() {
  const relayOnly = [...seenRelayed].filter((s) => !seenDirect.has(s));
  console.log(
    `── OBC ${stats.obc} | edge direct ${stats.edge_direct} | edge relayed ${stats.edge_relayed}` +
      (relayOnly.length ? ` | relay-only seqs: ${relayOnly.slice(-8).join(',')}` : '')
  );
}

// ---------------------------------------------------------------------

app.post('/telemetry', (req, res) => {
  const data = req.body;
  const timestamp = new Date().toISOString();
  const kind = classify(data);

  stats[kind] = (stats[kind] || 0) + 1;

  const entry = { timestamp, kind, ...data };
  telemetryLog.unshift(entry);
  if (telemetryLog.length > MAX_LOG_SIZE) {
    telemetryLog.pop();
  }

  switch (kind) {
    case 'obc':
      printOBC(data, timestamp);
      break;
    case 'edge_direct':
      seenDirect.add(data.seq_num);
      printEdge(data, timestamp, false);
      break;
    case 'edge_relayed':
      seenRelayed.add(data.seq_num);
      printEdge(data, timestamp, true);
      break;
    default:
      console.log(`\n[server] unrecognised packet_type: ${data.packet_type}`);
      console.log(data);
      break;
  }

  printStats();
  res.status(200).json({ status: 'ok', kind, received: timestamp });
});

// Recent telemetry as JSON. Optional ?kind=obc|edge_direct|edge_relayed
app.get('/telemetry', (req, res) => {
  const { kind } = req.query;
  res.json(kind ? telemetryLog.filter((e) => e.kind === kind) : telemetryLog);
});

app.get('/stats', (req, res) => {
  res.json({
    ...stats,
    relay_only_seqs: [...seenRelayed].filter((s) => !seenDirect.has(s)),
  });
});

app.get('/', (req, res) => {
  res.send(
    'LoRa telemetry server running. POST to /telemetry, GET /telemetry for recent log ' +
      '(?kind=obc|edge_direct|edge_relayed), GET /stats for counters.'
  );
});

app.listen(PORT, () => {
  console.log(`LoRa telemetry server listening on http://localhost:${PORT}`);
  console.log(`POST telemetry to http://localhost:${PORT}/telemetry`);
  console.log(`View recent telemetry at http://localhost:${PORT}/telemetry (GET)`);
  console.log(`  filter by source:  /telemetry?kind=obc | edge_direct | edge_relayed`);
  console.log(`Counters at http://localhost:${PORT}/stats\n`);
});
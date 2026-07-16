"""
Embedded Python Blocks:
Each time this file is saved, GRC will instantiate the first class it finds
to get ports and parameters of your block.
"""

import struct
import threading
import requests
from gnuradio import gr
import pmt


# Protocol constants matching lora_protocol.h
MAGIC = bytes([0xAA, 0xBB])
PROTOCOL_VERSION = 0x01

PACKET_TELEMETRY = 0x01   # edge device sensor data
PACKET_RELAY     = 0x10   # OBC forwarding a wrapped edge packet
PACKET_CUBESAT   = 0x11   # OBC's own health telemetry

HEADER_FMT = '<2sBBHHBBBB'          # 12 bytes
TELEMETRY_FMT = '<hHIhHiiiBBBB'     # 28 bytes
CRC_SIZE = 2

# lora_cubesat_payload_t — 44 bytes, packed, little-endian.
# attitude_roll/pitch/yaw (h,h,h), angular_rate (H), adcs_mode (B),
# gps_lat/lon/alt (i,i,i), gps_sats/gps_fix (B,B), bme_altitude (i),
# dht_temp (h), dht_humidity (H), current_solar/current_load (h,h),
# voltage (H), uv_guva (H), light (H), sensor_status (H), mode (B)
CUBESAT_FMT = '<hhhHBiiiBBihHhhHHHHB'

HEADER_SIZE = struct.calcsize(HEADER_FMT)
TELEMETRY_SIZE = struct.calcsize(TELEMETRY_FMT)
CUBESAT_SIZE = struct.calcsize(CUBESAT_FMT)
MIN_PACKET_SIZE = HEADER_SIZE + CRC_SIZE

# CubeSat sensor status bits (cubesat_protocol.h)
CSAT_STATUS_BITS = [
    (1 << 0, 'BME280'),
    (1 << 1, 'DHT'),
    (1 << 2, 'GPS'),
    (1 << 3, 'MPU6050'),
    (1 << 4, 'HMC'),
    (1 << 5, 'CURR_SOL'),
    (1 << 6, 'CURR_LOAD'),
    (1 << 7, 'VOLTAGE'),
    (1 << 8, 'GUVA'),
    (1 << 9, 'LIGHT'),
]

ADCS_MODES = {0: 'idle', 1: 'detumble', 2: 'pointing'}


def crc16_ccitt(data: bytes) -> int:
    """CRC16-CCITT, poly 0x1021, init 0xFFFF, no reflection."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def decode_status_bits(status: int, table) -> list:
    """Return the names of the set bits — 'healthy' sensors."""
    return [name for bit, name in table if status & bit]


class blk(gr.basic_block):
    """LoRa decoder — edge telemetry, OBC relay, and OBC cubesat health"""

    def __init__(self, dashboard_url='http://localhost:3000/telemetry'):
        gr.basic_block.__init__(
            self,
            name='LoRa Telemetry Decoder',
            in_sig=None,
            out_sig=None
        )
        self.dashboard_url = dashboard_url

        self.message_port_register_in(pmt.intern("pdu_in"))
        self.set_msg_handler(pmt.intern("pdu_in"), self.handle_pdu)

    def handle_pdu(self, pdu):
        # extract raw bytes — symbol_to_string raises UnicodeDecodeError
        # for binary data >=0x80, but e.object contains the raw bytes
        try:
            s = pmt.symbol_to_string(pdu)
            data = s.encode('latin-1')
        except UnicodeDecodeError as e:
            data = e.object
        except Exception as e:
            print(f"[lora_decoder] PDU read error: {e}")
            return

        self._parse_packet(data, depth=0)

    # ------------------------------------------------------------------
    # Parsing / dispatch. Called recursively for RELAY: the wrapped edge
    # packet is a complete packet in its own right, so it goes back
    # through the same header + CRC path. depth guards against a
    # malformed packet that claims to wrap itself forever.
    # ------------------------------------------------------------------
    def _parse_packet(self, data, depth=0, relay_src=None):
        tag = '  [inner] ' if depth else ''

        if depth > 2:
            print(f"[lora_decoder] {tag}nesting too deep — dropping")
            return

        if len(data) < MIN_PACKET_SIZE:
            print(f"[lora_decoder] {tag}packet too short: {len(data)} bytes")
            return

        # --- parse header ---
        magic, version, pkt_type, src_id, dst_id, seq_num, \
            chunk_idx, total_chunks, payload_len = \
            struct.unpack(HEADER_FMT, data[:HEADER_SIZE])

        if magic != MAGIC:
            print(f"[lora_decoder] {tag}bad magic: {magic.hex()}")
            return

        if version != PROTOCOL_VERSION:
            print(f"[lora_decoder] {tag}unsupported version: {version}")
            return

        expected_len = HEADER_SIZE + payload_len + CRC_SIZE
        if len(data) < expected_len:
            print(f"[lora_decoder] {tag}packet shorter than declared: "
                  f"have {len(data)}, need {expected_len}")
            return

        # --- CRC check ---
        crc_offset = HEADER_SIZE + payload_len
        received_crc = struct.unpack('<H', data[crc_offset:crc_offset + 2])[0]
        computed_crc = crc16_ccitt(data[:crc_offset])

        if computed_crc != received_crc:
            print(f"[lora_decoder] {tag}CRC mismatch on type 0x{pkt_type:02X}: "
                  f"computed=0x{computed_crc:04X} received=0x{received_crc:04X}")
            return

        payload = data[HEADER_SIZE:crc_offset]

        if pkt_type == PACKET_TELEMETRY:
            self._handle_telemetry(payload, src_id, dst_id, seq_num,
                                   payload_len, relay_src)
        elif pkt_type == PACKET_RELAY:
            self._handle_relay(payload, src_id, dst_id, seq_num, depth)
        elif pkt_type == PACKET_CUBESAT:
            self._handle_cubesat(payload, src_id, dst_id, seq_num, payload_len)
        else:
            print(f"[lora_decoder] {tag}unhandled packet type: 0x{pkt_type:02X}")

    # ------------------------------------------------------------------
    # 0x10 RELAY — the OBC forwarding an edge packet verbatim.
    # Outer src_id = OBC (who forwarded), inner src_id = edge device
    # (who produced it). The inner CRC proves the edge data survived
    # the relay uncorrupted, so we just feed the payload back in.
    # ------------------------------------------------------------------
    def _handle_relay(self, payload, src_id, dst_id, seq_num, depth):
        print(f"[lora_decoder] RELAY seq:{seq_num} via OBC 0x{src_id:04X} "
              f"-> 0x{dst_id:04X} ({len(payload)} B wrapped)")
        self._parse_packet(payload, depth=depth + 1, relay_src=src_id)

    # ------------------------------------------------------------------
    # 0x11 CUBESAT — the OBC's own health telemetry, unwrapped.
    # ------------------------------------------------------------------
    def _handle_cubesat(self, payload, src_id, dst_id, seq_num, payload_len):
        if payload_len != CUBESAT_SIZE:
            print(f"[lora_decoder] cubesat length mismatch: "
                  f"got {payload_len}, expected {CUBESAT_SIZE}")
            return

        (roll, pitch, yaw, angular_rate, adcs_mode,
         gps_lat, gps_lon, gps_alt, gps_sats, gps_fix,
         bme_altitude, dht_temp, dht_humidity,
         current_solar, current_load, voltage,
         uv_guva, light, sensor_status, mode) = struct.unpack(CUBESAT_FMT, payload)

        cubesat = {
            'packet_type': 'cubesat',
            'src_id': src_id,
            'dst_id': dst_id,
            'seq_num': seq_num,
            'attitude_roll': roll / 100.0,
            'attitude_pitch': pitch / 100.0,
            'attitude_yaw': yaw / 100.0,
            'angular_rate': angular_rate / 100.0,
            'adcs_mode': adcs_mode,
            'adcs_mode_name': ADCS_MODES.get(adcs_mode, f'unknown({adcs_mode})'),
            'gps_lat': gps_lat / 100000.0,
            'gps_lon': gps_lon / 100000.0,
            'gps_alt': gps_alt / 100.0,
            'gps_satellites': gps_sats,
            'gps_fix': bool(gps_fix),
            'bme_altitude': bme_altitude / 100.0,
            'dht_temp': dht_temp / 100.0,
            'dht_humidity': dht_humidity / 100.0,
            'current_solar': current_solar,
            'current_load': current_load,
            'voltage': voltage,
            'uv_guva': uv_guva,
            'light': light,
            'sensor_status': sensor_status,
            'sensors_ok': decode_status_bits(sensor_status, CSAT_STATUS_BITS),
            'mode': mode,
        }

        print(f"[lora_decoder] CUBESAT seq:{seq_num} src:0x{src_id:04X} "
              f"rate:{cubesat['angular_rate']:.2f}d/s "
              f"adcs:{cubesat['adcs_mode_name']} "
              f"dht_temp:{cubesat['dht_temp']:.2f} "
              f"alt:{cubesat['bme_altitude']:.1f}m "
              f"status:0x{sensor_status:03X}")

        self._post(cubesat)

    # ------------------------------------------------------------------
    # 0x01 TELEMETRY — edge device sensor data. Reached directly from
    # the edge device, or nested inside a RELAY from the OBC.
    # ------------------------------------------------------------------
    def _handle_telemetry(self, payload, src_id, dst_id, seq_num,
                          payload_len, relay_src=None):
        if payload_len != TELEMETRY_SIZE:
            print(f"[lora_decoder] telemetry length mismatch: "
                  f"got {payload_len}, expected {TELEMETRY_SIZE}")
            return

        bme_temp, bme_humidity, bme_pressure, dht_temp, dht_humidity, \
            gps_lat, gps_lon, gps_alt, gps_satellites, gps_fix, \
            relay_active, sensor_status = struct.unpack(TELEMETRY_FMT, payload)

        telemetry = {
            'packet_type': 'telemetry',
            'src_id': src_id,
            'dst_id': dst_id,
            'seq_num': seq_num,
            'bme_temp': bme_temp / 100.0,
            'bme_humidity': bme_humidity / 100.0,
            'bme_pressure': bme_pressure / 100.0,
            'dht_temp': dht_temp / 100.0,
            'dht_humidity': dht_humidity / 100.0,
            'gps_lat': gps_lat / 100000.0,
            'gps_lon': gps_lon / 100000.0,
            'gps_alt': gps_alt / 100.0,
            'gps_satellites': gps_satellites,
            'gps_fix': bool(gps_fix),
            'relay_active': bool(relay_active),
            'sensor_status': sensor_status,
            # None = heard directly from the edge device.
            # 0xNNNN = relayed to us by that OBC.
            'relayed_by': relay_src,
        }

        via = f" via OBC 0x{relay_src:04X}" if relay_src is not None else " direct"
        print(f"[lora_decoder] telemetry seq:{seq_num} src:0x{src_id:04X}{via} "
              f"bme_temp:{telemetry['bme_temp']:.2f} "
              f"bme_pressure:{telemetry['bme_pressure']:.2f} "
              f"dht_temp:{telemetry['dht_temp']:.2f}")

        self._post(telemetry)

    def _post(self, payload):
        threading.Thread(
            target=self._post_worker,
            args=(payload,),
            daemon=True
        ).start()

    def _post_worker(self, payload):
        try:
            resp = requests.post(self.dashboard_url, json=payload, timeout=2)
            if resp.status_code != 200:
                print(f"[lora_decoder] dashboard returned {resp.status_code}")
        except requests.exceptions.RequestException as e:
            print(f"[lora_decoder] POST failed: {e}")
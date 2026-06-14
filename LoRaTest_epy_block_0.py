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
PACKET_TELEMETRY = 0x01

HEADER_FMT = '<2sBBHHBBBB'          # 12 bytes
TELEMETRY_FMT = '<hHIhHiiiBBBB'     # 28 bytes
CRC_SIZE = 2

HEADER_SIZE = struct.calcsize(HEADER_FMT)
TELEMETRY_SIZE = struct.calcsize(TELEMETRY_FMT)
MIN_PACKET_SIZE = HEADER_SIZE + CRC_SIZE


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


class blk(gr.basic_block):
    """LoRa telemetry decoder - decodes lora_packet_t and POSTs JSON"""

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
        print("!!!!! v3 FINAL HANDLER !!!!!")

        # extract raw bytes — symbol_to_string raises UnicodeDecodeError
        # for binary data ≥0x80, but e.object contains the raw bytes
        try:
            s = pmt.symbol_to_string(pdu)
            data = s.encode('latin-1')
        except UnicodeDecodeError as e:
            data = e.object
        except Exception as e:
            print(f"[lora_decoder] PDU read error: {e}")
            return

        if len(data) < MIN_PACKET_SIZE:
            print(f"[lora_decoder] packet too short: {len(data)} bytes")
            return

        # --- parse header ---
        magic, version, pkt_type, src_id, dst_id, seq_num, \
            chunk_idx, total_chunks, payload_len = \
            struct.unpack(HEADER_FMT, data[:HEADER_SIZE])

        if magic != MAGIC:
            print(f"[lora_decoder] bad magic: {magic.hex()}")
            return

        if version != PROTOCOL_VERSION:
            print(f"[lora_decoder] unsupported version: {version}")
            return

        expected_len = HEADER_SIZE + payload_len + CRC_SIZE
        if len(data) < expected_len:
            print(f"[lora_decoder] packet shorter than declared: "
                  f"have {len(data)}, need {expected_len}")
            return

        # --- CRC check ---
        crc_offset = HEADER_SIZE + payload_len
        received_crc = struct.unpack('<H', data[crc_offset:crc_offset + 2])[0]
        computed_crc = crc16_ccitt(data[:crc_offset])

        if computed_crc != received_crc:
            print(f"[lora_decoder] CRC mismatch: "
                  f"computed=0x{computed_crc:04X} received=0x{received_crc:04X}")
            return

        if pkt_type == PACKET_TELEMETRY:
            self._handle_telemetry(data, src_id, dst_id, seq_num, payload_len)
        else:
            print(f"[lora_decoder] unhandled packet type: 0x{pkt_type:02X}")

    def _handle_telemetry(self, data, src_id, dst_id, seq_num, payload_len):
        if payload_len != TELEMETRY_SIZE:
            print(f"[lora_decoder] telemetry length mismatch: "
                  f"got {payload_len}, expected {TELEMETRY_SIZE}")
            return

        payload_bytes = data[HEADER_SIZE:HEADER_SIZE + TELEMETRY_SIZE]

        bme_temp, bme_humidity, bme_pressure, dht_temp, dht_humidity, \
            gps_lat, gps_lon, gps_alt, gps_satellites, gps_fix, \
            relay_active, sensor_status = struct.unpack(TELEMETRY_FMT, payload_bytes)

        telemetry = {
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
        }

        print(f"[lora_decoder] telemetry seq:{seq_num} src:0x{src_id:04X} "
              f"bme_temp:{telemetry['bme_temp']:.2f} "
              f"bme_pressure:{telemetry['bme_pressure']:.2f} "
              f"dht_temp:{telemetry['dht_temp']:.2f}")

        threading.Thread(
            target=self._post_telemetry,
            args=(telemetry,),
            daemon=True
        ).start()

    def _post_telemetry(self, telemetry):
        try:
            resp = requests.post(self.dashboard_url, json=telemetry, timeout=2)
            if resp.status_code != 200:
                print(f"[lora_decoder] dashboard returned {resp.status_code}")
        except requests.exceptions.RequestException as e:
            print(f"[lora_decoder] POST failed: {e}")
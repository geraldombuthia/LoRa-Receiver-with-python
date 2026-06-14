# LoRa-Receiver-with-python

# Installation
To install the required libraries, run the following command in your terminal:

```bash
git clone git@github.com:geraldombuthia/gr-lora_sdr.git
cd gr-lora_sdr
mkdir build
cd build
cmake .. -DCMAKE_INSTALL_PREFIX=<your prefix> # default to usr/local, CONDA_PREFIX or PYBOMB_PREFIX if no install prefix selected here
(sudo) make install -j$(nproc)
 sudo ldconfig 
gnuradio-companion &
# check if the gr-lora_sdr blocks are available in the gnuradio-companion
python3 -c "import lora_sdr; print(lora_sdr.__version__)"
python3 examples/lora_receiver.py
```

# Usage
To use the LoRa receiver, run the following command in your terminal:

```bash
python3 LoRaTest.py
```

You should see this in the logs depending on your LoRa transmitter.
```bash
--------Header--------
Payload length: 11
CRC presence:   0
Coding rate:    1
Header checksum valid!

rx msg: HELLO WORLD
******* MESSAGE DEBUG PRINT ********
HELLO WORLD
************************************

```

Note the settings are as follows for the transmitter to work with the receiver with no changes:
- Spreading Factor: 7
- Bandwidth: 500 kHz
- Coding Rate: 4/5
- Preamble Length: 8
- Sync Word: 0x12
- CRC: Disabled
- Header: Enabled
- Payload: "HELLO WORLD"
- Frequency: 433 MHz
- Inverse IQ: Disabled
# Contributing
Contributions are welcome! Please open an issue or submit a pull request for any improvements or bug fixes.
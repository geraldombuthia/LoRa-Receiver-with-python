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


# Deploying on an air-gapped GPU server

These steps cover an offline Ubuntu 22.04 server with two NVIDIA Quadro P6000 cards (Pascal,
24 GB each). Any NVIDIA card from Pascal onward works the same way. You need two machines:

- **Online PC**: has internet access and Docker. It does not need a GPU. Ubuntu 22.04 is
  easiest, because the NVIDIA packages you download there must match the server.
- **Server**: the offline machine. Docker is already installed, and so are the GPUs.

Plan for about 30 GB of free space on the online PC, the USB disk and the server. Most of it
is the CUDA image and the models. Check the real size with `du -sh`.

## Recommended settings for 2× P6000

| Setting | Value | Why |
|---|---|---|
| `WHISPER_MODEL` | `medium` | Live transcript. It was accurate in our tests (docs/TESTING.md) and is fast on a GPU. |
| `REFINE_WHISPER_MODEL` | `large-v3` | Final transcript. It is clearly better for Hindi. It needs about 3–4 GB of GPU memory, so it fits easily on 24 GB. |
| Precision | automatic | P6000 cards cannot run Whisper in float16. The app picks `int8_float32` on them by itself. |
| GPU 0 | live transcription (`asr-worker`) | Always free for live meetings. |
| GPU 1 | live transcription and final pass (`asr-worker-2`) | Takes live work when GPU 0 is busy (several meetings at once) and does every final pass. |
| `MINUTES_MODEL` | `Qwen/Qwen3-4B-Instruct-2507` (default) | Generate MoM. Runs on GPU 1 with the final pass, in `int8_float32`; it needs about 5 GB of GPU memory next to `large-v3`. |

Do not use `turbo` or `large-v3-turbo`, because they cannot translate Hindi to English. These
GPU settings have not been measured on a P6000 yet. After installing, check the speed with
`replay_meeting` (docs/TESTING.md). If the live transcript stays only a few seconds behind,
you can also set `WHISPER_MODEL=large-v3`.

## 1. On the online PC

```bash
# Get the code (main must include the GPU changes)
git clone https://github.com/vasurakesh/ai-powered-multilingual-meeting-transcription-and-speaker-identification-system.git meetscribe-src
cd meetscribe-src

# Build the offline bundle: CPU and GPU images, models, and settings for two GPUs
GPU=1 GPUS=2 WHISPER_MODEL=medium REFINE_WHISPER_MODEL=large-v3 EXTRA_WHISPER_MODELS="small" \
  scripts/offline-bundle.sh ~/meetscribe-offline
```

The script ends by checking the models with the network switched off, exactly as the
server will use them. `small` is included so you can switch to it without another bundle.
The bundle also includes the Minutes of Meeting model (Qwen3-4B-Instruct-2507, about 4 GB).
Converting it needs about 16 GB of RAM on the online PC; add `MINUTES_MODEL=none` to leave it out.

Next, download the NVIDIA Container Toolkit packages, which let Docker use the GPUs. These are
NVIDIA's official repository commands, run on Ubuntu 22.04:

```bash
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update

mkdir -p ~/meetscribe-offline/nvidia-toolkit && cd ~/meetscribe-offline/nvidia-toolkit
apt-get download nvidia-container-toolkit nvidia-container-toolkit-base \
  libnvidia-container-tools libnvidia-container1
ls -lh   # four .deb files
```

Finally, put everything into one file on the USB disk. exFAT does not keep Linux file
permissions, and a single tar file keeps them:

```bash
cd ~
tar -cf /media/$USER/<USB-NAME>/meetscribe-offline.tar meetscribe-offline
sync
```

## 2. On the server: GPU driver and container toolkit

```bash
nvidia-smi
```

This must list both Quadro P6000 cards. The driver version must be 525 or newer; 550 to 580
are the best choice for Pascal. If `nvidia-smi` is missing or the driver is older, install
the driver first, and do not continue until `nvidia-smi` shows both cards.

```bash
# Unpack the bundle from the USB disk
sudo mkdir -p /opt/meetscribe-offline
sudo tar -xf /media/$USER/<USB-NAME>/meetscribe-offline.tar -C /opt
cd /opt/meetscribe-offline

# Install the NVIDIA Container Toolkit and register it with Docker
sudo dpkg -i nvidia-toolkit/*.deb
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

## 3. Install or upgrade the application

```bash
cd /opt/meetscribe-offline
sudo ./install.sh /opt/meetscribe      # use the folder of your existing installation, if any
```

For a **new installation**, `.env` is created with the GPU settings already in it. Edit
`PUBLIC_HOSTNAME`, `DJANGO_ADMIN_USERNAME` and `DJANGO_ADMIN_PASSWORD`.

For an **existing installation**, your `.env` is kept. Add or change these lines:

```bash
sudo nano /opt/meetscribe/.env
```

```
COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml
COMPOSE_PROFILES=second-gpu
REFINE_QUEUE=refine
WHISPER_MODEL=medium
REFINE_WHISPER_MODEL=large-v3
HF_HUB_OFFLINE=1
```

## 4. Check the GPUs inside Docker, then start

```bash
# Both cards must be listed from inside the application image
sudo docker run --rm --gpus all --entrypoint nvidia-smi meetscribe-backend:gpu

cd /opt/meetscribe
sudo docker compose up -d --no-build
sudo docker compose ps          # asr-worker and asr-worker-2 should be running / healthy
```

## 5. Confirm it works

```bash
# Models present (checks the local cache only)
sudo docker compose exec asr-worker python manage.py download_models

# Each worker lists its models and later shows "Loading Whisper model … on cuda (int8_float32)"
sudo docker compose logs asr-worker | grep -E "Model ready|MODEL MISSING|Loading Whisper"
sudo docker compose logs asr-worker-2 | grep -E "Model ready|MODEL MISSING|Loading Whisper"
# After the first Generate MoM: "Loading minutes model … on cuda (int8_float32)"
sudo docker compose logs asr-worker-2 | grep "minutes model"
```

Open the application, record a short test meeting, and watch the GPUs while it runs:

```bash
watch -n 2 nvidia-smi
```

Each card shows a `python` process once its worker has loaded a model. A single meeting is
transcribed on one card at a time; two meetings at once, or a meeting while another one's final
pass runs, use both cards. The **System** page (admins) should show Device CUDA, every model as
Installed, and both workers.

## Troubleshooting

| Problem | What to do |
|---|---|
| `could not select device driver "nvidia"` | The container toolkit is missing or Docker was not restarted. Repeat step 2. |
| `CUDA driver version is insufficient` | The driver is older than the CUDA 12 runtime needs. Install driver 550–580. |
| `no kernel image is available for execution on the device` | The image was built with the wrong PyTorch. Rebuild the bundle from the current code, which uses CUDA 12.6 wheels. |
| `MODEL MISSING` in a worker log | The model named in `.env` is not in the bundle. Rebuild the bundle with that model, or change `.env`. |
| Final transcript never starts | `REFINE_QUEUE=refine` is set but `COMPOSE_PROFILES=second-gpu` is not, so no worker serves the final pass. Set both, or remove both. |
| Only one GPU | Leave out `COMPOSE_PROFILES` and `REFINE_QUEUE`. One worker then does both passes on GPU 0. |

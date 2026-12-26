# Hardware

VoiceVault itself needs little: its services run on a small server. Hardware only becomes a
question when you run speech recognition (ASR) or the language model (LLM) yourself instead of
using a cloud provider. This page gives the requirements for each part.

The numbers for VoiceVault's own services were measured on VoiceVault itself. The numbers for
Whisper and the LLMs come from the upstream projects, linked at each table: VoiceVault sends them
the audio or text and adds no load of its own on that side. Measure your own setup before you buy
hardware; speed varies with language, audio quality and model settings.

## VoiceVault services

| Service | Memory | Notes |
|---------|--------|-------|
| `api` | ~130 MB | One uvicorn process, MCP enabled, measured after startup and 90 requests |
| `worker-download`, `worker-asr` | ~80 MB each, idle | Plus FFmpeg and yt-dlp while a file is processed |
| `ui` | small | nginx serving static files |
| PostgreSQL, MinIO | small | Transcripts are text; audio lives in S3 |

With cloud ASR and a cloud LLM, **2 vCPUs and 4 GB RAM** run all services, PostgreSQL and MinIO
included. CPU matters mostly for FFmpeg, which converts and splits the audio in the workers;
more workers (`docker compose up -d --scale worker-asr=3`) need more cores.

Storage:

- **S3**: the original file plus a 128 kbit/s MP3, so about **58 MB per hour of audio** on top of
  the upload itself.
- **Worker disk**: the download worker keeps a download and its MP3 in `DOWNLOAD_DIR`, and the ASR
  worker splits large files into a temporary directory, so leave room for about twice the largest
  file you accept (`MAX_UPLOAD_SIZE`, default 2 GB).
- **Database**: transcripts, word timestamps and annotations, well under 1 MB per hour of audio.

## Self-hosted speech recognition

Self-hosted ASR runs [whisper-asr-webservice](https://github.com/ahmetoner/whisper-asr-webservice)
(`ASR_PROVIDER=whisper_asr`, see [Configuration](configuration.md#self-hosted-models)) or another
OpenAI-compatible transcription server. Its default engine is
[faster-whisper](https://github.com/SYSTRAN/faster-whisper), which is up to 4 times faster than the
reference implementation and uses less memory.

### Models and GPU memory

From the [Whisper README](https://github.com/openai/whisper#available-models-and-languages): memory
for the reference implementation, speed relative to `large` on an A100.

| Model | Parameters | GPU memory | Relative speed |
|-------|------------|------------|----------------|
| `tiny` | 39 M | ~1 GB | ~10x |
| `base` | 74 M | ~1 GB | ~7x |
| `small` | 244 M | ~2 GB | ~4x |
| `medium` | 769 M | ~5 GB | ~2x |
| `large` (`large-v3`) | 1550 M | ~10 GB | 1x |
| `turbo` | 809 M | ~6 GB | ~8x |

`turbo` is an optimised `large-v3` with a small loss in accuracy. It is also what Groq runs
(`whisper-large-v3-turbo`), so it gives cloud-like results on your own GPU.

### Transcription times

From the [faster-whisper benchmark](https://github.com/SYSTRAN/faster-whisper#benchmark), for
**13 minutes** of audio:

| Setup | Model | Precision | Time | Memory |
|-------|-------|-----------|------|--------|
| GPU, RTX 3070 Ti 8 GB | `large-v2` | fp16 | 1 min 3 s | 4.5 GB VRAM |
| GPU, RTX 3070 Ti 8 GB | `large-v2` | int8 | 59 s | 2.9 GB VRAM |
| GPU, RTX 3070 Ti 8 GB | `large-v2` | int8, `batch_size=8` | 16 s | 4.5 GB VRAM |
| CPU, i7-12700K, 8 threads | `small` | fp32 | 2 min 37 s | 2.3 GB RAM |
| CPU, i7-12700K, 8 threads | `small` | int8 | 1 min 42 s | 1.5 GB RAM |
| CPU, i7-12700K, 8 threads | `small` | int8, `batch_size=8` | 51 s | 3.6 GB RAM |

Scaled to one hour of audio, a GPU of this class takes about 1–5 minutes with a large model, and
a desktop CPU about 4–12 minutes with `small`.

### Speaker labels

[WhisperX](https://github.com/m-bain/whisperX), the engine behind `ASR_DIARIZE`, needs less than
8 GB of GPU memory for `large-v2` with its faster-whisper backend. Diarization adds a pyannote
model and a Hugging Face token (see
[Configuration](configuration.md#speaker-labels)).

## Running without a GPU

Everything works on the CPU; only speed changes.

- **Pick a small model.** `base` or `small` with faster-whisper's int8 transcribes several times
  faster than real time on a desktop CPU (13 minutes in 1 min 42 s above). Larger models are
  correspondingly slower: the Whisper README measures `large` at about a quarter of the speed of
  `small` (on a GPU).
- **Give the ASR server the cores.** faster-whisper uses the CPU threads it is given. Run it on a
  machine or container with several cores, separate from VoiceVault if you can.
- **Mix cloud and local.** ASR and LLM are configured separately: you can transcribe with a cloud
  provider (Groq, Deepgram, AssemblyAI, ...) and keep the LLM local, or the other way round.
- **Expect waits on long recordings.** Each ASR worker transcribes one entry after another. With
  `small` on a desktop CPU an entry takes roughly an eighth of its length, with larger models
  several times more.
- **Apple Silicon:** Docker on macOS gives containers no GPU, so whisper-asr-webservice runs on
  the CPU there. Its CPU image is built for `arm64`.

## GPU compatibility

- **NVIDIA:** whisper-asr-webservice has a GPU image (`latest-gpu`, `amd64` and `arm64`). It
  needs the
  [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
  and a driver that supports CUDA 12, since current faster-whisper builds need CUDA 12 and
  cuDNN 9. Any NVIDIA GPU with enough memory for the model (table above) works. 8 GB covers every
  Whisper model with faster-whisper, 4 GB covers `large-v2` in int8.
- **AMD and Intel GPUs:** whisper-asr-webservice publishes images for the CPU and for NVIDIA GPUs
  only. Use the CPU image, or another OpenAI-compatible transcription server that supports your
  GPU, with `ASR_PROVIDER=openai`.
- VoiceVault itself never uses a GPU.

## Self-hosted LLM

The LLM is any OpenAI-compatible server, such as [Ollama](configuration.md#using-ollama) or vLLM.
It needs the model's weights in memory plus room for the context. Download sizes of the default
(4-bit) [Ollama models](https://ollama.com/library), a lower bound for the memory needed:

| Model | Size |
|-------|------|
| `llama3.2` (3B) | 2.0 GB |
| `qwen2.5:7b` | 4.7 GB |
| `llama3.1:8b` | 4.9 GB |
| `qwen2.5:14b` | 9.0 GB |
| `qwen2.5:32b` | 20 GB |
| `llama3.3:70b` | 43 GB |

Small models answer simple questions but follow long instructions and summarise less reliably;
start with 7–14B for summaries.

### Context length

VoiceVault sends a transcript of up to `CHAT_CHUNK_SIZE` / `SUMMARY_CHUNK_SIZE` estimated tokens
(default 8000) in one request, plus the system prompt, the conversation so far in a chat, and room
for the reply (1024 tokens for chat, 512 for summaries). Longer transcripts are split into
sections of that size ([Long transcripts](configuration.md#long-transcripts)).

[Ollama's default context](https://docs.ollama.com/context-length) is only **4096 tokens on GPUs
with less than 24 GiB** of memory, which includes running without a GPU. A section of 8000 tokens
does not fit, so the model would not see the whole transcript. Either:

- raise Ollama's context, which costs extra memory: `OLLAMA_CONTEXT_LENGTH=16384 ollama serve`, or
- lower `CHAT_CHUNK_SIZE` and `SUMMARY_CHUNK_SIZE` to about `2000`, so section, prompt and reply
  fit in 4096 tokens. Long transcripts then take more requests.

Check the context Ollama gave a model with `ollama ps` (column `CONTEXT`).

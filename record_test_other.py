"""Record 2 other-voice samples (phone near mic) and score against centroid.
Run from ORBIT root with .venv python. Press ENTER before each sample."""
import sys, os, wave, datetime, warnings
sys.path.insert(0, '.')
os.chdir(r'C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT')
warnings.filterwarnings('ignore')

import pyaudio, torch, numpy as np, soundfile as sf, torchaudio
from pathlib import Path
from scipy.spatial.distance import cosine
from speechbrain.inference import EncoderClassifier

VDIR = Path(r'C:\Users\mukul\ORBIT_Data\voiceprint')
CENTROID_PATH = VDIR / 'centroid.pt'
centroid = torch.load(str(CENTROID_PATH), weights_only=False).numpy()

CHUNK = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000
RECORD_SECONDS = 8

clf = EncoderClassifier.from_hparams(source='speechbrain/spkrec-ecapa-voxceleb', savedir='temp_spkrec')

def _load_audio(path):
    data, sr = sf.read(str(path), dtype='float32', always_2d=True)
    t = torch.from_numpy(data.T)
    if t.shape[0] > 1:
        t = t.mean(dim=0, keepdim=True)
    if sr != 16000:
        t = torchaudio.functional.resample(t, sr, 16000)
    return t

p = pyaudio.PyAudio()
scores = []
for i in range(1, 3):
    input(f'\n[test_other_{i}] Play a DIFFERENT person voice from phone near mic, then press ENTER to start recording ~{RECORD_SECONDS}s...')
    stream = p.open(format=FORMAT, channels=CHANNELS, rate=RATE, input=True, frames_per_buffer=CHUNK)
    print('  Recording...')
    frames = []
    for _ in range(int(RATE / CHUNK * RECORD_SECONDS)):
        frames.append(stream.read(CHUNK))
    stream.stop_stream(); stream.close()
    ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    wav_path = VDIR / f'test_other_{i}_{ts}.wav'
    wf = wave.open(str(wav_path), 'wb')
    wf.setnchannels(CHANNELS); wf.setsampwidth(p.get_sample_size(FORMAT))
    wf.setframerate(RATE); wf.writeframes(b''.join(frames)); wf.close()
    audio = _load_audio(wav_path)
    emb = clf.encode_batch(audio).cpu().numpy().squeeze()
    sim = 1 - cosine(emb, centroid)
    scores.append((wav_path.name, sim))
    print(f'  Saved: {wav_path.name}  |  cosine score: {sim:.6f}')

p.terminate()
print('\n--- OTHER VOICE SCORES ---')
for name, sim in scores:
    print(f'{name}: {sim:.6f}')
print(f'Highest other-voice score: {max(s for _, s in scores):.6f}')

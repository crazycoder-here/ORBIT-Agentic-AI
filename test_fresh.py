import sys, os
sys.path.insert(0, '.')
os.chdir(r'C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT')
import wave, pyaudio, datetime
from pathlib import Path
import torch, numpy as np
from scipy.spatial.distance import cosine
import soundfile as sf
import torchaudio
import warnings
warnings.filterwarnings('ignore')

from presence_gate import VOICEPRINT_DIR, _load_audio, _load_classifier, verify_wav, load_centroid, VP_HIGH, VP_LOW

CENTROID_PATH = VOICEPRINT_DIR / "centroid.pt"

CHUNK = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000
SECONDS = 5

def record_test(index, total):
    input(f"Press ENTER to record test sentence {index}/{total} (approx. {SECONDS}s, NEW sentence not from enrollment)...")
    p = pyaudio.PyAudio()
    stream = p.open(format=FORMAT, channels=CHANNELS, rate=RATE, input=True, frames_per_buffer=CHUNK)
    frames = []
    for _ in range(0, int(RATE / CHUNK * SECONDS)):
        data = stream.read(CHUNK)
        frames.append(data)
    stream.stop_stream()
    stream.close()
    sampwidth = p.get_sample_size(FORMAT)
    p.terminate()
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    wav_path = VOICEPRINT_DIR / f"test_{index}_{timestamp}.wav"
    wf = wave.open(str(wav_path), 'wb')
    wf.setnchannels(CHANNELS)
    wf.setsampwidth(sampwidth)
    wf.setframerate(RATE)
    wf.writeframes(b''.join(frames))
    wf.close()
    return wav_path

centroid = load_centroid()
if centroid is None:
    print("ERROR: No centroid found. Run enrollment first.")
    sys.exit(1)
print(f"Centroid loaded from {CENTROID_PATH}")

clf = _load_classifier()

print("\nRecording 5 NEW test sentences...")
sims = []
for i in range(1, 6):
    w = record_test(i, 5)
    sim, label = verify_wav(w)
    sims.append(sim)
    print(f"Test {i} ({w.name}): sim={sim:.6f} label={label}")

avg = sum(sims) / len(sims)
pass_count = sum(1 for s in sims if s >= 0.55)
print(f"\nResults: {sims}")
print(f"Count >= 0.55: {pass_count}/5")
print(f"Average: {avg:.6f}")
if pass_count >= 5 and avg >= 0.65:
    print("PASS: paancho >= 0.55 aur average >= 0.65")
else:
    print("FAIL: thresholds not met")

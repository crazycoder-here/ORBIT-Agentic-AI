import sys, os
sys.path.insert(0, '.')
os.chdir(r'C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT')
import argparse, wave, pyaudio, datetime
from pathlib import Path
from presence_gate import VOICEPRINT_DIR, enroll_from_wavs, _ensure_voiceprint_dir, CENTROID_PATH

parser = argparse.ArgumentParser(description="Fresh voiceprint enrollment")
parser.add_argument("--samples", type=int, default=11, help="Number of short samples to record (default 11)")
parser.add_argument("--seconds", type=int, default=5, help="Seconds per sample (default 5)")
args = parser.parse_args()

CHUNK = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000

_ensure_voiceprint_dir()
p = pyaudio.PyAudio()
wav_paths = []
for i in range(args.samples):
    input(f"Press ENTER to start recording sample {i+1}/{args.samples} (approx. {args.seconds}s)...")
    stream = p.open(format=FORMAT, channels=CHANNELS, rate=RATE, input=True, frames_per_buffer=CHUNK)
    frames = []
    for _ in range(0, int(RATE / CHUNK * args.seconds)):
        data = stream.read(CHUNK)
        frames.append(data)
    stream.stop_stream()
    stream.close()
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    wav_path = VOICEPRINT_DIR / f"enroll_{i+1}_{timestamp}.wav"
    wf = wave.open(str(wav_path), 'wb')
    wf.setnchannels(CHANNELS)
    wf.setsampwidth(p.get_sample_size(FORMAT))
    wf.setframerate(RATE)
    wf.writeframes(b''.join(frames))
    wf.close()
    wav_paths.append(wav_path)
    print(f"Saved sample to {wav_path}")
p.terminate()

centroid = enroll_from_wavs(wav_paths)
print(f"Enrolled {len(wav_paths)} recordings; centroid saved at {CENTROID_PATH if 'CENTROID_PATH' in dir() else VOICEPRINT_DIR / 'centroid.pt'}")
print("Done. Now run the test script with 5 new sentences.")

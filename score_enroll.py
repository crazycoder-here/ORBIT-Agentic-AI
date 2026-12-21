import sys, os
sys.path.insert(0, '.')
os.chdir(r'C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT')
from pathlib import Path
import torch, numpy as np
from scipy.spatial.distance import cosine
import soundfile as sf
import torchaudio
import warnings
warnings.filterwarnings('ignore')

CENTROID_PATH = Path(r'C:\Users\mukul\ORBIT_Data\voiceprint\centroid.pt')
centroid = torch.load(str(CENTROID_PATH), weights_only=False).numpy()

def _load_audio(path):
    data, sr = sf.read(str(path), dtype='float32', always_2d=True)
    t = torch.from_numpy(data.T)
    if t.shape[0] > 1:
        t = t.mean(dim=0, keepdim=True)
    if sr != 16000:
        t = torchaudio.functional.resample(t, sr, 16000)
    return t

from speechbrain.inference import EncoderClassifier
clf = EncoderClassifier.from_hparams(source='speechbrain/spkrec-ecapa-voxceleb', savedir='temp_spkrec')

wavs = sorted(Path(r'C:\Users\mukul\ORBIT_Data\voiceprint').glob('enroll_*.wav'))
print(f'Found {len(wavs)} enroll wavs')
for w in wavs:
    audio = _load_audio(w)
    emb = clf.encode_batch(audio).cpu().numpy().squeeze()
    sim = 1 - cosine(emb, centroid)
    print(f'{w.name}: {sim:.6f}')

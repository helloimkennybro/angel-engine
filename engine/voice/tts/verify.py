"""Read-back check for each synthesized sentence (runs in the TTS process, never in the app).

The sentence is transcribed with kotoba-whisper and compared with the text it should say. Irodori's misses are
almost all at the start (a stray あ / ま / うん, or a short babble leaking from the reference clips) or a single
wrong word; endings were intact in every test. A sentence whose read-back isn't exact is regenerated with another
seed and the best take was played; now the check runs after playback (voice_server: audit).

Comparison: punctuation, spacing and long-vowel marks ignored, katakana folded to hiragana, digits to kanji, and
laughs (ふふっ, えへへ, …) removed from both sides, because the ASR drops or rewrites laughs that were spoken fine."""
import re

import numpy as np
import torch

LAUGH = re.compile(r'(ふふっ|ふふ|うふふ|えへへ|えへ|あはは|はは|くすっ|くす)')
DIGITS = str.maketrans('0123456789０１２３４５６７８９', '〇一二三四五六七八九〇一二三四五六七八九')
PUNCT = re.compile(r'[、。？！?!,.\s「」『』…ー〜・～\-]')


def normalize(s):
    s = ''.join(chr(ord(c) - 0x60) if 'ァ' <= c <= 'ヶ' else c for c in s)   # katakana -> hiragana
    return LAUGH.sub('', PUNCT.sub('', s.translate(DIGITS)))


def cer(heard, text):
    """Character error rate of `heard` against `text` (after normalize)."""
    a, b = normalize(heard), normalize(text)
    d = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, cb in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (ca != cb))
    return d[-1] / max(len(b), 1)


class Verifier:
    def __init__(self, device='auto'):
        from transcription import Transcriber
        self.asr = Transcriber(device=device)

    def check(self, audio, sr, text):
        """-> (exact, cer, heard). The audio is resampled to 16 kHz with the polyphase resampler first: the
        Transcriber's own array path interpolates linearly (no anti-aliasing), which flipped 5 of 146 verdicts
        against reading the same audio from its file (Step 1 evaluation)."""
        from runtime import audio_io
        y = np.asarray(audio, np.float32) if sr == 16000 else audio_io.resample(np.asarray(audio, np.float32), sr, 16000)
        heard = self.asr(y.astype(np.float32), 16000)['text']
        e = cer(heard, text)
        return e == 0, e, heard

    def check_file(self, path, text):
        """-> (exact, cer, heard) for a WAV as it will be played (decoded the same way as every evaluation)."""
        heard = self.asr(path)['text']
        e = cer(heard, text)
        return e == 0, e, heard


class FastVerifier:
    """The Step 2 check: the student encoder (runtime/student.py) + kotoba's own decoder and tokenizer, greedy.

    kotoba's full check encodes a padded 30 s window (0.41 s of its 0.55 s). The student encodes only the speech
    (+2 s) and appends a fixed silent tail; the decoder, the suppressed tokens and the comparison are kotoba's.
    check() returns (exact, cer, heard, confidence): confidence is the lowest probability of any token the
    decoder chose. The server accepts a take on this path only when it is exact AND confident (>= tau); every
    other take is regenerated or confirmed by the full kotoba check (Verifier), so the student can cost a retry
    but is never the only judge of a borderline take."""

    def __init__(self, asr, ckpt, tail, tau):
        from runtime.student import StudentEncoder
        self.asr = asr
        m = asr.model
        c = torch.load(ckpt)
        self.tau = c.get('tau') if tau is None else tau   # the validated threshold travels with the checkpoint
        if self.tau is None:
            raise ValueError(f'{ckpt} has no validated tau; pass one explicitly')
        self.student = StudentEncoder(m.model.encoder, layers=c['layers'])
        self.student.load_state_dict({k: v.float() for k, v in c['state'].items()})
        self.student = self.student.to(asr.device, asr.dtype).eval()
        self.tail = torch.load(tail).to(asr.device, asr.dtype)
        g = m.generation_config
        tok = asr.processor.tokenizer
        self.prefix = torch.tensor([[g.decoder_start_token_id] + [t for _, t in asr.processor.get_decoder_prompt_ids(
            language='ja', task='transcribe')]], device=asr.device)
        self.eot = g.eos_token_id
        self.suppress = torch.tensor(list(g.suppress_tokens), device=asr.device)
        self.begin_suppress = torch.tensor(list(g.begin_suppress_tokens), device=asr.device)
        self.decode = lambda ids: tok.decode(ids, skip_special_tokens=True).strip()

    @torch.no_grad()
    def hear(self, y16, max_new=120):
        """16 kHz float32 audio -> (text, confidence)."""
        f = self.asr.processor(y16[:16000 * 30], sampling_rate=16000, return_tensors='pt').input_features
        n = min(1500, int(np.ceil(len(y16) / 16000 * 50)) + 100)
        h = self.student(f[..., :2 * n].to(self.asr.device, self.asr.dtype))
        return self.greedy(torch.cat([h, self.tail[None, n:]], 1), max_new)

    @torch.no_grad()
    def greedy(self, enc, max_new=120):
        """kotoba's decoder, greedy, with generate()'s suppressed tokens: encoder states -> (text, confidence)."""
        from transformers.cache_utils import DynamicCache, EncoderDecoderCache
        m = self.asr.model
        cache = EncoderDecoderCache(DynamicCache(), DynamicCache())
        ids, out, conf = self.prefix, [], 1.0
        for step in range(max_new):
            hs = m.model.decoder(input_ids=ids, encoder_hidden_states=enc, past_key_values=cache,
                                 use_cache=True).last_hidden_state
            logits = m.proj_out(hs[:, -1]).float()[0]
            logits[self.suppress] = -float('inf')
            if step == 0:
                logits[self.begin_suppress] = -float('inf')
            p = torch.softmax(logits, -1)
            t = int(torch.argmax(p))
            conf = min(conf, float(p[t]))
            if t == self.eot:
                break
            out.append(t)
            ids = torch.tensor([[t]], device=self.asr.device)
        return self.decode(out), conf

    def check(self, audio, sr, text):
        """-> (exact, cer, heard, confidence) for the audio exactly as it will be played."""
        from runtime import audio_io
        y = np.asarray(audio, np.float32)
        y = y if sr == 16000 else audio_io.resample(y, sr, 16000)
        heard, conf = self.hear(y.astype(np.float32))
        e = cer(heard, text)
        return e == 0, e, heard, conf

"""Emotion layer: (emotion, intensity) -> what Irodori-TTS is conditioned on (reference clips, caption, emoji).

    voice = EmotionVoice(TTSEngine())
    r = voice.say('先生、また無駄遣いですか？', 'stern', 0.8)

Presets live in the character's voices/voice.json. Unknown emotions fall back to neutral and out-of-range intensities are
clamped, both with a logged warning (never silently).
"""
import json
import logging
import os
import time

from character_files import voice_file
import voice_config
CONFIG = voice_file('config')                        # the character's emotion -> references / delivery
MANIFEST = voice_file('manifest')
CLIPS = voice_file('recordings')
log = logging.getLogger('yuuka.voice')

FADE = 1.5          # seconds a timed mood takes to fade back to neutral after its duration
LOW, HIGH = 0.35, 0.75


def clean_clips(manifest=MANIFEST):
    """{name: seconds} of her clean, reasonably long clips (dataset_inspector flags)."""
    man = json.load(open(manifest, encoding='utf-8'))
    bad = {'short', 'clipped', 'quiet', 'long_silence', 'nonspeech?'}
    return {f: m['duration'] for f, m in sorted(man.items())
            if f.endswith('.ogg') and m.get('duration', 0) > 2.0 and not bad & set(m.get('auto_flags', []))}


class EmotionVoice:
    def __init__(self, engine, config=CONFIG, clips=CLIPS, clock=time.monotonic):
        self.engine, self.clips, self.clock = engine, clips, clock
        self.config_path = config
        self._load()
        self.mood = ('neutral', 0.0, None, 0.0)

    def _load(self):
        """Read voice.json and the user's layer (voices/voice.user.json). Called again when either file changes."""
        cfg, _ = voice_config.load(self.config_path)
        self._stamp = voice_config.stamp(self.config_path)
        self.ref_seconds = float(cfg.get('_ref_seconds', 30.0))
        self.clip = cfg.get('_clip_name', '%s.ogg')   # a ref name -> its recording's file name
        self.steps = int(cfg['_steps']) if cfg.get('_steps') else None     # sampler: None = the engine's own step count
        self.duration_scale = float(cfg.get('_duration_scale', 1.0))
        presets = {k: v for k, v in cfg.items() if not k.startswith('_')}
        if 'neutral' not in presets:
            raise ValueError('config needs a neutral preset')
        man = json.load(open(MANIFEST, encoding='utf-8'))
        seconds = {f: m.get('duration', 0.0) for f, m in man.items()}
        mine = voice_config.active_user_clips(cfg)
        seconds.update({p: float(m.get('duration', 2.0)) for p, m in (cfg.get('_user_clips') or {}).items()})
        for name, p in presets.items():
            missing = [r for r in p.get('refs', []) if not os.path.exists(self._file(r))]
            if not p.get('refs') or missing:
                raise FileNotFoundError(f'emotion {name!r}: no or missing reference clips {missing or ""}')
        self.presets, self.seconds = presets, seconds
        self.clean = clean_clips()
        # the shared part of every reference: neutral's clips, then her other clean clips (fixed order), then the
        # clips of the user's own enabled datasets
        base = [self._name(r) for r in self.presets['neutral']['refs']]
        extra = [p for p, m in mine.items() if m.get('base', True) and os.path.exists(os.path.join(self.clips, p))]
        self.base = base + [f for f in self.clean if f not in base] + [f for f in extra if f not in base and f not in self.clean]

    def _check(self):
        """The Studio edited the voice: take it up before the next sentence (a broken file keeps what plays now)."""
        st = voice_config.stamp(self.config_path)
        if st != self._stamp:
            try:
                self._load()
                log.info('voice settings reloaded')
            except Exception as e:
                self._stamp = st
                log.error('voice settings not applied: %s', e)

    def _name(self, ref):
        return voice_config.clip_file(self.clip, ref)

    def _file(self, ref):
        return os.path.join(self.clips, self._name(ref))

    def _path(self, ref):
        return self._file(ref)

    def names(self):
        self._check()
        return sorted(self.presets)

    def _refs(self, first, seconds=None):
        """`first` clips, then base clips until ~`seconds` (default ref_seconds) of audio."""
        seconds = self.ref_seconds if seconds is None else seconds
        out, total = [], 0.0
        for f in first + [b for b in self.base if b not in first]:
            if total >= seconds:
                break
            out.append(self._path(f))
            total += self.seconds.get(f, 2.0)
        return out

    def _share(self, intensity):
        """Share of the reference that is the emotion's own clips: 0.5 at LOW rising to 1.0 at HIGH and above.
        The reference sets the pitch and intonation; topped up to 30 s with neutral clips (the old mix), happy came
        out at neutral's pitch (19.1 st; her happy clips 24.4, emotion clips alone 24.2)."""
        return min(1.0, 0.5 + 0.5 * (intensity - LOW) / (HIGH - LOW))

    def resolve(self, emotion, intensity):
        """(emotion, intensity) -> dict(refs, caption, emoji, emotion, intensity)."""
        self._check()
        if emotion not in self.presets:
            log.warning('unknown emotion %r: using neutral', emotion)
            emotion = 'neutral'
        if not 0.0 <= intensity <= 1.0:
            log.warning('intensity %.2f outside 0..1: clamped', intensity)
            intensity = min(max(intensity, 0.0), 1.0)
        p = self.presets[emotion]
        caption, emoji, first = p.get('caption'), p.get('emoji') or '', []
        if emotion == 'neutral' or intensity <= 0.0:
            caption, emoji = self.presets['neutral'].get('caption'), ''
        elif intensity < LOW:
            caption, emoji = ('少し' + caption) if caption else None, ''
        else:
            first = [self._name(r) for r in p['refs']]
            if intensity > HIGH:
                caption = ('とても' + caption) if caption else None
                emoji *= 2
        seconds = None
        if first:                                    # the emotion's clips lead; less neutral top-up as it intensifies
            own = sum(self.seconds.get(f, 2.0) for f in first)
            seconds = min(self.ref_seconds, own / self._share(intensity))
        return {'refs': self._refs(first, seconds), 'caption': caption, 'emoji': emoji,
                'emotion': emotion, 'intensity': intensity}

    def set(self, emotion, intensity=1.0, duration=None):
        """A mood for the following utterances; with duration it fades to neutral afterwards."""
        self.mood = (emotion, intensity, duration, self.clock())

    def current(self):
        name, k, duration, t0 = self.mood
        if duration is not None:
            over = self.clock() - t0 - duration
            if over > 0:
                k *= max(0.0, 1.0 - over / FADE)
        return name, k

    def say(self, text, emotion=None, intensity=None, *, seed=None):
        """Synthesize one sentence. emotion None = the current mood. Returns tts_engine.Result (+ .condition)."""
        if emotion is None:
            emotion, intensity = self.current()
        c = self.resolve(emotion, 0.6 if intensity is None else intensity)
        r = self.engine.synthesize(c['emoji'] + text, c['refs'], c['caption'], seed=seed,
                                   num_steps=self.steps, duration_scale=self.duration_scale)
        r.condition = c
        return r

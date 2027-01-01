"""Lecture mode: split the model's reply into lines as it is being written, so her voice can start on the first line while the
model is still on the next ones.

A reply is one line per sentence group:  [emotion level] 日本語 ⟨⟩ English.  A line is *settled* (safe to speak) once the next line
has started, because an English-only line right after it is that line's subtitle and gets merged into it (main._parse_reply_lines).
The next line has "started" when it already shows Japanese, so a line waits for ~4 characters of its successor, not a whole line.
At the end of the reply every remaining line is settled."""
import re

TAG = re.compile(r'^\s*\[[^\]\n]*\]\s*')
JAPANESE = re.compile(r'[\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f]')
LATIN = re.compile(r'[A-Za-z]')
LOOP_STOP = 2                        # repeated lines in a row after which a looping model is stopped
START_CHARS = 3                      # how much of the next line must show before the previous one is let go

LECTURE_STYLE = ("Talk at length, in your own voice and your own personality, about what was just said or asked: a natural, flowing ramble "
                 "(up to about 25 lines), the way a person rants or yaps when they have a lot to say: opinions, reactions, little tangents, "
                 "memories, feelings. Stay on the subject they brought up. Do NOT turn it into a lesson (no math, science or step-by-step "
                 "teaching, no lists, no quiz at the end) unless they explicitly asked you to teach or explain something; if they did, "
                 "explain it properly, still in your own voice. Every line keeps the same format: [emotion level] Japanese ⟨⟩ English, "
                 "one or two short sentences per line, no blank lines.")
LECTURE_STYLE_JP = LECTURE_STYLE.replace('[emotion level] Japanese ⟨⟩ English', '[emotion level] Japanese (Japanese only: the English subtitles are made from it)')


def lecture_style():
    """The lecture instruction: Japanese only when the subtitle translator is installed (it writes every subtitle), else both halves."""
    from engine.llm import translator
    return LECTURE_STYLE_JP if translator.available() else LECTURE_STYLE


def looks_english_only(line):
    """True for a line that is only the English subtitle of the one before (no Japanese in its first characters)."""
    body = TAG.sub('', line, count=1).strip()
    head = body[:12]
    return bool(head) and not JAPANESE.search(head) and bool(LATIN.search(head))


def has_started(line):
    """The line shows enough to tell what it is (tag removed)."""
    return len(TAG.sub('', line, count=1).strip()) >= START_CHARS


class LineStream:
    """Feed text as it arrives; get back the groups of lines that have settled."""

    def __init__(self):
        self.text = ''
        self.given = 0                # groups already returned

    def _groups(self, final):
        """[(raw lines of the group joined by \\n, settled)] for everything seen so far."""
        raw = [ln.rstrip() for ln in self.text.replace('\r', '\n').split('\n')]
        complete, tail = raw[:-1], raw[-1]
        lines = [ln for ln in complete if ln.strip()]
        if tail.strip():
            lines.append(tail)
        groups = []
        for ln in lines:
            if groups and looks_english_only(ln):
                groups[-1].append(ln)
            else:
                groups.append([ln])
        out = []
        for i, g in enumerate(groups):
            nxt_started = i + 1 < len(groups) and has_started(groups[i + 1][0]) and not looks_english_only(groups[i + 1][0])
            # (the last group is settled only at the end: more of its subtitle may still arrive)
            out.append(('\n'.join(g), final or nxt_started))
        return out

    def feed(self, text, final=False):
        self.text += text
        settled = []
        groups = self._groups(final)
        n = 0
        while n < len(groups) and groups[n][1]:
            n += 1
        new = [g for g, _ in groups[self.given:n]]
        self.given = max(self.given, n)
        return new


SENTENCE = re.compile(r'[^。！？!?…]+[。！？!?…]*')   # the voice server's sentence split (voice_server.split_sentences)
FIRST_MIN_CHARS = 8                  # = voice_server.FIRST_MIN_CHARS: a shorter first sentence is voiced together with the next one
PHRASE_MIN_CHARS = 6                 # = voice_server.PHRASE_MIN_CHARS / PHRASE_REST_CHARS ("Start on her first phrase")
PHRASE_REST_CHARS = 4


class FirstSentence:
    """A normal (spoken) reply, streamed: her FIRST sentence goes to the voice as soon as the model has written it, the rest
    when the reply is done. The voice server already voices a first sentence of FIRST_MIN_CHARS or more as its own take and
    the rest as one continuous take (same seed), so the takes, and so the audio, are the same as voicing the finished reply;
    she only starts sooner. A shorter first sentence is voiced with what follows it there, so then nothing goes early.
    Same interface as LineStream: feed(text, final) -> groups (raw text, lines keep their [emotion level] tag)."""

    def __init__(self, phrase=False):
        self.text = ''
        self.cut = None               # None: undecided; 0: nothing goes early; >0: characters of self.text already given
        self.phrase = phrase          # "Start on her first phrase": the words through the first 、 go first (voice_server.first_phrase)

    def _first(self):
        """The length of the raw prefix (tag + first sentence) that may go now, 0 if it never can, None if not known yet."""
        text = self.text.replace('\r', '\n').lstrip('\n')
        lead = len(self.text) - len(text)
        nl = text.find('\n')
        line = text if nl < 0 else text[:nl]
        tag = TAG.match(line)
        if not tag:
            return None if nl < 0 and len(line) < 40 and line.lstrip().startswith('[') or not line.strip() else 0
        body = line[tag.end():]
        jp, delim, _en = body.partition(DELIM[0])
        if self.phrase:
            n = self._phrase(jp, bool(delim) or nl >= 0)
            if n is None or n > 0:
                return None if n is None else lead + tag.end() + n
        found = SENTENCE.findall(jp)
        if not found:
            return None if nl < 0 and not delim else 0
        first = found[0]
        settled = len(found) >= 2 or bool(delim) or nl >= 0          # its sentence ending is followed by more
        if not settled:
            return None
        if len(first.strip()) < FIRST_MIN_CHARS or not JAPANESE.search(first) or first.rstrip()[-1] not in '。！？!?…':
            return 0
        return lead + tag.end() + jp.index(first) + len(first)

    def _phrase(self, jp, line_done):
        """Where the first phrase of `jp` ends (its length in jp, through the 、) when it goes first, None while that is not known
        yet, 0 when it does not (then the first sentence decides, as without the setting). The voice server cuts the same phrase
        out of the whole reply (voice_server.first_phrase: the first 、 of the first sentence, at least PHRASE_MIN_CHARS before it
        and PHRASE_REST_CHARS after it), so both ways give the same takes."""
        ws = len(jp) - len(jp.lstrip())
        m = SENTENCE.match(jp.lstrip())
        first = m.group(0).strip() if m else ''
        ended = first[-1:] in ('。', '！', '？', '!', '?', '…') or line_done
        i = first.find('、')
        if i < 0:
            return 0 if ended else None
        if i + 1 < PHRASE_MIN_CHARS:
            return 0
        if len(first) - (i + 1) >= PHRASE_REST_CHARS:
            return ws + jp.lstrip().index(first) + i + 1
        return 0 if ended else None

    def feed(self, text, final=False):
        self.text += text
        out = []
        if self.cut is None:
            n = self._first()
            if n:
                out.append(self.text[:n].strip())
                self.cut = n
            elif n == 0:
                self.cut = 0
        if final:
            if self.cut:
                head = self.text[:self.cut]
                tag = TAG.match(head.lstrip('\r\n'))
                rest = self.text[self.cut:]
                first_line, nl, more = rest.partition('\n')
                rest = ((tag.group(0).strip() + ' ' + first_line.strip()) if first_line.strip() and tag else first_line) + nl + more
            else:
                rest = self.text
            if rest.strip():
                out.append(rest.strip())
        return out


TERMINAL = '。！？!?…」』）)."\''
DELIM = '\u27e8\u27e9'


def trim_capped(group):
    """A reply the token cap cut off ends mid-sentence. Give back the group without its unfinished tail: a last line whose
    Japanese does not end in a sentence ending is dropped whole (the voice would say half a word), and a half-written
    English subtitle is cut back to its last full sentence. '' if nothing complete is left."""
    lines = [ln for ln in group.split('\n') if ln.strip()]
    if not lines:
        return ''
    last = lines[-1]
    body = TAG.sub('', last, count=1)
    jp, _, en = body.partition(DELIM)
    jp_t = jp.strip()
    if not jp_t or not JAPANESE.search(jp_t):       # a tag alone (even half a tag), or an English-only tail: nothing to say
        return '\n'.join(lines[:-1])
    if jp_t[-1] not in TERMINAL:
        return '\n'.join(lines[:-1])               # the cut fell inside the sentence
    en_t = en.strip()
    if en_t and en_t[-1] not in TERMINAL:           # the cut fell inside the subtitle: keep its finished sentences
        cut = max(en_t.rfind(c) for c in '.!?')
        keep = en_t[:cut + 1].strip() if cut >= 0 else ''
        tag = TAG.match(last)
        lines[-1] = (tag.group(0) if tag else '') + jp_t + ((' ' + DELIM + ' ' + keep) if keep else '')
    return '\n'.join(lines)


def _bigrams(text):
    text = re.sub(r'[\s、。，．,.!?！？「」『』…～~\-]', '', text)
    return {text[i:i + 2] for i in range(len(text) - 1)}


def repeats(line, said, threshold=0.6):
    """True when `line` (Japanese) is mostly made of text already said (small models loop in long answers): the share of its
    character pairs found in `said`. Short lines (under 8 characters) never count: "はい。" may be said twice."""
    mine = _bigrams(line)
    if len(mine) < 7 or not said:
        return False
    return len(mine & _bigrams(said)) / len(mine) >= threshold


TEXTING_STYLE = ("This was sent as a text message in a phone messenger, not said out loud: answer the way you would text back, in one to three "
                 "short lines (each line becomes its own chat bubble), casual and quick, no stage directions. Every line keeps the same "
                 "format: [emotion level] Japanese ⟨⟩ English.")


def texting_style(cfg=None):
    """The texting instruction for a message typed in a messenger dock. A character's dock may add to it ("hint"): MomoTalk is
    Blue Archive's messenger, so hers says she is on MomoTalk."""
    from engine.llm import translator
    style = TEXTING_STYLE
    for dock in (cfg or {}).get('docks') or []:
        if isinstance(dock, dict) and dock.get('type') == 'messenger' and isinstance(dock.get('hint'), str) and dock['hint'].strip():
            style = dock['hint'].strip()[:400] + ' ' + style
            break
    if translator.available():
        style = style.replace('[emotion level] Japanese ⟨⟩ English', '[emotion level] Japanese (Japanese only: the English subtitles are made from it)')
    return style

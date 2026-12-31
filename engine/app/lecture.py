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

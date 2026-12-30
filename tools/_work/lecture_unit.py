"""LineStream (lecture mode) on realistic token streams: lines settle as soon as the next one starts, English-only continuation lines merge,
nothing is dropped, nothing is given twice, whatever the chunking of the tokens."""
import os, random, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from engine.app.lecture import LineStream
res = []
def ok(n, c, e=''): res.append(bool(c)); print(('PASS ' if c else 'FAIL ') + n, e)
REPLY = ("[warm 0.5] まず、今日のテーマは分数の足し算です。 ⟨⟩ First, today's topic is adding fractions.\n"
         "[concentrating 0.6] 分母が同じなら、分子だけを足します。 ⟨⟩ If the denominators match, you just add the numerators.\n"
         "[playful 0.5] たとえば、1/4 と 2/4 を足すと 3/4 ですね。\n"
         "For example, adding 1/4 and 2/4 gives 3/4.\n"
         "[stern 0.4] 分母が違うときは、先に通分してください。 ⟨⟩ When they differ, find a common denominator first.\n")
def run(chunks):
    s = LineStream(); out = []; first_at = None
    for i, c in enumerate(chunks):
        g = s.feed(c)
        if g and first_at is None: first_at = i
        out += g
    out += s.feed('', final=True)
    return out, first_at
whole = [REPLY]; out, _ = run(whole)
ok('four groups from five lines (the English-only line merges)', len(out) == 4, str(len(out)))
ok('the merged group holds both lines', 'For example' in out[2] and '3/4 ですね' in out[2])
ok('nothing lost or repeated', '\n'.join(out).replace('\n', '') == REPLY.replace('\n', ''))
rng = random.Random(7)
for trial in range(300):
    cuts = sorted(rng.sample(range(1, len(REPLY)), rng.randint(1, 40))); parts = [REPLY[a:b] for a, b in zip([0] + cuts, cuts + [len(REPLY)])]
    o, _ = run(parts)
    if o != out: ok('random chunking %d gives the same groups' % trial, False, str(o)[:200]); break
else:
    ok('300 random chunkings give identical groups', True)
# latency: the first line is released as soon as the second shows 3+ characters
s = LineStream(); line1 = "[warm 0.5] まず、今日のテーマは分数です。 ⟨⟩ First.\n"; g = s.feed(line1)
ok('first line waits for the next line to start', g == [])
g = s.feed("[warm 0.5] 分")
ok('...and is still waiting after 1 character', g == [])
g = s.feed("母が同じ")
ok('...released once the next line shows Japanese', len(g) == 1 and g[0].startswith('[warm 0.5] まず'), str(g))
g = s.feed("なら足します。 ⟨⟩ Same.\n"); ok('and the second is not released early', g == [])
g = s.feed('', final=True); ok('final releases the last line', len(g) == 1 and '分母が同じ' in g[0])
# subtitle line that arrives slowly must not release the previous line prematurely
s = LineStream(); s.feed("[warm 0.5] 一行目です。\n"); g = s.feed("Th"); ok('a slow English subtitle is not mistaken for a new line', g == [])
g = s.feed("is is line one.\n"); ok('still held', g == [])
g = s.feed("[warm 0.5] 二行目です。"); ok('released when Japanese follows', len(g) == 1 and 'This is line one.' in g[0], str(g))
# empty / junk
s = LineStream(); ok('empty reply gives nothing', s.feed('', final=True) == [])
s = LineStream(); ok('blank lines are ignored', s.feed("\n\n[warm 0.5] はい。\n\n", final=True) == ["[warm 0.5] はい。"])
from engine.app.lecture import repeats
said = "足し算を勉強するのは、数値の関係性を理解するためです。たとえば、3 かける 4 は 12 です。"
ok('an identical line is a repeat', repeats("足し算を勉強するのは、数値の関係性を理解するためです。", said))
ok('a reworded copy is a repeat', repeats("足し算を勉強するのは、数値の関係を理解するためですよ。たとえば、3 かける 4 は 12 です。", said))
ok('a new sentence is not', not repeats("次に、分母が違う場合の通分について説明します。", said))
ok('a short line (はい。) never counts', not repeats("はい。", "はい。はい。"))
ok('nothing said yet: never a repeat', not repeats("足し算を勉強するのは、数値の関係性を理解するためです。", ''))
# the token cap cuts a reply mid-line: no unfinished tail is voiced
from engine.app.lecture import trim_capped
full = "[warm 0.5] 完全な文です。 ⟨⟩ A complete sentence."
ok('a complete last line is kept as is', trim_capped(full) == full)
ok('a cut inside the Japanese drops that line', trim_capped(full + "\n[warm 0.5] 次に、通分のやり方を") == full)
ok('a tag alone at the end is dropped', trim_capped(full + "\n[warm 0.") == full)
ok('a cut inside the English keeps its finished sentences', trim_capped("[warm 0.5] 前半です。 ⟨⟩ The first. The sec") == "[warm 0.5] 前半です。 \u27e8\u27e9 The first.")
ok('a cut inside the first English sentence drops only the subtitle', trim_capped("[warm 0.5] 前半です。 ⟨⟩ The fir") == "[warm 0.5] 前半です。")
ok('a lone English tail is dropped', trim_capped(full + "\nAnd then we") == full)
ok('empty stays empty', trim_capped('') == '' and trim_capped('[warm') == '')
print('%d/%d passed' % (sum(res), len(res)))

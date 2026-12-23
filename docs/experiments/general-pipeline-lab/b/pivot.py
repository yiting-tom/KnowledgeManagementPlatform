import sys, collections
sys.path.insert(0, '.')
import enc_exp
rows = enc_exp.run()
m = collections.defaultdict(collections.Counter)
for lang, n, enc, r in rows:
    for k, v in r.items():
        m[(k, enc)][v] += 1
names = sorted({k for k, _ in m})
print("enc".ljust(10), *[k.ljust(22) for k in names])
for enc in enc_exp.ENCS:
    print(enc.ljust(10), *[" ".join(f"{a[0]}{c}" for a, c in sorted(m[(k, enc)].items())).ljust(22) for k in names])
print("\nP WRONG:", [(l, n, e) for l, n, e, r in rows if r['P'] == 'WRONG'])

# Example: car-auction advisor reel

Spec for a 43 s Spanish (Colombian voice) sales reel for a business that
advises buyers at US salvage-car auctions. It exercises every graphic type.

Media is not vendored. To render it, put licensed files under `stock/`,
`brand/` and `music/` with the names the spec uses (or edit the paths):

- `stock/`: aerial car lots, a damaged car, hail dents under shop lights, an
  inspector, a person winning on a laptop, money counting, a dealership
  handshake, a paint booth, key hand-over, welding, money, a road shot.
- `brand/`: `logo.png`, `intro-on-black.mp4` (logo sting on pure black),
  `montserrat.woff2`, and the three auction-house logos.
- `music/corporate-bed.wav`.

```bash
python ../../scripts/make_reel.py reel.json --work work/ --out reel.mp4
```

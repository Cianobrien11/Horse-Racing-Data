# Hurdle — 'What works where' (clean ranking model: form+jumping, NO OR)

Core-season clean UK/IRE data: 1,910 races, 16,639 runners (24 Oct 2025 - 1 May 2026).
LEAKAGE-SAFE features only (prior form-row finishes + jumping/completion). NO OR/mark (those are
contaminated by the one-time scrape). This is a RANKING study — which signals shortlist winners —
NOT a betting-edge claim. baseline = field-adjusted random (~1/field). Cells <25 races omitted.

## Distance bands — HANDICAP
band                   races    top1    top3   edge
sub-2m (<16f)            100   17.0%   47.0%  +4.8
2m-2m1f (16-17f)         180   17.2%   51.1%  +6.3
2m2f-2m3f (18-19f)       176   17.1%   49.4%  +5.8
2m4f-2m5f (20-21f)       215   19.1%   51.2%  +8.0
2m6f-2m7f (22-23f)       114   14.0%   45.6%  +1.4
3m+ (24f+)               133   22.6%   51.9% +10.2

## Distance bands — GRADED
band                   races    top1    top3   edge
sub-2m (<16f)             10   (too thin)
2m-2m1f (16-17f)          43   32.6%   62.8% +16.5
2m2f-2m3f (18-19f)        12   (too thin)
2m4f-2m5f (20-21f)        23   (too thin)
2m6f-2m7f (22-23f)        10   (too thin)
3m+ (24f+)                13   (too thin)

## Distance bands — OTHER
band                   races    top1    top3   edge
sub-2m (<16f)            108   30.6%   71.3% +17.6
2m-2m1f (16-17f)         298   34.9%   60.1% +23.9
2m2f-2m3f (18-19f)       120   35.0%   68.3% +21.8
2m4f-2m5f (20-21f)       128   29.7%   63.3% +16.1
2m6f-2m7f (22-23f)        31   35.5%   74.2% +20.0
3m+ (24f+)                11   (too thin)

## Per-track (all hurdles) — ranked by signal strength (edge)
course               races avgfld   top1   top3   edge
kelso                   35    9.0  42.9%  62.9% +30.9
newbury                 38   10.1  36.8%  60.5% +26.0
sedgefield              41    7.1  39.0%  75.6% +23.7
ascot                   27    9.1  37.0%  51.8% +23.5
leopardstown            32   13.1  31.2%  43.8% +21.8
fairyhouse              58   13.2  31.0%  55.2% +21.7
exeter                  35    9.2  34.3%  51.4% +21.3
musselburgh             29    8.5  34.5%  55.2% +21.3
haydock-park            36    8.6  33.3%  69.4% +20.2
doncaster               43    7.6  34.9%  60.5% +20.0
chepstow                43    9.8  30.2%  55.8% +18.8
limerick                42   11.8  26.2%  52.4% +16.5
southwell               28    8.6  28.6%  57.1% +16.2
wincanton               45    9.3  28.9%  60.0% +16.1
lingfield-park          26    7.5  30.8%  69.2% +16.0
fontwell-park           42    7.6  30.9%  69.0% +15.9
taunton                 51    9.0  27.5%  58.8% +15.3
market-rasen            32    7.9  28.1%  56.2% +14.9
ludlow                  37    8.4  27.0%  54.0% +13.2
plumpton                47    7.0  27.7%  72.3% +12.4
uttoxeter               33    8.3  24.2%  48.5% +10.9
naas                    35   12.6  20.0%  37.1% +10.2
navan                   30   12.6  20.0%  46.7% +10.0
thurles                 37   12.4  18.9%  48.6%  +9.7
punchestown             68   11.8  20.6%  55.9%  +9.6
cork                    28   13.9  17.9%  46.4%  +9.4
hereford                50    8.9  22.0%  58.0%  +9.1
cheltenham              31   10.7  19.4%  54.8%  +8.3
leicester               29    6.8  24.1%  62.1%  +7.8
wetherby                38    9.1  21.1%  68.4%  +7.7
carlisle                32    9.2  18.8%  46.9%  +6.9
clonmel                 27   12.8  14.8%  48.1%  +6.1
ffos-las                40    8.8  17.5%  65.0%  +4.5
ayr                     45    9.6  15.6%  46.7%  +3.9
newcastle               38    9.2  15.8%  68.4%  +3.8
catterick-bridge        32    8.6  15.6%  56.2%  +2.9
kempton-park            27    9.2  14.8%  59.3%  +2.9
warwick                 39    8.6  15.4%  56.4%  +2.1
huntingdon              38    9.1  13.2%  47.4%  +1.1
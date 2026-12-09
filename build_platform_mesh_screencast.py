#!/usr/bin/env python3
"""Build the Platform Mesh x IANUS screencast from the raw recording.

Silent, captioned, sectioned, variable speed-up. Writes one MP4 per language
plus a YouTube-style chapter list.

Usage:
  python3 build_platform_mesh_screencast.py --lang en
  python3 build_platform_mesh_screencast.py --lang de
  python3 build_platform_mesh_screencast.py --lang en --only 5    # encode one segment to test
"""

import argparse
import subprocess
from pathlib import Path

src_file = Path("/home/sava/Screencast/casts/2026-11-24/2026-11-24_17-47-47.mp4")
out_folder = src_file.parent

ap = argparse.ArgumentParser()
ap.add_argument("--src", default=str(src_file))
ap.add_argument("--out", default=str(out_folder))
ap.add_argument("--lang", choices=["en", "de"], default="en")
ap.add_argument("--only", type=int, default=0, help="encode only segment N (1-based), no concat")
ap.add_argument("--font-bold", default="/usr/share/fonts/opentype/inter/Inter-SemiBold.otf")
ap.add_argument("--font-reg", default="/usr/share/fonts/opentype/inter/Inter-Regular.otf")
args = ap.parse_args()

OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)
LANG = 0 if args.lang == "en" else 1  # index into (en, de) string pairs


def pick_font(*paths):
    for p in paths:
        if Path(p).exists():
            return p
    raise SystemExit("No font found, tried: " + ", ".join(paths))


FONT_B = pick_font(
    args.font_bold,
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
FONT_R = pick_font(
    args.font_reg,
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
CROP = "scale=1920:1080:flags=lanczos,setsar=1"  # raw recording is already 1920x1080
BG = "0x0f1a2b"
ACCENT = "0x7fd3c7"
CARD_DUR = 5.0


def t(s):
    """'mm:ss' -> seconds"""
    m, sec = s.split(":")
    return int(m) * 60 + float(sec)


def fmt(sec):
    """seconds -> 'mm:ss' for chapter list"""
    sec = int(round(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def esc(s):
    """Escape text for ffmpeg drawtext (text is single-quoted in the filter)."""
    return (
        s.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "’")
        .replace("%", "\\%")
        .replace(",", "\\,")
    )


# Sections: (raw start, raw end, speed, (step en, step de), (caption en, caption de), chapter title (en, de))
# Raw timestamps are estimates from scene changes and on-screen text (no speech transcription).
# Verify each boundary in the raw file before the final render.
SEGS = [
    ("00:00", "01:00", 2,
     ("1 · Organisation", "1 · Organisation"),
     ("Onboard the customer organisation in the Platform Mesh Portal",
      "Kundenorganisation im Platform Mesh Portal anlegen"),
     ("Onboard organisation", "Organisation anlegen")),
    ("01:00", "04:00", 3,
     ("2 · Sign-in (Keycloak)", "2 · Anmeldung (Keycloak)"),
     ("Set the user password in Keycloak and sign in to the new organisation",
      "Benutzerpasswort in Keycloak setzen und in der neuen Organisation anmelden"),
     ("Set password and sign in", "Passwort setzen und anmelden")),
    ("04:00", "05:30", 2,
     ("3 · Workspace", "3 · Workspace"),
     ("Create the workspace that hosts the services",
      "Workspace für die Services anlegen"),
     ("Create workspace", "Workspace anlegen")),
    ("05:30", "07:00", 1.5,
     ("4 · Marketplace", "4 · Marketplace"),
     ("Enable the material data and simulation services",
      "Material- und Simulationsservices aktivieren"),
     ("Enable services", "Services aktivieren")),
    ("07:00", "08:00", 1,
     ("5 · Material provider A", "5 · Materialprovider A"),
     ("Connect the material provider and add PP2000",
      "Materialprovider verbinden und PP2000 hinzufügen"),
     ("Material provider", "Materialprovider")),
    ("08:00", "09:00", 1.5,
     ("6 · IANUS materials", "6 · IANUS Materialien"),
     ("Submit the material to the IANUS material database",
      "Material in die IANUS-Materialdatenbank übertragen"),
     ("Submit material to IANUS", "Material an IANUS übergeben")),
    ("09:00", "10:45", 2,
     ("7 · Simulation setup (StrömungsRaum)", "7 · Simulationsaufbau (StrömungsRaum)"),
     ("Create the injection molding simulation: material, CAD model, injection point",
      "Spritzgießsimulation anlegen: Material, CAD-Modell, Anspritzpunkt"),
     ("Create simulation", "Simulation anlegen")),
    ("10:45", "11:30", 1,
     ("8 · Monitoring", "8 · Monitoring"),
     ("Monitor the simulation from the portal (status: pending)",
      "Simulation im Portal überwachen (Status: pending)"),
     ("Monitor simulation", "Simulation überwachen")),
    ("11:30", "13:00", 3,
     ("9 · Backend: dry run and HPC", "9 · Backend: Dry Run und HPC"),
     ("Cluster picks up the job, status moves to processing",
      "Cluster übernimmt den Job, Status wechselt zu processing"),
     ("Dry run on HPC", "Dry Run auf HPC")),
    ("13:00", "14:30", 1,
     ("10 · Results", "10 · Ergebnisse"),
     ("Simulation completed, results available in the portal",
      "Simulation abgeschlossen, Ergebnisse im Portal verfügbar"),
     ("Results", "Ergebnisse")),
    ("14:30", "15:33", 3,
     ("10 · Results", "10 · Ergebnisse"),
     ("Results overview", "Ergebnisübersicht"),
     ("Results overview", "Ergebnisübersicht")),
]

# Extra cuts inside a segment, in raw-file seconds: (start, end). Left empty until
# the waiting periods are timed in the raw file (5-minute timeout, pending phase).
CUTS = []

TITLE = (
    ("Platform Mesh x IANUS Simulation", "Platform Mesh x IANUS Simulation"),
    ("From material data to an injection molding simulation on HPC",
     "Von Materialdaten zur Spritzgießsimulation auf dem HPC"),
    ("Demo - Peiler & Klein use case (EcoTwin)", "Demo - Anwendungsfall Peiler & Klein (EcoTwin)"),
)
END = (
    ("Platform Mesh orchestrates - providers compute",
     "Platform Mesh orchestriert - Provider rechnen"),
    ("No computation or storage on the platform: it connects services and links to results",
     "Keine Berechnung und keine Speicherung auf der Plattform: sie verbindet Services und verlinkt Ergebnisse"),
)


def card(name, lines, dur):
    """Title or end card: colored background with centered text lines."""
    f = OUT / f"{name}_{args.lang}.mp4"
    filters = []
    y = 400
    for txt, size, font in lines:
        filters.append(
            f"drawtext=fontfile={font}:text='{esc(txt)}':fontsize={size}:"
            f"fontcolor=white:x=(w-text_w)/2:y={y}"
        )
        y += size + 40
    filters += ["fade=in:0:15", f"fade=out:st={dur - 0.5}:d=0.5"]
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", f"color=c={BG}:s=1920x1080:r=30:d={dur}",
            "-vf", ",".join(filters),
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", str(f),
        ],
        check=True,
    )
    return f


def segment_file(i, a, b, sp, step, cap):
    """Encode one kept section: cut, speed-up, caption bar, silent."""
    s, e = t(a), t(b)
    vf = [
        CROP,
        f"setpts=(PTS-STARTPTS)/{sp:g}",
        "fps=30",
        f"drawbox=x=0:y=ih-120:w=iw:h=120:color={BG}@0.85:t=fill",
        f"drawtext=fontfile={FONT_R}:text='{esc(step)}':fontsize=26:fontcolor={ACCENT}:x=40:y=h-108",
        f"drawtext=fontfile={FONT_B}:text='{esc(cap)}':fontsize=40:fontcolor=white:x=40:y=h-68",
    ]
    if sp > 1:
        vf.append(
            f"drawtext=fontfile={FONT_B}:text='{sp:g}x speed':fontsize=30:fontcolor=white:"
            f"box=1:boxcolor={BG}@0.75:boxborderw=12:x=w-text_w-40:y=h-100"
        )
    f = OUT / f"{i:02d}_{args.lang}.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-ss", str(s), "-t", str(e - s), "-i", args.src,
            "-an", "-vf", ",".join(vf),
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", "30", str(f),
        ],
        check=True,
    )
    return f


# Test mode: encode one segment only
if args.only:
    a, b, sp, step, cap, _ = SEGS[args.only - 1]
    print(segment_file(args.only, a, b, sp, step[LANG], cap[LANG]))
    raise SystemExit(0)

parts = []
chapters = []
cursor = 0.0  # output timeline in seconds

title_file = card("00_title", [
    (TITLE[0][LANG], 72, FONT_B),
    (TITLE[1][LANG], 40, FONT_R),
    (TITLE[2][LANG], 32, FONT_R),
], CARD_DUR)
parts.append(title_file)
chapters.append((cursor, "Intro" if LANG == 0 else "Einleitung"))
cursor += CARD_DUR

for i, (a, b, sp, step, cap, chap) in enumerate(SEGS, 1):
    f = segment_file(i, a, b, sp, step[LANG], cap[LANG])
    parts.append(f)
    chapters.append((cursor, chap[LANG]))
    dur = (t(b) - t(a)) / sp
    cursor += dur
    print(f"{i:02d} {a}-{b} {sp:g}x -> {dur:.1f}s", flush=True)

end_file = card("99_end", [
    (END[0][LANG], 56, FONT_B),
    (END[1][LANG], 34, FONT_R),
], CARD_DUR)
parts.append(end_file)
chapters.append((cursor, "Summary" if LANG == 0 else "Zusammenfassung"))
cursor += CARD_DUR

lst = OUT / f"list_{args.lang}.txt"
lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
final = OUT / f"platform-mesh-ianus-demo-{args.lang}.mp4"
subprocess.run(
    [
        "ffmpeg", "-v", "error", "-y",
        "-f", "concat", "-safe", "0", "-i", str(lst),
        "-c", "copy", "-movflags", "+faststart", str(final),
    ],
    check=True,
)

chap_file = OUT / f"chapters_{args.lang}.txt"
chap_file.write_text("".join(f"{fmt(ts)} {name}\n" for ts, name in chapters))
print(f"video: {final}")
print(f"chapters: {chap_file}")
print(f"total length: {fmt(cursor)}")

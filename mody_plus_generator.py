"""
ModyPlus_Generator.py
A single-file Python + Tkinter GUI to generate "Mody+"-style videos using ffmpeg.

License: MIT

Features implemented:
- GUI for selecting source files/folders, presets (YTP era styles), remix modes
- Parameters: speed, loop, pitch shift (via asetrate+atempo), random cuts, chaos edits
- Simple overlay of meme images/text
- Builds ffmpeg command(s) and runs them via subprocess
- Exports a single MP4 output (user may change format)

How to use:
1. Install ffmpeg and ensure it's in your PATH.
2. Install Python 3.8+.
3. Optional: pip install pillow (for image handling) and numpy if using random trimming.
4. Run: python ModyPlus_Generator.py

Notes & Warnings:
- This tool assumes you own or have the rights to use source videos.
- This script generates ffmpeg commands and runs them locally; ensure ffmpeg is installed.
- "Mody+ format" specifics were not provided; output is a standard MP4 ready for further processing.

This is a starting point — expand presets, add more sophisticated filtergraphs, or integrate a job queue/multi-threading.

"""

import os
import sys
import subprocess
import tempfile
import random
import shlex
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
try:
    from PIL import Image, ImageTk
    PIL_AVAILABLE = True
except Exception:
    PIL_AVAILABLE = False

# --------------------------- Configuration / Helpers ---------------------------
DEFAULT_OUTPUT = "mody_plus_output.mp4"
SUPPORTED_VIDEO_EXT = [".mp4", ".mkv", ".mov", ".webm", ".avi"]

# Utility: run shell command
def run_cmd(cmd, capture=False):
    print("Running:", cmd)
    if capture:
        return subprocess.run(shlex.split(cmd), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    else:
        return subprocess.run(shlex.split(cmd))

# Ensure ffmpeg exists
def ffmpeg_exists():
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return True
    except FileNotFoundError:
        return False

# Trim helper creates a temporary trimmed clip using ffmpeg
def create_trimmed_clip(input_path, start, duration, out_dir):
    out = Path(out_dir) / f"trim_{Path(input_path).stem}_{int(start*1000)}.mp4"
    cmd = f"ffmpeg -y -ss {start} -i {shlex.quote(str(input_path))} -t {duration} -c copy {shlex.quote(str(out))}"
    run_cmd(cmd)
    return out

# Audio pitch shift via asetrate and atempo: to pitch up by n semitones => factor = 2**(n/12).
# We implement pitch shift by resampling audio rate then correcting rate with atempo when possible.
def pitch_filter(semitones):
    if semitones == 0:
        return None
    factor = 2 ** (semitones / 12.0)
    # asetrate then atempo to preserve duration (approx). Note: atempo supports 0.5-2 range; chain if needed.
    atempo = factor
    # Break atempo into allowed range chain
    atempo_filters = []
    remaining = atempo
    while remaining < 0.5 or remaining > 2.0:
        if remaining > 2.0:
            atempo_filters.append("atempo=2.0")
            remaining /= 2.0
        elif remaining < 0.5:
            atempo_filters.append("atempo=0.5")
            remaining /= 0.5
    atempo_filters.append(f"atempo={remaining:.6f}")
    atempo_chain = ",".join(atempo_filters)
    return f"asetrate=44100*{factor:.6f},{atempo_chain},aresample=44100"

# Build audio speed filter for general speed changes (e.g., faster/relax)
def audio_speed_filter(speed):
    # speed = 1.0 => no change. For audio, use atempo (0.5-2.0); chain if outside
    if speed == 1.0:
        return None
    filters = []
    remaining = speed
    while remaining < 0.5 or remaining > 2.0:
        if remaining > 2.0:
            filters.append("atempo=2.0")
            remaining /= 2.0
        elif remaining < 0.5:
            filters.append("atempo=0.5")
            remaining /= 0.5
    filters.append(f"atempo={remaining:.6f}")
    return ",".join(filters)

# --------------------------- Presets & Styles ---------------------------
YTP_PRESETS = {
    '1990s': {
        'glitchiness': 0.2,
        'pitch_semitones': -2,
        'speed': 1.0,
        'grain': True
    },
    '2000s': {
        'glitchiness': 0.35,
        'pitch_semitones': -4,
        'speed': 1.05,
        'grain': True
    },
    '2010s': {
        'glitchiness': 0.5,
        'pitch_semitones': 0,
        'speed': 1.1,
        'grain': False
    },
    '2020s': {
        'glitchiness': 0.7,
        'pitch_semitones': 3,
        'speed': 1.2,
        'grain': False
    },
}

REMIX_MODES = [
    'relax',
    'random',
    'faster',
    'loop',
    'music_video',
    'chaos'
]

# --------------------------- GUI ---------------------------
class ModyPlusGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Mody+ Generator")
        self.geometry("900x600")
        self.source_files = []
        self.meme_image = None
        self.setup_ui()

    def setup_ui(self):
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill=tk.BOTH, expand=True)

        # Left: file list and controls
        left = ttk.Frame(frm)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.file_listbox = tk.Listbox(left, height=12)
        self.file_listbox.pack(fill=tk.BOTH, expand=True)

        btn_frame = ttk.Frame(left)
        btn_frame.pack(fill=tk.X)
        ttk.Button(btn_frame, text="Add Files", command=self.add_files).pack(side=tk.LEFT)
        ttk.Button(btn_frame, text="Add Folder", command=self.add_folder).pack(side=tk.LEFT)
        ttk.Button(btn_frame, text="Remove Selected", command=self.remove_selected).pack(side=tk.LEFT)

        # Middle: presets
        mid = ttk.Frame(frm, padding=(12,0))
        mid.pack(side=tk.LEFT, fill=tk.Y)

        ttk.Label(mid, text="YTP Era Preset:").pack(anchor=tk.W)
        self.preset_var = tk.StringVar(value='2010s')
        for p in YTP_PRESETS.keys():
            ttk.Radiobutton(mid, text=p, variable=self.preset_var, value=p).pack(anchor=tk.W)

        ttk.Label(mid, text="Remix Mode:").pack(anchor=tk.W, pady=(10,0))
        self.remix_var = tk.StringVar(value='random')
        remix_menu = ttk.Combobox(mid, values=REMIX_MODES, textvariable=self.remix_var, state='readonly')
        remix_menu.pack(anchor=tk.W)

        ttk.Label(mid, text="Pitch (semitones):").pack(anchor=tk.W, pady=(10,0))
        self.pitch_spin = ttk.Spinbox(mid, from_=-12, to=12, width=5)
        self.pitch_spin.set('0')
        self.pitch_spin.pack(anchor=tk.W)

        ttk.Label(mid, text="Speed multiplier:").pack(anchor=tk.W, pady=(10,0))
        self.speed_entry = ttk.Entry(mid, width=6)
        self.speed_entry.insert(0, '1.0')
        self.speed_entry.pack(anchor=tk.W)

        ttk.Label(mid, text="Output filename:").pack(anchor=tk.W, pady=(10,0))
        self.output_entry = ttk.Entry(mid, width=25)
        self.output_entry.insert(0, DEFAULT_OUTPUT)
        self.output_entry.pack(anchor=tk.W)

        ttk.Label(mid, text="Chaos level (0-1):").pack(anchor=tk.W, pady=(10,0))
        self.chaos_scale = ttk.Scale(mid, from_=0.0, to=1.0, orient=tk.HORIZONTAL)
        self.chaos_scale.set(0.2)
        self.chaos_scale.pack(fill=tk.X)

        # Meme overlay
        ttk.Label(mid, text="Meme overlay (optional):").pack(anchor=tk.W, pady=(10,0))
        ttk.Button(mid, text="Choose Image", command=self.choose_meme_image).pack(anchor=tk.W)
        self.meme_preview_label = ttk.Label(mid, text="(no image)")
        self.meme_preview_label.pack(anchor=tk.W)

        # Right: action and logs
        right = ttk.Frame(frm)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        ttk.Button(right, text="Generate", command=self.generate).pack(fill=tk.X)
        ttk.Button(right, text="Preview ffmpeg command", command=self.show_ffmpeg_command).pack(fill=tk.X)

        ttk.Label(right, text="Log:").pack(anchor=tk.W)
        self.log = tk.Text(right, height=20)
        self.log.pack(fill=tk.BOTH, expand=True)

    # File operations
    def add_files(self):
        files = filedialog.askopenfilenames(filetypes=[('Video files', '*.mp4 *.mkv *.mov *.webm *.avi'), ('All files','*.*')])
        for f in files:
            if f not in self.source_files:
                self.source_files.append(f)
                self.file_listbox.insert(tk.END, f)

    def add_folder(self):
        folder = filedialog.askdirectory()
        if not folder:
            return
        for p in Path(folder).iterdir():
            if p.suffix.lower() in SUPPORTED_VIDEO_EXT:
                self.source_files.append(str(p))
                self.file_listbox.insert(tk.END, str(p))

    def remove_selected(self):
        sel = list(self.file_listbox.curselection())
        for i in reversed(sel):
            self.file_listbox.delete(i)
            del self.source_files[i]

    def choose_meme_image(self):
        img = filedialog.askopenfilename(filetypes=[('Image files','*.png *.jpg *.jpeg *.gif'), ('All','*.*')])
        if not img:
            return
        self.meme_image = img
        if PIL_AVAILABLE:
            im = Image.open(img)
            im.thumbnail((200,120))
            tkim = ImageTk.PhotoImage(im)
            self.meme_preview_label.config(image=tkim, text='')
            self.meme_preview_label.image = tkim
        else:
            self.meme_preview_label.config(text=os.path.basename(img))

    def log_write(self, *parts):
        txt = " ".join(str(p) for p in parts) + "\n"
        self.log.insert(tk.END, txt)
        self.log.see(tk.END)
        print(txt, end='')

    # Build ffmpeg command based on options; returns a list of steps (each step is a command string)
    def build_pipeline(self):
        if not self.source_files:
            raise RuntimeError("No source files selected")
        preset = YTP_PRESETS.get(self.preset_var.get(), {})
        remix = self.remix_var.get()
        pitch = float(self.pitch_spin.get()) if self.pitch_spin.get() else 0.0
        try:
            speed = float(self.speed_entry.get())
        except Exception:
            speed = 1.0
        chaos = float(self.chaos_scale.get())
        out_filename = self.output_entry.get() or DEFAULT_OUTPUT

        workdir = Path(tempfile.mkdtemp(prefix='modyplus_'))
        self.log_write('Workdir:', workdir)

        # Step 1: extract/trim a set of short clips according to remix mode
        clips = []
        for src in self.source_files:
            # determine durations to trim based on remix
            dur = 2.0 + random.random()*3.0  # base clip length 2-5s
            if remix == 'relax':
                dur = 6.0 + random.random()*6.0
            elif remix == 'faster':
                dur = 1.0 + random.random()*1.5
            elif remix == 'music_video':
                dur = 4.0 + random.random()*4.0
            elif remix == 'loop':
                dur = 3.0

            # choose random start inside video
            # get video duration via ffprobe (best-effort)
            try:
                probe = subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1', src], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                total_dur = float(probe.stdout.strip()) if probe.stdout.strip() else 30.0
            except Exception:
                total_dur = 30.0
            start = max(0.0, random.random()*(max(0.0, total_dur - dur)))

            # if chaos, sometimes pick extremely short or long
            if random.random() < chaos:
                dur = max(0.3, dur * random.choice([0.25, 0.5, 2.0, 3.0]))

            trimmed = create_trimmed_clip(src, start, dur, workdir)
            clips.append(trimmed)
            self.log_write('Trimmed', trimmed)

        # Step 2: apply audio manipulations & optional pitch
        processed_clips = []
        for i, c in enumerate(clips):
            out = Path(workdir) / f"proc_{i}.mp4"
            afilters = []
            pf = pitch_filter(int(pitch))
            if pf:
                afilters.append(pf)
            asf = audio_speed_filter(speed)
            if asf:
                afilters.append(asf)
            afilter_str = ",".join([f for f in afilters if f]) if afilters else None

            # video filter: simple glitch effect placeholder using tblend & geq manipulation when chaos
            vfilters = []
            if random.random() < chaos:
                # insert a stutter effect via mpdecimate/tblend
                vfilters.append("tblend=all_mode=addition:all_opacity=0.7,framestep=2")
            if preset.get('grain'):
                vfilters.append("noise=alls=20:allf=t")
            vfilter_str = ",".join(vfilters) if vfilters else None

            cmd = f"ffmpeg -y -i {shlex.quote(str(c))} "
            if vfilter_str:
                cmd += f"-vf \"{vfilter_str}\" "
            if afilter_str:
                cmd += f"-af \"{afilter_str}\" "
            cmd += f"-c:v libx264 -preset veryfast -crf 23 -c:a aac -b:a 128k {shlex.quote(str(out))}"
            run_cmd(cmd)
            processed_clips.append(out)
            self.log_write('Processed', out)

        # Step 3: concatenate processed clips
        concat_txt = Path(workdir)/"concat_list.txt"
        with open(concat_txt, 'w', encoding='utf-8') as f:
            for p in processed_clips:
                f.write(f"file '{p.as_posix()}'\n")
        final_intermediate = Path(workdir)/"joined.mp4"
        cmd_concat = f"ffmpeg -y -f concat -safe 0 -i {shlex.quote(str(concat_txt))} -c copy {shlex.quote(str(final_intermediate))}"
        run_cmd(cmd_concat)
        self.log_write('Concatenated to', final_intermediate)

        # Step 4: optional overlay meme
        final_out = Path(out_filename).resolve()
        if self.meme_image:
            # scale overlay and place in corner; use simple overlay filter
            overlay_filter = f"[0:v][1:v] overlay=W-w-10:H-h-10"
            cmd_overlay = f"ffmpeg -y -i {shlex.quote(str(final_intermediate))} -i {shlex.quote(self.meme_image)} -filter_complex \"{overlay_filter}\" -c:a copy {shlex.quote(str(final_out))}"
            run_cmd(cmd_overlay)
            self.log_write('Overlayed meme ->', final_out)
        else:
            # remux to output
            cmd_out = f"ffmpeg -y -i {shlex.quote(str(final_intermediate))} -c:v libx264 -preset veryfast -crf 20 -c:a aac -b:a 192k {shlex.quote(str(final_out))}"
            run_cmd(cmd_out)
            self.log_write('Exported ->', final_out)

        # Done
        return [str(p) for p in processed_clips], str(final_out)

    def show_ffmpeg_command(self):
        try:
            # build pipeline but do not run heavy ffmpeg commands; instead show a synthesized plan
            if not self.source_files:
                messagebox.showinfo('No files', 'Please add source files first')
                return
            preset = self.preset_var.get()
            remix = self.remix_var.get()
            pitch = self.pitch_spin.get()
            speed = self.speed_entry.get()
            chaos = f"{self.chaos_scale.get():.2f}"
            txt = f"Preset: {preset}\nRemix: {remix}\nPitch: {pitch}\nSpeed: {speed}\nChaos: {chaos}\nFiles: {len(self.source_files)}\n\nThis GUI will: trim random segments, apply pitch/speed audio filters, optionally add glitch/video filters, concatenate, and optionally overlay a meme image.\n\nIt will call ffmpeg for: trimming, processing each clip (video+audio filters), concatenation, final export/overlay."
            messagebox.showinfo('Planned ffmpeg pipeline', txt)
        except Exception as e:
            messagebox.showerror('Error', str(e))

    def generate(self):
        if not ffmpeg_exists():
            messagebox.showerror('ffmpeg not found', 'ffmpeg not found in PATH. Please install ffmpeg and restart.')
            return
        try:
            self.log_write('Starting generation...')
            processed, out = self.build_pipeline()
            self.log_write('Generation complete. Output:', out)
            messagebox.showinfo('Done', f'Generated: {out}')
        except Exception as e:
            self.log_write('Error during generation:', e)
            messagebox.showerror('Generation error', str(e))

# --------------------------- Main ---------------------------
if __name__ == '__main__':
    app = ModyPlusGUI()
    app.mainloop()

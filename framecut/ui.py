"""Desktop interface for Framecut."""

import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from .session import FirefoxSession

from urllib.parse import urlsplit

from .diagnostics import diagnostics, check_latest
from .providers import resolve, stage
from .service import inspect_local, inspect_video, parse_time, save_video

BACKGROUND = "#F1F3F8"
WHITE = "#FFFFFF"
INK = "#182238"
MUTED = "#505C73"
LINE = "#D6DCE8"
ACCENT = "#334FD0"
FONT = "Helvetica Neue"


def format_time(seconds):
    milliseconds = round(seconds * 1000)
    minutes, remainder = divmod(milliseconds, 60000)
    whole, fraction = divmod(remainder, 1000)
    suffix = f".{fraction:03d}".rstrip("0") if fraction else ""
    if minutes >= 60:
        return f"{minutes // 60}:{minutes % 60:02d}:{whole:02d}{suffix}"
    return f"{minutes}:{whole:02d}{suffix}"


class Framecut:
    def __init__(self, root):
        self.root = root
        self.root.title("Framecut")
        self.root.geometry("760x745")
        self.root.minsize(640, 715)
        self.root.configure(background=BACKGROUND)
        self.events = queue.Queue()
        self.video = None
        self.loaded_url = None
        self.output = None
        self.busy = False
        self.close_pending = False
        self.profile = None
        self.session = None
        self.removing_profile = False

        self.url = tk.StringVar()
        self.quality = tk.StringVar()
        self.folder = tk.StringVar(value=str(Path.home() / "Downloads"))
        self.mode = tk.StringVar(value="whole")
        self.start = tk.StringVar(value="0:00")
        self.end = tk.StringVar()
        self.encoding = tk.StringVar(value="precise")
        self.title = tk.StringVar(value="Load a video to see its title and length.")
        self.duration = tk.StringVar()
        self.status = tk.StringVar(value="Use Framecut for videos you have permission to download.")
        self.progress = tk.DoubleVar()

        self.setup_styles()
        self.build()
        self.url.trace_add("write", self.on_url_changed)
        self.refresh_controls()
        self.link_entry.focus_set()
        self.root.protocol("WM_DELETE_WINDOW", self.request_close)
        if self.root.tk.call("tk", "windowingsystem") == "aqua":
            self.root.createcommand("tk::mac::Quit", self.request_close)
        self.root.after(60, self.poll)

    def setup_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=(FONT, 13), background=WHITE, foreground=INK)
        style.configure("TButton", padding=(13, 9), borderwidth=1, bordercolor=LINE, lightcolor=WHITE,
                        darkcolor=WHITE, background="#EEF1FA")
        style.map("TButton", background=[("active", "#E1E7FA")], foreground=[("disabled", "#717B90")])
        style.configure("Primary.TButton", background=ACCENT, foreground=WHITE, bordercolor=ACCENT,
                        lightcolor=ACCENT, darkcolor=ACCENT, font=(FONT, 13, "bold"))
        style.map("Primary.TButton", background=[("disabled", "#E1E5F2"), ("active", "#273EAC")],
                  foreground=[("disabled", "#656F84")], bordercolor=[("disabled", "#D6DCE8")])
        for widget in ("TEntry", "TCombobox"):
            style.configure(widget, padding=(8, 7), bordercolor=LINE, lightcolor=WHITE, darkcolor=WHITE,
                            fieldbackground=WHITE)
            style.map(widget, fieldbackground=[("disabled", "#F2F4F8"), ("readonly", WHITE)],
                      bordercolor=[("focus", ACCENT)])
        style.configure("TRadiobutton", padding=(0, 2))
        style.map("TRadiobutton", background=[("active", WHITE)], foreground=[("disabled", "#68758C")],
                  indicatorcolor=[("selected", ACCENT), ("!selected", WHITE)])
        style.configure("Horizontal.TProgressbar", thickness=5, troughcolor="#DCE2EF", background=ACCENT,
                        bordercolor="#DCE2EF", lightcolor=ACCENT, darkcolor=ACCENT)

    def label(self, container, text="", *, variable=None, color=INK, size=13, bold=False, bg=WHITE):
        return tk.Label(container, text=text, textvariable=variable, bg=bg, fg=color, anchor="w",
                        font=(FONT, size, "bold" if bold else "normal"), justify="left")

    def section(self, parent, title):
        card = tk.Frame(parent, bg=WHITE, highlightthickness=1, highlightbackground=LINE,
                        padx=18, pady=13)
        card.pack(fill="x", pady=(0, 10))
        self.label(card, title, size=17, bold=True).pack(fill="x", pady=(0, 9))
        return card

    def build(self):
        hero = tk.Frame(self.root, bg=INK, padx=29, pady=16)
        hero.pack(fill="x")
        self.health = ttk.Button(hero, text="Diagnostics", command=self.diagnose)
        self.health.pack(side="right", padx=(8, 0))
        self.account = ttk.Button(hero, text="YouTube sign-in", command=self.manage_session)
        self.account.pack(side="right")
        self.label(hero, "Framecut", color=WHITE, size=29, bold=True, bg=INK).pack(fill="x")
        self.label(hero, "Save a video or cut it to the moments you need.", color="#D8E1F7", bg=INK).pack(fill="x")

        body = tk.Frame(self.root, bg=BACKGROUND, padx=27, pady=14)
        body.pack(fill="both", expand=True)

        source = self.section(body, "Video")
        link = tk.Frame(source, bg=WHITE)
        link.pack(fill="x")
        link.columnconfigure(0, weight=1)
        self.label(link, "YouTube, NASA, Commons or HTTPS media URL", bold=True).grid(row=0, column=0, sticky="w", pady=(0, 3))
        self.link_entry = ttk.Entry(link, textvariable=self.url)
        self.link_entry.grid(row=1, column=0, sticky="ew")
        self.link_entry.bind("<Return>", lambda event: self.load())
        self.load_button = ttk.Button(link, text="Load video", command=self.load)
        self.load_button.grid(row=1, column=1, padx=(8, 0))

        self.local_button = ttk.Button(link, text="Open file…", command=self.open_file)
        self.local_button.grid(row=1, column=2, padx=(8, 0))

        info = tk.Frame(source, bg=WHITE)
        info.pack(fill="x", pady=(8, 0))
        self.label(info, variable=self.duration, bold=True).pack(side="right", padx=(7, 0))
        self.label(info, variable=self.title, color=MUTED).pack(side="left", fill="x", expand=True)

        options = self.section(body, "Save options")
        upper = tk.Frame(options, bg=WHITE)
        upper.pack(fill="x")
        upper.columnconfigure(1, weight=1)
        self.label(upper, "Quality", bold=True).grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.format_picker = ttk.Combobox(upper, textvariable=self.quality, state="disabled")
        self.format_picker.grid(row=0, column=1, sticky="ew")
        self.quality.set("Load a video to choose quality")

        modes = tk.Frame(options, bg=WHITE)
        modes.pack(fill="x", pady=(8, 3))
        self.whole_radio = ttk.Radiobutton(modes, text="Full video", variable=self.mode, value="whole",
                                          command=self.refresh_controls)
        self.whole_radio.pack(side="left")
        self.clip_radio = ttk.Radiobutton(modes, text="Clip", variable=self.mode, value="clip",
                                         command=self.refresh_controls)
        self.clip_radio.pack(side="left", padx=(17, 0))

        times = tk.Frame(options, bg=WHITE)
        times.pack(fill="x")
        self.label(times, "Start", bold=True).grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.start_entry = ttk.Entry(times, textvariable=self.start, width=12)
        self.start_entry.grid(row=0, column=1)
        self.label(times, "End", bold=True).grid(row=0, column=2, sticky="w", padx=(13, 6))
        self.end_entry = ttk.Entry(times, textvariable=self.end, width=12)
        self.end_entry.grid(row=0, column=3)
        self.label(times, "Seconds or hh:mm:ss", color=MUTED, size=12).grid(row=0, column=4, padx=(12, 0))

        encodings = tk.Frame(options, bg=WHITE)
        encodings.pack(fill="x", pady=(5, 0))
        self.precise_radio = ttk.Radiobutton(encodings, text="Precise (MP4)", variable=self.encoding,
                                            value="precise", command=self.refresh_controls)
        self.precise_radio.pack(side="left")
        self.fast_radio = ttk.Radiobutton(encodings, text="Fast (MKV)", variable=self.encoding, value="fast",
                                         command=self.refresh_controls)
        self.fast_radio.pack(side="left", padx=(16, 0))
        self.clip_note = tk.StringVar()
        self.label(options, variable=self.clip_note, color=MUTED, size=12).pack(fill="x", pady=(3, 0))

        destination = self.section(body, "Destination")
        location = tk.Frame(destination, bg=WHITE)
        location.pack(fill="x")
        location.columnconfigure(0, weight=1)
        self.folder_entry = ttk.Entry(location, textvariable=self.folder)
        self.folder_entry.grid(row=0, column=0, sticky="ew")
        self.browse_button = ttk.Button(location, text="Choose folder…", command=self.choose_folder)
        self.browse_button.grid(row=0, column=1, padx=(8, 0))

        footer = tk.Frame(body, bg=BACKGROUND)
        footer.pack(fill="x")
        footer.columnconfigure(0, weight=1)
        self.save_button = ttk.Button(footer, text="Save video", style="Primary.TButton", command=self.save)
        self.save_button.grid(row=0, column=2, sticky="e")
        self.reveal_button = ttk.Button(footer, text="Show in Finder", command=self.reveal)
        self.reveal_button.grid(row=0, column=1, sticky="e", padx=(0, 8))
        self.reveal_button.grid_remove()
        ttk.Progressbar(footer, variable=self.progress, maximum=1).grid(row=1, column=0, columnspan=3,
                                                                         sticky="ew", pady=(8, 4))
        self.status_label = self.label(footer, variable=self.status, color=MUTED, size=12, bg=BACKGROUND)
        self.status_label.grid(row=2, column=0, columnspan=3, sticky="ew")
        self.status_label.bind("<Configure>", lambda event: self.status_label.configure(wraplength=event.width))

    def refresh_controls(self):
        loaded = self.video is not None
        clip = self.mode.get() == "clip"
        editable = not self.busy
        for widget in (self.account, self.health, self.local_button, self.link_entry, self.folder_entry, self.browse_button):
            widget.configure(state="normal" if editable else "disabled")
        self.load_button.configure(state="normal" if editable and self.url.get().strip() else "disabled")
        self.format_picker.configure(state="readonly" if editable and loaded else "disabled")
        for widget in (self.whole_radio, self.clip_radio):
            widget.configure(state="normal" if editable and loaded else "disabled")
        for widget in (self.start_entry, self.end_entry, self.precise_radio, self.fast_radio):
            widget.configure(state="normal" if editable and loaded and clip else "disabled")
        self.save_button.configure(state="normal" if editable and loaded else "disabled",
                                   text="Save clip" if clip else "Save video")
        if clip and self.encoding.get() == "fast":
            self.clip_note.set("Keeps the original encoding. Cut points can shift to nearby keyframes.")
        elif clip:
            self.clip_note.set("Re-encodes to H.264 and AAC for accurate cut points.")
        else:
            self.clip_note.set("Copies the original video and audio into an MKV file.")

    def choose_folder(self):
        original = Path(self.folder.get()).expanduser()
        directory = filedialog.askdirectory(parent=self.root, initialdir=str(original if original.is_dir()
                                                                                else Path.home()))
        if directory:
            self.folder.set(directory)

    def on_url_changed(self, *_):
        if self.video is not None and self.url.get().strip() != self.loaded_url:
            self.clear_video()
            self.set_status("Load the new link to choose quality and trim settings.")
        self.refresh_controls()

    def clear_video(self):
        if self.video is not None and self.video.cache:
            self.video.cache.cleanup()
        self.video = None
        self.loaded_url = None
        self.quality.set("Load a video to choose quality")
        self.format_picker.configure(values=())
        self.title.set("Load a video to see its title and length.")
        self.duration.set("")
        self.mode.set("whole")
        self.start.set("0:00")
        self.end.set("")

    def set_status(self, text, *, error=False):
        self.status.set(text)
        self.status_label.configure(fg="#A42737" if error else MUTED)

    def disconnect(self):
        if self.profile is None:
            return True
        self.session = None
        self.removing_profile = True
        self.account.configure(text="Remove profile")
        try:
            self.profile.close()
        except (OSError, RuntimeError):
            self.show_error("Quit the isolated Firefox instance first, then retry removing the profile.")
            return False
        self.profile = None
        self.removing_profile = False
        self.account.configure(text="YouTube sign-in")
        self.clear_video()
        self.refresh_controls()
        self.set_status("Temporary Firefox profile removed. YouTube requests are anonymous.")
        return True

    def manage_session(self):
        if self.busy:
            return
        if self.session or self.removing_profile:
            self.disconnect()
            return
        if self.profile is None:
            if not messagebox.askokcancel("Open isolated Firefox?",
                    "Sign in to YouTube manually in a new temporary profile. Use it only for YouTube. "
                    "Do not import data or enable sync. Quit this Firefox instance with Command-Q, "
                    "then choose Authorize in Framecut. No cookies are used until you agree.",
                    parent=self.root):
                return
            profile = FirefoxSession()
            try:
                profile.launch()
            except (RuntimeError, OSError):
                self.show_error("Unable to open a separate Firefox. Check /Applications/Firefox.app.")
                return
            self.profile = profile
            self.account.configure(text="Authorize…")
            self.set_status("Sign in, quit the isolated Firefox with Command-Q, then choose Authorize.")
            return
        if self.profile.running:
            self.show_error("Quit the isolated Firefox instance with Command-Q before authorizing.")
            return
        if not messagebox.askyesno("Authorize YouTube access?",
                "Allow yt-dlp to read cookies from this entire temporary Firefox profile for "
                "YouTube loads and saves until you disconnect or quit? Account use can lead to "
                "restrictions or suspension. No other profile will be selected. "
                "Choose No to discard this profile.", default="no", parent=self.root):
            self.disconnect()
            return
        try:
            self.profile.options()
        except (RuntimeError, OSError) as exc:
            reason = str(exc) if isinstance(exc, RuntimeError) else (
                "Firefox did not leave a session database." if isinstance(exc, FileNotFoundError)
                else "Firefox profile could not be validated.")
            if self.disconnect():
                self.show_error(reason + " No cookies were imported.")
            return
        self.session = self.profile
        self.account.configure(text="Disconnect YouTube")
        self.clear_video()
        self.refresh_controls()
        self.set_status("Isolated profile authorized. Load a YouTube link to check access.")

    def request_close(self):
        if self.busy:
            self.close_pending = True
            self.set_status("Closing when the current operation finishes…")
        elif self.disconnect():
            self.clear_video()
            self.root.destroy()

    def show_error(self, message):
        if len(message) <= 180 and "\n" not in message:
            self.set_status(message, error=True)
            return
        self.set_status("The operation failed. See the error details.", error=True)
        self.details(message, "Framecut Error Details")

    def diagnose(self):
        self.set_status("Checking local tools…")
        self.run("diagnostics", diagnostics)

    def details(self, message, title, updates=False):
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.geometry("550x295")
        dialog.minsize(370, 190)
        dialog.transient(self.root)
        dialog.configure(bg=WHITE, padx=15, pady=14)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(0, weight=1)
        details = tk.Text(dialog, wrap="word", font=(FONT, 13), bg=WHITE, fg=INK, padx=6, pady=6)
        scrollbar = ttk.Scrollbar(dialog, orient="vertical", command=details.yview)
        details.configure(yscrollcommand=scrollbar.set)
        details.insert("1.0", message)
        details.configure(state="disabled")
        details.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        close_button = ttk.Button(dialog, text="Close", command=dialog.destroy)
        close_button.grid(row=1, column=0, columnspan=2, sticky="e", pady=(10, 0))
        if updates:
            def latest():
                dialog.destroy()
                self.set_status("Checking the latest yt-dlp release on PyPI…")
                self.run("latest", check_latest)
            ttk.Button(dialog, text="Check yt-dlp on PyPI", command=latest).grid(
                row=1, column=0, sticky="w", pady=(10, 0))
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        dialog.grab_set()
        close_button.focus_set()

    def run(self, stage, operation):
        self.busy = True
        self.progress.set(0)
        if stage not in ("diagnostics", "latest"):
            self.output = None
            self.reveal_button.grid_remove()
        self.refresh_controls()

        def worker():
            try:
                result = operation()
            except Exception as error:
                self.events.put(("error", str(error).strip() or type(error).__name__))
            else:
                self.events.put((stage, result))

        threading.Thread(target=worker, daemon=True).start()

    def open_file(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(parent=self.root, title="Open MP4, MOV, MKV or WebM")
        if path:
            self.clear_video()
            self.url.set("")
            self.set_status("Reading local video…")
            self.run("loaded", lambda: ("", inspect_local(Path(path))))

    def load(self):
        link = self.url.get().strip()
        if self.busy or not link:
            return
        self.clear_video()
        self.set_status("Reading the video and available qualities…")
        try:
            host = urlsplit(link).hostname or ""
        except ValueError:
            self.refresh_controls()
            self.show_error("Check the URL and try again.")
            return
        if host in ("youtu.be", "youtube.com") or host.endswith(".youtube.com"):
            auth = {"session": self.session} if self.session else {}
            self.run("loaded", lambda: (link, inspect_video(link, **auth)))
        else:
            self.run("sources", lambda: (link, resolve(link)))

    def choose_source(self, link, choices):
        dialog = tk.Toplevel(self.root)
        dialog.title("Choose a source file")
        dialog.transient(self.root)
        dialog.configure(bg=WHITE, padx=18, pady=16)
        self.label(dialog, choices[0].title[:52], bold=True).pack(anchor="w")
        picker = ttk.Combobox(dialog, state="readonly", width=42,
                              values=[item.version for item in choices])
        picker.current(0)
        picker.pack(fill="x", pady=10)
        self.label(dialog, "Downloads the full file to temporary storage.\n"
                   "You can make multiple clips until you change the link or close.",
                   size=12, color=MUTED).pack(anchor="w")
        def start():
            source = choices[picker.current()]
            dialog.destroy()
            self.set_status("Downloading source…")
            def progress(fraction, message):
                self.events.put(("progress", (fraction, message)))
            self.run("loaded", lambda: (link, stage(source, progress)))
        ttk.Button(dialog, text="Download and inspect", command=start).pack(side="right", pady=(12, 0))
        ttk.Button(dialog, text="Cancel", command=dialog.destroy).pack(side="left", pady=(12, 0))
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        dialog.grab_set()
        self.set_status("Choose a source file to continue.")

    def save(self):
        if self.busy or self.video is None:
            return
        video = self.video
        full_duration = video.duration
        clip = self.mode.get() == "clip"
        try:
            folder_text = self.folder.get().strip()
            if not folder_text:
                raise ValueError("Choose a destination folder.")
            folder = Path(folder_text).expanduser().resolve()
            start = parse_time(self.start.get().strip()) if clip else 0.0
            end_text = self.end.get().strip()
            end = (parse_time(end_text) if clip and end_text != format_time(full_duration) else full_duration)
            if not 0 <= start < end <= full_duration:
                raise ValueError(f"Enter a start and end between 0:00 and {format_time(full_duration)}. "
                                 "End must be after start.")
            if clip and start == 0 and end == full_duration:
                raise ValueError("Set a shorter range for a clip, or choose Full video.")
            index = self.format_picker.current()
            if index < 0:
                raise ValueError("Choose a video quality.")
        except (ValueError, OSError, RuntimeError) as error:
            self.set_status(str(error), error=True)
            return

        option = video.formats[index]
        precise = clip and self.encoding.get() == "precise"

        def progress(fraction, message):
            self.events.put(("progress", (fraction, message)))

        self.set_status("Preparing to save…")
        auth = {"session": self.session} if self.session and video.url else {}
        self.run("saved", lambda: save_video(video, option, folder, start, end, precise, progress, **auth))

    def reveal(self):
        if self.output is None:
            return
        try:
            subprocess.Popen(["open", "-R", str(self.output)])
        except OSError as error:
            self.set_status(f"Could not show the file in Finder. {error}", error=True)

    def poll(self):
        while True:
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "progress":
                fraction, message = value
                self.progress.set(min(1.0, max(0.0, fraction)))
                if not self.close_pending:
                    self.set_status(message)
                continue

            self.busy = False
            if self.close_pending:
                if event == "loaded":
                    self.video = value[1]
                self.close_pending = False
                self.request_close()
                if self.profile is None:
                    return
                self.refresh_controls()
                continue
            if event == "loaded":
                self.loaded_url, self.video = value
                duration = format_time(self.video.duration)
                self.title.set(self.video.title)
                self.duration.set(duration)
                self.end.set(duration)
                self.format_picker.configure(values=[option.label for option in self.video.formats])
                self.format_picker.current(0)
                self.set_status("Choose a quality, then save the full video or set a clip range.")
            elif event == "sources":
                self.choose_source(*value)
            elif event in ("diagnostics", "latest"):
                self.set_status("Check complete.")
                self.details(value, "Framecut Diagnostics", event == "diagnostics")
            elif event == "saved":
                self.output = value
                self.progress.set(1)
                self.set_status(f"Saved {value.name}")
                self.reveal_button.grid()
            else:
                self.show_error(value)
            self.refresh_controls()
        self.root.after(60, self.poll)


def main():
    root = tk.Tk()
    Framecut(root)
    root.mainloop()

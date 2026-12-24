# Framecut

A free local macOS app for saving and trimming local files, public media downloads, NASA recordings, Wikimedia Commons videos and anonymously accessible YouTube videos. Use it for your own recordings or material you have permission to download. No account, hosting service or API key is required by the app.

## Run on macOS

Use a desktop session with Python 3.12 including Tk, Node.js 22.18 or newer, and FFmpeg with ffprobe, libx264 and AAC. With Homebrew installed, run the following in the project folder. Skip the first command if the tools are already installed.

```sh
brew install python@3.12 python-tk@3.12 ffmpeg node
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./"Start Framecut.command"
```

After setup, double-click **Start Framecut.command** in Finder. The launcher also checks for Node via nvm. To run directly from an interactive Terminal with dependencies on PATH, use `.venv/bin/python -m framecut`. Recreate the virtual environment if you move the folder.

## Choose a source

| Source | What happens |
| --- | --- |
| YouTube watch, share, Shorts, recorded live or embed link | Framecut requests available formats anonymously. Verification challenges stop the request. |
| NASA Image and Video Library [details page](https://images.nasa.gov/details/JPL-20230516-M2020f-0002-Sounds%20of%20Mars%20NoVoiceOver) | Choose a published rendition, starting with the original when available. Preview files may be shorter. |
| Wikimedia Commons [File page](https://commons.wikimedia.org/wiki/File:Apollo_11_Introduction.webm) | Load the original file from the official catalog. Check the file's license before use. |
| Direct public HTTPS file | Use an MP4, MOV, WebM or MKV file link. Web pages, playlists, login forms and private-network hosts are unsupported. |

1. Paste the URL and choose **Load video**, or choose **Open file…** for offline editing. For NASA, Commons and direct links, confirm **Download and inspect**. This saves the full file in system temporary storage and probes its actual quality. Make multiple clips from this copy without downloading again. Changing the URL, loading another source or closing normally clears it.
2. For YouTube, pick a format. The first choice favors reported height, then frame rate, width and bitrate. The list shows the source codecs and format IDs. A plus between IDs indicates separate video and audio transfers. Audio selection favors the extractor's preferred language and then bitrate.
3. Choose **Full video** or **Clip**. Enter absolute times such as `93.5`, `01:33.5` or `1:02:03.250`. End must follow start and fit within the reported duration.
4. Choose an existing folder and save. **Show in Finder** appears after verification. Existing files are preserved.

| Mode | Output | Tradeoff |
| --- | --- | --- |
| Full video | MKV | Copies both streams without re-encoding. |
| Fast clip | MKV | Copies compressed packets from a preceding keyframe. Extra lead-in and slight end padding are possible. |
| Precise clip | MP4 | Decodes and re-encodes the clip as H.264 and AAC. Cuts are limited by frame and audio timing. Slower, with some quality loss. |

MKV needs a compatible player such as VLC or IINA. Precise mode targets common 8-bit players. Prefer stream copy for HDR or high-bit-depth material. No upscaling, frame interpolation or subtitle rendering. Captions already in the source pixels remain visible. Resolution and fps come from the source listing, so the app cannot detect upscaling by the uploader.

## Optional YouTube sign-in on macOS

**Experimental.** Live testing stopped during Firefox profile validation, before cookie import. Authenticated YouTube downloads and clips remain unverified.

Anonymous mode is the default. Only use account access for material you are authorized to download. [yt-dlp warns about account restrictions or suspension](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies). Access may expire or fail even when playback works. Framecut stops on verification errors.

1. Choose **YouTube sign-in** with Firefox installed at `/Applications/Firefox.app`. Framecut launches a new Firefox process with a private temporary profile. Leave your usual browser untouched.
2. Sign in manually on YouTube in that instance. Do not import browsing data, enable sync, save passwords or visit unrelated sites. Quit the isolated instance with **Command-Q**.
3. Choose **Authorize…**. Yes permits yt-dlp to read the temporary profile's default-container cookies for YouTube loads and saves until disconnect. No discards the profile. Authorization is not a check that the account is signed in.
4. Load the YouTube URL and select a format. **Disconnect YouTube** returns to anonymous mode and removes the dedicated profile. This does not revoke sessions at Google.

The profile is private to your macOS user, outside the project. It contains sensitive session data on disk. The downloader can read all default-container cookies in this temporary profile and may make temporary database copies while importing them. Framecut has no cookie export or existing-profile selector. Local files, direct links and catalog providers never receive the session. Quit normally for cleanup. A force quit or crash can leave temporary data under `/private/tmp/framecut-*`. Do not share these directories.

Choose **Open file…** to edit a local MP4, MOV, MKV or WebM recording with audio. Framecut uses its first video and audio tracks and keeps the original file intact. This path works offline. A fast HE-AAC clip from MP4 may need extra temporary space for a second stream copy to preserve audio timing.

For your own uploads, sign in directly at [YouTube Studio](https://studio.youtube.com), open **Content**, and select **Download** from the video's menu. [YouTube's guide](https://support.google.com/youtube/answer/56100?hl=en) lists 720p or 360p for Studio and links to Google Takeout for bulk exports. Prefer your original recording for full quality. For another uploader's work, request an authorized file. Premium offline playback does not provide an editable file.

## Diagnostics

**Diagnostics** checks Python, Tk, the pinned yt-dlp and EJS versions, Node, FFmpeg, ffprobe and the required encoders locally. If the window cannot open, run `.venv/bin/python -m framecut.diagnostics` in Terminal. **Check yt-dlp on PyPI** explicitly queries the public release listing. No updates are installed automatically. An up-to-date extractor cannot guarantee YouTube access.

## Limits and troubleshooting

- For YouTube URLs the app downloads the full selected streams even for short clips. Allow space for the downloads, merge and final output (roughly three times source size, sometimes more for re-encoding). Fast mode can scan up to the cut point. Progress is approximate and may pause during merging or verification. Close waits for current work to finish.
- Use a writable local volume with hard-link support such as APFS. YouTube downloads and export staging live in a hidden `.framecut-*` directory in the chosen folder and is cleaned on ordinary success or failure. A force quit may leave temporary files.
- Only single recordings with known duration and an audio track are supported. No playlists, ongoing live streams, DRM handling or automatic sign-in. If YouTube requires authentication or blocks a request, the app reports the error. A video that plays in your browser may still be unavailable here.
- If a format disappears, reload the video. For extractor changes, try `.venv/bin/python -m pip install -U 'yt-dlp[default]'` and retest. Recreate the environment from the lockfile to return to pinned versions.
- For YouTube, yt-dlp contacts YouTube and its media servers. Catalog requests go to the selected provider. Direct downloads contact the file host and any public HTTPS redirect destinations. Processing stays on your Mac. Framecut stores no URL history. Avoid sharing raw error details, which can contain paths or URLs. Keep exports outside the project.
- Verification checks stream types, start alignment, approximate duration and a short decode before publishing a file. It cannot guarantee every frame or perceptual synchronization throughout a recording.

## Development

`providers.py` resolves public catalogs, `direct.py` streams files to disk, and `diagnostics.py` checks installed tools. `ui.py` runs the Tk interface and queues background work. `service.py` coordinates jobs. `retrieval.py` validates links and uses yt-dlp, `formats.py` ranks streams, `clipping.py` validates ranges and `export.py` handles FFmpeg processing and verification.

```sh
.venv/bin/python -m unittest discover -v
FRAMECUT_LOOPBACK=1 FRAMECUT_GUI=1 .venv/bin/python -m unittest discover -v
```

Run the second command in a logged-in Mac desktop session. The transfer test substitutes local metadata for YouTube, then serves synthetic video and silent audio over loopback to real yt-dlp and FFmpeg. It deliberately removes an audio file to test HTTP 404 handling. Tests require no public video or credentials. A passing suite does not establish live YouTube availability.

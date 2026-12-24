"""One explicitly launched Firefox profile for a user-initiated YouTube session."""

import os
from pathlib import Path
import stat
import subprocess
import tempfile


FIREFOX = Path("/Applications/Firefox.app/Contents/MacOS/firefox")
TEMP_ROOT = Path("/private/tmp")
PREFERENCES = """
user_pref("identity.fxaccounts.enabled", false);
user_pref("signon.rememberSignons", false);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.page", 0);
"""


class FirefoxSession:
    def __init__(self):
        self._directory = None
        self._profile_fd = None
        self._process = None

    @property
    def running(self):
        return self._process is not None and self._process.poll() is None

    def launch(self):
        if self._directory is not None:
            raise RuntimeError("Close the current Firefox session before starting another.")
        if TEMP_ROOT.resolve(strict=True) != TEMP_ROOT:
            raise RuntimeError("The temporary directory must be an absolute path without links.")
        # Automatic cleanup on garbage collection or interpreter shutdown could
        # race Firefox. Only close() may remove a profile after the process exits.
        self._directory = tempfile.TemporaryDirectory(
            prefix="framecut-", dir=TEMP_ROOT, delete=False
        )
        profile = Path(self._directory.name)
        try:
            self._profile_fd = os.open(profile, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            self._check_profile()
            with (profile / "user.js").open("x", encoding="utf-8") as prefs:
                prefs.write(PREFERENCES)
            self._process = subprocess.Popen(
                [str(FIREFOX), "-no-remote", "-profile", str(profile), "https://www.youtube.com/"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except Exception:
            self.close()
            raise

    def _check_profile(self):
        # Keeping the original directory open prevents reuse of its inode.
        profile = Path(self._directory.name)
        current = profile.lstat()
        if (profile.resolve(strict=True) != profile
                or not os.path.samestat(current, os.fstat(self._profile_fd))
                or current.st_uid != os.getuid()
                or stat.S_IMODE(current.st_mode) != 0o700):
            raise RuntimeError("The temporary Firefox profile changed.")
        return profile

    def options(self):
        if self._process is None:
            raise RuntimeError("Start a temporary Firefox session first.")
        status = self._process.poll()
        if status is None:
            raise RuntimeError("Quit the temporary Firefox window before using this session.")
        if status != 0:
            raise RuntimeError("Firefox exited unsuccessfully. Start a new temporary session.")
        profile = self._check_profile()
        database = profile / "cookies.sqlite"
        # yt-dlp also searches child directories and Profiles/* for newer databases.
        for root, directories, files in profile.walk(on_error=_raise_error):
            for name in directories + files:
                path = root / name
                if path.is_symlink() or (name.casefold() == database.name and path != database):
                    raise RuntimeError("Unexpected link or nested database in the Firefox profile.")
        info = database.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.getuid()):
            raise RuntimeError("The Firefox session database is unsafe.")
        return {"cookiesfrombrowser": ("firefox", str(profile), None, "none")}

    def close(self):
        if self._directory is None:
            return
        if self.running:
            raise RuntimeError("Quit the temporary Firefox window before removing this session.")
        if self._profile_fd is not None:
            self._check_profile()
            self._directory.cleanup()
            os.close(self._profile_fd)
            self._profile_fd = None
        self._directory = None
        self._process = None


def _raise_error(error):
    raise error

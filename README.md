# zelda-ost-downloader

Grabs Zelda soundtracks from [Zelda Universe's music archive](https://zeldauniverse.net/media/music/) and sorts them into album folders under `zelda_music/`. Comes in two flavours: a Python script and a Windows PowerShell script.

No CLI flags or config files - just run it and let it pull the lot.

## Python

Needs Python 3.10+:

```bash
pip install -r requirements.txt
python zelda_music_downloader.py
```

Or run it straight through `uv`:

```bash
uv run --with requests --with beautifulsoup4 python zelda_music_downloader.py
```

## PowerShell

On Windows you can run the PowerShell script straight away without installing Python:

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
.\zelda_music_downloader.ps1
```

## How it works

It scrapes the album list from Zelda Universe, then walks each album page grabbing every `.mp3` link hosted on their S3 bucket into `zelda_music/<Album Name>/`.

Tracks that are already on disk get skipped, so you can kill it halfway through and pick up where you left off later. Each file downloads to a `.part` temp file first and only gets renamed once the whole transfer finishes, so a dropped connection or Ctrl+C won't leave a half-written MP3 behind. Network errors, 429s, and 5xx responses are retried up to three times with exponential backoff.

A couple of caveats: the script relies on Zelda Universe's current HTML layout and S3 links, so if they redesign the site it will need updating. The PowerShell version only retries failed MP3 downloads (page fetches don't retry) and doesn't have automated tests.

## Legal

For personal use only. All music belongs to Nintendo and the respective copyright holders.

The scripts themselves are MIT licensed (see [`LICENSE`](LICENSE)).

## Docs & links

- [`AGENTS.md`](AGENTS.md) - repo layout, gotchas, and dev commands for coding agents working in here
